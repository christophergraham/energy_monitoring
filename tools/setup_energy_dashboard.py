"""Put phases, plugs, detected devices and losses into the Energy dashboard, nested correctly.

    python tools/setup_energy_dashboard.py config/energy_monitoring.yaml          # show what would change
    python tools/setup_energy_dashboard.py config/energy_monitoring.yaml --apply  # save it

Layout (what avoids double counting and grey "untracked consumption"):
    Phase A load            (top level)
      plugs on phase A      (included_in_stat = phase A load energy)
      detected devices on A (sensor.<device>_energy, nested the same way)
    Phase B ... / Phase C ...
    Battery & inverter losses (top level)
Home Assistant then shows "Phase A (untracked)" etc. by itself. Entries you added that this tool doesn't
manage are kept; nothing is removed unless you pass --prune.
"""
import argparse
import json
import sys

import yaml

sys.path.insert(0, "tools")
from ha import call, rest  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--prune", action="store_true", help="also remove entries not described by the config/detector")
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.config))
    phases = [str(p).lower() for p in cfg.get("phases", ["a", "b", "c"])]

    want = []
    for ph in phases:
        want.append({"stat_consumption": "sensor.phase_%s_load_energy" % ph, "stat_rate": "sensor.phase_%s_load" % ph,
                     "name": "Phase %s" % ph.upper()})
    for p in cfg.get("plugs", []):
        if not p.get("energy"):
            print("skip (no energy sensor in config):", p.get("name"))
            continue
        want.append({"stat_consumption": p["energy"], "stat_rate": p["entity"], "name": p.get("name"),
                     "included_in_stat": "sensor.phase_%s_load_energy" % str(p.get("phase", "a")).lower()})
    for s in rest("/api/states"):
        at = s.get("attributes", {})
        if at.get("detected") is True and s["entity_id"].endswith("_power") and at.get("phase"):
            e = s["entity_id"][:-6] + "_energy"
            want.append({"stat_consumption": e, "stat_rate": s["entity_id"],
                         "name": at.get("friendly_name", e).replace(" power", ""),
                         "included_in_stat": "sensor.phase_%s_load_energy" % at["phase"].lower()})
    if (cfg.get("meters") or {}).get("battery_power"):
        want.append({"stat_consumption": "sensor.battery_and_inverter_losses_energy",
                     "stat_rate": "sensor.battery_and_inverter_losses", "name": "Battery & inverter losses"})

    prefs = call({"type": "energy/get_prefs"})["result"]
    have = {d["stat_consumption"]: d for d in prefs.get("device_consumption", [])}
    wanted = {d["stat_consumption"]: d for d in want}
    out = []
    for d in prefs.get("device_consumption", []):
        k = d["stat_consumption"]
        if k in wanted:
            new = dict(d)
            new.update(wanted[k])
            if new != d:
                print("update:", k, {x: new.get(x) for x in ("name", "included_in_stat")})
            out.append(new)
        elif a.prune:
            print("remove:", k)
        else:
            out.append(d)
    for k, d in wanted.items():
        if k not in have:
            print("add:   ", k, "under", d.get("included_in_stat") or "(top level)")
            out.append(d)
    # parents must come before their children
    out.sort(key=lambda d: 0 if not d.get("included_in_stat") else 1)
    if a.apply:
        r = call({"type": "energy/save_prefs", "device_consumption": out})
        print("saved" if r.get("success") else r)
    else:
        print("\n(dry run: %d entries) - add --apply to save" % len(out))


if __name__ == "__main__":
    main()
