"""Add the Nest Hub screen (dashboards/nest_hub_view.json) to a dashboard as two views: a day view and a dimmed
night view (same cards, "Hub Night" theme). See docs/NEST_HUB.md.

    python tools/setup_nest_hub.py config.yaml                          # show what would change (Overview)
    python tools/setup_nest_hub.py config.yaml --apply                  # save it
    python tools/setup_nest_hub.py config.yaml --dashboard my-hub --apply

The view is built from the config's `nest_hub:` section (tools/generate_nest_hub.py); without a config
the defaults are used.

Views are replaced in place if they already exist (matched by path); every other view is kept.
Needs HA_URL and HA_TOKEN (see tools/ha.py), and packages/nest_hub.yaml (generated from the same config),
weather_forecast.yaml, bill_check_alert.yaml and nest_hub_theme.yaml in /config/packages.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha import call  # noqa: E402
from generate_nest_hub import build, darken  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", nargs="?", help="energy_monitoring.yaml with an optional nest_hub: section")
    ap.add_argument("--dashboard", default=None, help="dashboard url_path (default: Overview)")
    ap.add_argument("--day-path", default="nest", help="path of the day view (cast /lovelace/<path>?kiosk)")
    ap.add_argument("--night-path", default="nest-night", help="path of the night view")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    view, _ = build(a.config)
    day = dict(view, title="Nest", path=a.day_path, icon="mdi:google-nest", theme="Google Dark Theme")
    night = darken(dict(view, title="Nest night", path=a.night_path, icon="mdi:weather-night", theme="Hub Night"))

    msg = {"type": "lovelace/config"}
    if a.dashboard:
        msg["url_path"] = a.dashboard
    r = call(msg)
    if not r.get("success"):
        sys.exit("Can't read the dashboard (%s). Is it in storage mode (editable in the UI)?" % r.get("error"))
    cfg = r["result"]
    views = cfg.setdefault("views", [])
    for v in (day, night):
        i = next((n for n, x in enumerate(views) if x.get("path") == v["path"]), None)
        if i is None:
            views.append(v)
            print("add view     /%s (%s theme)" % (v["path"], v["theme"]))
        else:
            views[i] = v
            print("replace view /%s (%s theme)" % (v["path"], v["theme"]))
    if not a.apply:
        print("\nDry run. Add --apply to save.")
        return
    save = {"type": "lovelace/config/save", "config": cfg}
    if a.dashboard:
        save["url_path"] = a.dashboard
    r = call(save)
    print("saved" if r.get("success") else "save failed: %s" % r.get("error"))


if __name__ == "__main__":
    main()
