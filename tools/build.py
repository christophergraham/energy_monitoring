"""Build everything that gets installed into Home Assistant from one config file.

    python tools/build.py config/energy_monitoring.yaml            # -> build/ (git-ignored)
    python tools/build.py --examples                                # maintainers: refresh the repo's example output

Your house lives in the config only. The repo's packages/, dashboards/ and templates/ are shared code and
example output: never edit them for your house (a `git pull` would then conflict or undo your change).
Everything per-house goes in the config:

    rename:        entity ids in the shared files -> yours (applied to every file and view)
    notify:        your notify service (mobile_app_<phone>), used by the alerts
    nest_hub:      loads, tariff, extra_alerts for the Nest Hub screen (docs/NEST_HUB.md)
    install:       which packages and views to install, and where (README: Install)

tools/install.py uses the same build and copies it into Home Assistant.
"""
import argparse
import copy
import json
import os
import re
import shutil
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import generate  # noqa: E402
import generate_nest_hub  # noqa: E402

CONFIG_VERSION = 1

# package name -> what it is. "generated" ones are built from the config; the rest are copied with rename/notify.
PACKAGES = {
    "energy_dashboard": "generated: phase load / unmetered / untracked, losses (+ kWh sensors)",
    "appliance_discovery": "helpers and scripts behind the Devices page",
    "tariff_globird": "example tariff prices for the Energy dashboard (GloBird ZEROHERO)",
    "bill_check": "GloBird daily bill check",
    "bill_check_alert": "notification when the bill check finds a mismatch",
    "grid_check": "example: cross-check two grid meters",
    "nest_hub": "generated: sensors for the Nest Hub screen",
    "nest_hub_theme": "card-mod and the Nest day / night themes",
    "weather_forecast": "daily forecast sensor (rain in mm) for the Nest Hub screen",
}
DEFAULT_PACKAGES = ["energy_dashboard", "appliance_discovery"]
VIEWS = ("nest", "nest_night", "devices")
VIEW_DEFAULTS = {
    "nest": {"title": "Nest", "path": "nest", "icon": "mdi:google-nest", "theme": "Google Dark Theme"},
    "nest_night": {"title": "Nest night", "path": "nest-night", "icon": "mdi:weather-night", "theme": "Hub Night"},
    "devices": {"title": "Devices", "path": "devices", "icon": "mdi:chef-hat"},
}


def load_config(path):
    cfg = yaml.safe_load(open(path, encoding="utf-8")) or {}
    v = cfg.get("version", CONFIG_VERSION)
    if v > CONFIG_VERSION:
        raise SystemExit("%s is config version %s; this code understands up to %s. git pull?" % (path, v, CONFIG_VERSION))
    return cfg


def rename_text(text, rename):
    """Swap entity ids (whole ids only: sensor.foo does not touch sensor.foo_2)."""
    for old, new in (rename or {}).items():
        if old != new:
            text = re.sub(r"(?<![\w.])%s(?![\w])" % re.escape(old), new, text)
    return text


def notify_text(text, notify):
    svc = str(notify or "notify").replace("notify.", "", 1)
    return text if svc == "notify" else re.sub(r"\bnotify\.notify\b", "notify." + svc, text)


def static(name, cfg):
    text = open(os.path.join(ROOT, "packages", name + ".yaml"), encoding="utf-8").read().replace("\r\n", "\n")
    return notify_text(rename_text(text, cfg.get("rename")), cfg.get("notify"))


def install_section(cfg):
    ins = copy.deepcopy(cfg.get("install") or {})
    ins.setdefault("packages", list(DEFAULT_PACKAGES))
    ins.setdefault("detector", True)
    ins.setdefault("views", [])
    ins.setdefault("remove", [])
    unknown = [p for p in ins["packages"] if p not in PACKAGES]
    if unknown:
        raise SystemExit("install.packages: unknown %s (known: %s)" % (unknown, ", ".join(PACKAGES)))
    for v in ins["views"]:
        if v.get("view") not in VIEWS:
            raise SystemExit("install.views: view must be one of %s, got %r" % (VIEWS, v.get("view")))
    return ins


