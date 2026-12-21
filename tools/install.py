"""Install (or update) energy monitoring in Home Assistant from your config. Safe to re-run after `git pull`.

    python tools/install.py config/energy_monitoring.yaml              # dry run: what would change, nothing written
    python tools/install.py config/energy_monitoring.yaml --diff       # ... with the full differences
    python tools/install.py config/energy_monitoring.yaml --apply      # do it

What it does (--apply):
  1. Builds every file from your config (tools/build.py): packages, the detector, your config itself.
  2. Refuses to overwrite a file that was changed in Home Assistant since the last install (or that it didn't
     install), unless you pass --force. Your own edits belong in the config, not in the installed files.
  3. Backs up every file it will change to <ha_config>/energy_monitoring_backups/<time>/, then writes them and
     records what it wrote in <ha_config>/energy_monitoring_backups/manifest.json.
  4. Asks Home Assistant to check the configuration. If it's invalid, puts every file back and stops.
  5. Reloads what can be reloaded, and tells you when a restart is needed (or does it, with --restart).
  6. Adds or replaces the dashboard views listed under install.views (other views are left alone).

Where Home Assistant's config folder is: install.ha_config in the config, or --ha-config. A mapped Samba
share (Z:/ or /Volumes/config) or /config when run on the Home Assistant machine itself.
Steps 4 to 6 need HA_URL and HA_TOKEN (see tools/ha.py); without them the files are still installed and
you're told what to do by hand.
"""
import argparse
import datetime
import difflib
import hashlib
import json
import os
import shutil
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build import build  # noqa: E402

BACKUPS = "energy_monitoring_backups"


def sha(text):
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def read(p):
    try:
        return open(p, encoding="utf-8").read().replace("\r\n", "\n")
    except FileNotFoundError:
        return None


def view_sha(v):
    return sha(json.dumps(v, sort_keys=True, ensure_ascii=False))


def ha_client():
    if not os.environ.get("HA_TOKEN"):
        return None
    import ha
    return ha


def sensor_platforms(text):
    """The `sensor:` platform entries of a package: changing these needs a restart, not a reload."""
    try:
        d = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return None
    return json.dumps(d.get("sensor"), sort_keys=True, default=str) if isinstance(d, dict) else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("--ha-config", help="Home Assistant's config folder (default: install.ha_config)")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    ap.add_argument("--force", action="store_true", help="overwrite files / views changed outside this tool")
    ap.add_argument("--diff", action="store_true", help="show the full differences")
    ap.add_argument("--no-views", action="store_true", help="leave the dashboards alone")
    ap.add_argument("--restart", action="store_true", help="restart Home Assistant if a restart is needed")
    a = ap.parse_args()

    files, views, ins = build(a.config)
    root = a.ha_config or ins.get("ha_config")
    if not root:
        sys.exit("Where is Home Assistant's config folder? Set install.ha_config in the config or pass --ha-config.")
    if not os.path.isdir(os.path.join(root, "packages")) and not os.path.isfile(os.path.join(root, "configuration.yaml")):
        sys.exit("%s doesn't look like Home Assistant's config folder (no configuration.yaml)." % root)
    conf = read(os.path.join(root, "configuration.yaml")) or ""
    if "packages" not in conf:
        print("! configuration.yaml has no packages line. Add under homeassistant:\n"
              "    packages: !include_dir_named packages\n")

    bdir = os.path.join(root, BACKUPS)
    mpath = os.path.join(bdir, "manifest.json")
    manifest = json.load(open(mpath, encoding="utf-8")) if os.path.exists(mpath) else {"files": {}, "views": {}}

    # same file as the source (config kept in HA's own folder): nothing to copy
    src_cfg = os.path.normcase(os.path.abspath(a.config))
    if os.path.normcase(os.path.abspath(os.path.join(root, "energy_monitoring.yaml"))) == src_cfg:
        files.pop("energy_monitoring.yaml")

    plan, blocked = [], []
    for rel, new in files.items():
        cur = read(os.path.join(root, rel))
        if cur == new:
            plan.append(("same", rel, cur, new))
            continue
        if cur is None:
            plan.append(("new", rel, cur, new))
            continue
        known = manifest["files"].get(rel)
        edited = known is None or sha(cur) != known
        plan.append(("edited" if edited else "update", rel, cur, new))
        if edited:
            blocked.append(rel)
    for rel in ins["remove"]:
        cur = read(os.path.join(root, rel))
        if cur is not None:
            plan.append(("remove", rel, cur, None))

    print("Home Assistant config: %s\n" % root)
    for kind, rel, cur, new in plan:
        label = {"same": "  unchanged", "new": "+ new      ", "update": "~ update   ", "remove": "- remove   ",
                 "edited": "! CHANGED IN HA" if not a.force else "~ overwrite"}[kind]
        extra = ""
        if kind in ("update", "edited"):
            d = [l for l in difflib.unified_diff(cur.split("\n"), new.split("\n"), lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
            extra = " (%d line(s) differ)" % len(d)
        print("%s %s%s" % (label, rel, extra))
        if a.diff and kind in ("update", "edited", "new", "remove"):
            for l in difflib.unified_diff((cur or "").split("\n"), (new or "").split("\n"), "installed/" + rel, "new/" + rel, lineterm="", n=1):
                print("      " + l[:240])

    ha = None if a.no_views else ha_client()
    view_plan = []
    if views and not a.no_views:
        if not ha:
            print("\n(views: set HA_URL and HA_TOKEN to install them; skipped)")
        else:
            boards = {}
            for v in views:
                d = v["dashboard"]
                if d not in boards:
                    msg = {"type": "lovelace/config"}
                    if d:
                        msg["url_path"] = d
                    r = ha.call(msg)
                    if not r.get("success"):
                        sys.exit("Can't read dashboard %s (%s). Is it editable in the UI (storage mode)?" % (d or "Overview", r.get("error")))
                    boards[d] = r["result"]
                cfg = boards[d]
                cur = next((x for x in cfg.get("views", []) if x.get("path") == v["view"]["path"]), None)
                key = "%s/%s" % (d or "lovelace", v["view"]["path"])
                if cur == v["view"]:
                    kind = "same"
                elif cur is None:
                    kind = "new"
                elif manifest["views"].get(key) == view_sha(cur):
                    kind = "update"
                else:
                    kind = "edited"
                    blocked.append("view " + key)
                view_plan.append((kind, key, d, v["view"]))
                label = {"same": "  unchanged", "new": "+ new      ", "update": "~ update   ",
                         "edited": "! CHANGED IN HA" if not a.force else "~ overwrite"}[kind]
                print("%s view %s" % (label, key))
            view_boards = boards

    if blocked and not a.force:
        print("\n%d item(s) were changed in Home Assistant since the last install (or weren't installed by this tool):"
              % len(blocked))
        for b in blocked:
            print("   " + b)
        print("Look at the differences (--diff). Move anything you want to keep into the config (rename:, nest_hub:,\n"
              "install:), then re-run with --force. Every overwritten file is backed up first.")
        if a.apply:
            sys.exit(1)
    changes = [p for p in plan if p[0] != "same"]
    vchanges = [p for p in view_plan if p[0] != "same"]
    if not changes and not vchanges:
        print("\nEverything is up to date.")
        return
    if not a.apply:
        print("\nDry run: nothing written. Add --apply to install.")
        return

    # 3. backup + write
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    bk = os.path.join(bdir, ts)
    written, created = [], []
    for kind, rel, cur, new in changes:
        dst = os.path.join(root, rel)
        if cur is not None:
            os.makedirs(os.path.dirname(os.path.join(bk, rel)), exist_ok=True)
            shutil.copy2(dst, os.path.join(bk, rel))
        if kind == "remove":
            os.remove(dst)
            manifest["files"].pop(rel, None)
        else:
            os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
            open(dst, "w", encoding="utf-8", newline="\n").write(new)
            manifest["files"][rel] = sha(new)
            (created if cur is None else written).append(rel)
    print("\nbacked up to %s" % bk)

    def restore():
        for kind, rel, cur, new in changes:
            dst = os.path.join(root, rel)
            if cur is None:
                if os.path.exists(dst):
                    os.remove(dst)
            else:
                shutil.copy2(os.path.join(bk, rel), dst)
        print("restored the previous files from %s" % bk)

    # 4. check config
    restart = bool(created) or any(k == "remove" for k, *_ in changes) or any(
        sensor_platforms(cur) != sensor_platforms(new) for k, rel, cur, new in changes if k != "remove" and rel.startswith("packages/"))
    if ha:
        r = ha.rest("/api/config/core/check_config", {})
        if not isinstance(r, dict) or r.get("result") != "valid":
            print("Home Assistant says the configuration is invalid:\n%s" % (r.get("errors") if isinstance(r, dict) else r))
            restore()
            sys.exit(1)
        print("configuration valid")
    else:
        print("(no HA_TOKEN: check the configuration yourself in Developer tools > YAML > Check configuration)")

    os.makedirs(bdir, exist_ok=True)
    json.dump(manifest, open(mpath, "w", encoding="utf-8"), indent=1)

    # 6. views
    if vchanges:
        os.makedirs(bk, exist_ok=True)  # a views-only update has no file backups, so the folder may not exist yet
        json.dump({str(k): v for k, v in view_boards.items()}, open(os.path.join(bk, "dashboards.json"), "w", encoding="utf-8"),
                  indent=1, ensure_ascii=False)
        for kind, key, d, body in vchanges:
            vs = view_boards[d].setdefault("views", [])
            i = next((n for n, x in enumerate(vs) if x.get("path") == body["path"]), None)
            if i is None:
                vs.append(body)
            else:
                vs[i] = body
            manifest["views"][key] = view_sha(body)
        for d in {p[2] for p in vchanges}:
            save = {"type": "lovelace/config/save", "config": view_boards[d]}
            if d:
                save["url_path"] = d
            r = ha.call(save)
            print("dashboard %s: %s" % (d or "Overview", "saved" if r.get("success") else "save FAILED %s" % r.get("error")))
        json.dump(manifest, open(mpath, "w", encoding="utf-8"), indent=1)

    # 5. reload / restart
    if ha and changes:
        if restart:
            if a.restart:
                try:
                    ha.rest("/api/services/homeassistant/restart", {})
                except Exception:
                    pass   # Home Assistant drops the connection as it restarts
                print("restarting Home Assistant (back in a minute or two)")
            else:
                print("RESTART NEEDED (new or removed packages, or sensor platforms changed): Settings > System > restart,\n"
                      "or re-run with --restart.")
        else:
            ha.rest("/api/services/homeassistant/reload_all", {})
            print("reloaded YAML (templates, automations, scripts, helpers)")
    elif changes:
        print("Reload YAML or restart Home Assistant to pick up the changes.")
    if any(rel.startswith("pyscript/") or rel == "energy_monitoring.yaml" for _, rel, *_ in changes):
        if ha:
            ha.rest("/api/services/pyscript/reload", {})
            print("reloaded pyscript (the detector)")
        else:
            print("Reload pyscript (Developer tools > Actions > pyscript.reload) to restart the detector.")
    print("\nnext: python tools/doctor.py %s" % a.config)


if __name__ == "__main__":
    main()