def build(config_path):
    """-> (files {path under HA's /config: text}, views [{dashboard, view}], install section)"""
    cfg = load_config(config_path)
    ins = install_section(cfg)
    files = {}
    nest_view = nest_pkg = None
    for name in ins["packages"]:
        if name == "energy_dashboard":
            text = generate.build(cfg, os.path.basename(config_path))
            text = notify_text(rename_text(text, cfg.get("rename")), cfg.get("notify"))
        elif name == "nest_hub":
            nest_view, nest_pkg = generate_nest_hub.build(cfg)
            text = notify_text(nest_pkg, cfg.get("notify"))
        else:
            text = static(name, cfg)
        files["packages/%s.yaml" % name] = text
    if ins["detector"]:
        files["pyscript/appliance_detector.py"] = open(os.path.join(ROOT, "pyscript", "appliance_detector.py"),
                                                       encoding="utf-8").read().replace("\r\n", "\n")
    # the detector reads its settings from /config/energy_monitoring.yaml
    files["energy_monitoring.yaml"] = open(config_path, encoding="utf-8").read().replace("\r\n", "\n")

    views = []
    for v in ins["views"]:
        kind = v["view"]
        meta = dict(VIEW_DEFAULTS[kind], **{k: v[k] for k in ("title", "path", "icon", "theme") if k in v})
        if kind in ("nest", "nest_night"):
            if nest_view is None:
                nest_view, _ = generate_nest_hub.build(cfg)
            body = dict(nest_view, **meta)
            if kind == "nest_night":
                body = generate_nest_hub.darken(body)
        else:
            dv = json.loads(rename_text(open(os.path.join(ROOT, "dashboards", "devices_view.json"), encoding="utf-8").read(),
                                        cfg.get("rename")))
            body = dict(dv["views"][0], **meta)
        views.append({"dashboard": v.get("dashboard"), "view": body})
    return files, views, ins


def write_examples():
    """Regenerate the repo's example output from config/energy_monitoring.example.yaml."""
    ex = os.path.join(ROOT, "config", "energy_monitoring.example.yaml")
    open(os.path.join(ROOT, "packages", "energy_dashboard.yaml"), "w", encoding="utf-8", newline="\n").write(
        generate.build(load_config(ex), "config/energy_monitoring.example.yaml"))
    view, pkg = generate_nest_hub.build(ex)
    json.dump(view, open(os.path.join(ROOT, "dashboards", "nest_hub_view.json"), "w", encoding="utf-8", newline="\n"),
              indent=1, ensure_ascii=False)
    open(os.path.join(ROOT, "packages", "nest_hub.yaml"), "w", encoding="utf-8", newline="\n").write(pkg)
    print("refreshed packages/energy_dashboard.yaml, packages/nest_hub.yaml, dashboards/nest_hub_view.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", nargs="?", help="your energy_monitoring.yaml")
    ap.add_argument("-o", "--out", default=os.path.join(ROOT, "build"))
    ap.add_argument("--examples", action="store_true", help="refresh the repo's example output instead")
    a = ap.parse_args()
    if a.examples:
        return write_examples()
    if not a.config:
        ap.error("give your config file (or --examples)")
    files, views, _ = build(a.config)
    if os.path.isdir(a.out):
        shutil.rmtree(a.out)
    for rel, text in files.items():
        p = os.path.join(a.out, rel)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        open(p, "w", encoding="utf-8", newline="\n").write(text)
    os.makedirs(os.path.join(a.out, "views"), exist_ok=True)
    for v in views:
        name = "%s__%s.json" % (v["dashboard"] or "lovelace", v["view"]["path"])
        json.dump(v["view"], open(os.path.join(a.out, "views", name), "w", encoding="utf-8", newline="\n"), indent=1, ensure_ascii=False)
    print("built %d file(s) and %d view(s) in %s" % (len(files), len(views), os.path.relpath(a.out)))
    print("next: python tools/install.py %s            (shows what would change)" % a.config)


if __name__ == "__main__":
    main()
