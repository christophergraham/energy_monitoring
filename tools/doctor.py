"""Check a setup: is the config right for this house, and is Home Assistant running what the repo ships?

    python tools/doctor.py config/energy_monitoring.yaml
    python tools/doctor.py config/energy_monitoring.yaml --plugs      # also check each plug's phase (slower)

Read-only: it changes nothing. Needs HA_URL and HA_TOKEN (see tools/ha.py). Each line is ok / WARN / FAIL with
what to do. Checks:
  config     parses, known version, phases / plugs / meters filled in
  entities   every entity the config names exists, has a value, and is in W or kW
  speed      the per-phase grid readings update every few seconds (the detector needs <= 5 s)
  signs      the grid, solar, battery and house readings add up with the signs in the config
  plugs      (--plugs) each plug's switch-ons show up on the phase the config puts it on
  installed  the files in Home Assistant are the ones tools/install.py would write now (no local edits,
             nothing out of date after a git pull), the detector is running this repo's version
  ha         pyscript loaded, packages enabled, Nest Hub prerequisites (card-mod, casting), hub sensors have values
  nest       the screen's meters exist, are in the unit the config says and add up with its signs; live prices
"""
import argparse
import datetime
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from build import CONFIG_VERSION, build, load_config  # noqa: E402

results = []


def report(level, name, msg=""):
    results.append(level)
    print("%-5s %-34s %s" % (level, name, msg))


def num(s):
    try:
        return float(s["state"])
    except (TypeError, ValueError, KeyError):
        return None


def watts(s):
    v = num(s)
    if v is None:
        return None
    return v * 1000 if (s.get("attributes") or {}).get("unit_of_measurement") == "kW" else v


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("--ha-config", help="Home Assistant's config folder, to compare the installed files")
    ap.add_argument("--plugs", action="store_true", help="check each plug's phase from the last day's history")
    a = ap.parse_args()

    # ---- config
    try:
        cfg = load_config(a.config)
    except SystemExit as e:
        report("FAIL", "config", str(e))
        return finish()
    except Exception as e:
        report("FAIL", "config", "doesn't parse: %s" % e)
        return finish()
    report("ok" if cfg.get("version", CONFIG_VERSION) == CONFIG_VERSION else "WARN", "config version",
           "version %s" % cfg.get("version", "(not set: add version: %d)" % CONFIG_VERSION))
    m = cfg.get("meters") or {}
    phases = [str(p).lower() for p in cfg.get("phases", ["a", "b", "c"])]
    plugs = cfg.get("plugs") or []
    if not m.get("house_power"):
        report("FAIL", "config meters", "meters.house_power is missing")
    if len(phases) > 1 and set((m.get("grid_phase_power") or {})) != set(phases):
        report("FAIL", "config meters", "meters.grid_phase_power needs one entity per phase %s" % phases)
    bad = [p.get("name", p.get("entity")) for p in plugs if str(p.get("phase", "a")).lower() not in phases]
    report("FAIL" if bad else "ok", "config plugs", ("phase not in %s: %s" % (phases, bad)) if bad else "%d plug(s)" % len(plugs))
    try:
        files, views, ins = build(a.config)
        report("ok", "config builds", "%d file(s), %d view(s)" % (len(files), len(views)))
    except SystemExit as e:
        report("FAIL", "config builds", str(e))
        return finish()

    if not os.environ.get("HA_TOKEN"):
        report("WARN", "home assistant", "set HA_URL and HA_TOKEN to check the live system")
        return finish()
    import ha
    states = {s["entity_id"]: s for s in ha.rest("/api/states")}

    # ---- entities
    named = {}
    for k, v in m.items():
        if isinstance(v, dict):
            for ph, e in v.items():
                named[e] = "meters.%s.%s" % (k, ph)
        elif isinstance(v, str) and "." in v:
            named[v] = "meters." + k
    for p in plugs:
        named[p["entity"]] = "plug %s" % p.get("name", "")
        if p.get("energy"):
            named[p["energy"]] = "plug %s energy" % p.get("name", "")
    missing, dead, units = [], [], []
    for e, where in named.items():
        s = states.get(e)
        if s is None:
            missing.append("%s (%s)" % (e, where))
        elif s["state"] in ("unavailable", "unknown"):
            dead.append("%s (%s)" % (e, where))
        elif "energy" not in where and (s.get("attributes") or {}).get("unit_of_measurement") not in ("W", "kW", "var", "kvar"):
            units.append("%s is in %r" % (e, (s.get("attributes") or {}).get("unit_of_measurement")))
    report("FAIL" if missing else "ok", "entities exist", "; ".join(missing) or "%d named in the config" % len(named))
    report("WARN" if dead else "ok", "entities have values", "; ".join(dead) or "")
    report("FAIL" if units else "ok", "entities in W / kW", "; ".join(units) or "")
    for old, new in (cfg.get("rename") or {}).items():
        if new not in states:
            report("WARN", "rename", "%s -> %s: no such entity in Home Assistant" % (old, new))

    # ---- update speed of the per-phase grid readings
    gp = m.get("grid_phase_power") or {}
    if gp:
        end = datetime.datetime.now(datetime.timezone.utc)
        start = end - datetime.timedelta(hours=1)
        h = ha.rest(("/api/history/period/%s?end_time=%s&filter_entity_id=%s&minimal_response&no_attributes"
                     % (start.isoformat(), end.isoformat(), ",".join(gp.values()))).replace("+", "%2B"))
        for series in h or []:
            if len(series) < 3:
                continue
            t = [datetime.datetime.fromisoformat(x["last_changed"]) for x in series if x.get("last_changed")]
            gaps = [(b - a2).total_seconds() for a2, b in zip(t, t[1:])]
            med = statistics.median(gaps)
            eid = series[0].get("entity_id")
            report("ok" if med <= 5.5 else ("WARN" if med <= 15 else "FAIL"), "speed " + (eid or "?").split(".")[-1][-30:],
                   "updates every %.1f s (median, last hour)%s" % (med, "" if med <= 5.5 else
                   " - the detector needs <= 5 s: raise the integration's poll rate (docs/INTEGRATIONS.md)"))

    # ---- signs / energy balance (right now)
    def W(e, sign=1):
        s = states.get(e)
        v = watts(s) if s else None
        return None if v is None else v * sign
    house = W(m.get("house_power"))
    if gp and house is not None:
        g = [W(e, m.get("grid_phase_sign", 1)) for e in gp.values()]
        if None not in g and m.get("grid_power"):
            whole = W(m["grid_power"], m.get("grid_sign", 1))
            if whole is not None:
                ok = abs(sum(g) - whole) <= max(300, 0.15 * abs(whole))
                report("ok" if ok else "FAIL", "signs: phases vs grid",
                       "phases %.0f W, grid meter %.0f W%s" % (sum(g), whole, "" if ok else
                       " - check grid_phase_sign / grid_sign (positive must mean buying)"))
        if None not in g and m.get("solar_power") and m.get("battery_power"):
            pv, bat = W(m["solar_power"]), W(m["battery_power"], m.get("battery_sign", 1))
            if pv is not None and bat is not None:
                gap = sum(g) + pv - bat - house
                ok = abs(gap) <= max(400, 0.1 * (abs(sum(g)) + abs(pv) + abs(bat) + abs(house)))   # losses ~5-10%
                report("ok" if ok else "WARN", "signs: energy balance",
                       "grid %.0f + solar %.0f - battery charging %.0f vs house %.0f (gap %.0f W)%s"
                       % (sum(g), pv, bat, house, gap, "" if ok else
                          " - a sign is probably flipped (battery_sign: 1 means positive = charging)"))

    # ---- plug phases from history
    if a.plugs and gp and len(phases) > 1:
        import bisect
        end = datetime.datetime.now(datetime.timezone.utc)
        start = end - datetime.timedelta(hours=12)

        def hist(e):
            try:
                h = ha.rest(("/api/history/period/%s?end_time=%s&filter_entity_id=%s&minimal_response&no_attributes"
                             % (start.isoformat(), end.isoformat(), e)).replace("+", "%2B")) or []
            except Exception:
                return [], []
            ts, vs = [], []
            for x in (h[0] if h else []):
                try:
                    v = float(x["state"])
                except (KeyError, ValueError, TypeError):
                    continue
                ts.append(datetime.datetime.fromisoformat(x["last_changed"]).timestamp())
                vs.append(v)
            return ts, vs
        unit = {e: 1000 if (states.get(e, {}).get("attributes") or {}).get("unit_of_measurement") == "kW" else 1
                for e in [p["entity"] for p in plugs] + list(gp.values())}
        phase_h = {ph: hist(gp[ph]) for ph in phases}

        def at(series, t):
            i = bisect.bisect_right(series[0], t) - 1
            return series[1][i] if i >= 0 else None
        by = {p["entity"]: hist(p["entity"]) for p in plugs if p["entity"] in states}
        for p in plugs:
            ts, vs = by.get(p["entity"]) or ([], [])
            steps = [(t, x - y) for t, x, y in zip(ts[1:], vs[1:], vs) if abs(x - y) * unit[p["entity"]] >= 400]
            if len(steps) < 3:
                report("ok", "plug phase " + p.get("name", "")[:23], "too few switch-ons in 12 h to check")
                continue
            votes = {ph: 0 for ph in phases}
            for t, d in steps[:200]:
                best, bd = None, 0
                for ph in phases:
                    b, c = at(phase_h[ph], t - 6), at(phase_h[ph], t + 6)
                    if b is None or c is None:
                        continue
                    dd = (c - b) * unit[gp[ph]] * m.get("grid_phase_sign", 1) * (1 if d > 0 else -1)
                    if dd > bd:
                        best, bd = ph, dd
                if best:
                    votes[best] += 1
            win = max(votes, key=votes.get)
            mine = str(p.get("phase", "a")).lower()
            ok = win == mine or votes[win] < 4 or votes[win] < 2 * votes[mine] + 2   # only clear evidence
            report("ok" if ok else "WARN", "plug phase " + p.get("name", "")[:23],
                   "%s (votes %s)%s" % (mine.upper(), " ".join("%s:%d" % (k.upper(), v) for k, v in votes.items()),
                                        "" if ok else " - looks like phase %s: change phase: in the config" % win.upper()))

    # ---- installed files
    root = a.ha_config or ins.get("ha_config")
    if root and os.path.isdir(root):
        src = os.path.normcase(os.path.abspath(a.config))
        if os.path.normcase(os.path.abspath(os.path.join(root, "energy_monitoring.yaml"))) == src:
            files.pop("energy_monitoring.yaml", None)
        stale = []
        for rel, text in files.items():
            try:
                cur = open(os.path.join(root, rel), encoding="utf-8").read().replace("\r\n", "\n")
            except FileNotFoundError:
                stale.append(rel + " (missing)")
                continue
            if cur != text:
                stale.append(rel)
        for rel in ins.get("remove", []):
            if os.path.exists(os.path.join(root, rel)):
                stale.append(rel + " (should be removed)")
        report("WARN" if stale else "ok", "installed files", ("differ from a fresh build: %s - run tools/install.py"
                                                               % ", ".join(stale)) if stale else "%d up to date" % len(files))
        conf = open(os.path.join(root, "configuration.yaml"), encoding="utf-8").read() if os.path.exists(os.path.join(root, "configuration.yaml")) else ""
        report("ok" if re.search(r"packages:\s*!include_dir", conf) else "FAIL", "packages enabled",
               "" if re.search(r"packages:\s*!include_dir", conf) else "configuration.yaml: homeassistant: packages: !include_dir_named packages")
    else:
        report("WARN", "installed files", "set install.ha_config (or --ha-config) to compare the installed files")

    # ---- Home Assistant side
    services = {d["domain"]: d["services"] for d in ha.rest("/api/services")}
    report("ok" if "pyscript" in services else "FAIL", "pyscript", "" if "pyscript" in services else "install pyscript (HACS) and add pyscript: to configuration.yaml")
    marker = re.search(r"appliance_detector loaded \(marker (\w+)\)", open(os.path.join(ROOT, "pyscript", "appliance_detector.py"), encoding="utf-8").read())
    logs = ha.call({"type": "system_log/list"}).get("result") or []
    seen = []
    for entry in logs:
        for msg in entry.get("message") or []:
            seen += re.findall(r"appliance_detector loaded \(marker (\w+)\)", msg)
    if marker:
        if seen:
            report("ok" if marker.group(1) in seen else "WARN", "detector version",
                   "loaded %s, repo %s%s" % (", ".join(sorted(set(seen))), marker.group(1),
                                            "" if marker.group(1) in seen else " - install, then pyscript.reload"))
        else:
            report("WARN", "detector version", "no 'appliance_detector loaded' line in the log since the last restart")
    if any(p in ins["packages"] for p in ("nest_hub", "nest_hub_theme")) or views:
        res = ha.call({"type": "lovelace/resources"})
        urls = " ".join(r.get("url", "") for r in (res.get("result") or []))
        report("ok" if "card-mod" in urls else "FAIL", "nest: card-mod", "" if "card-mod" in urls else "install card-mod (HACS > Frontend)")
        entries = ha.rest("/api/config/config_entries/entry") or []
        cast = any(e.get("domain") == "continuously_casting_dashboards" for e in entries)
        report("ok" if cast else "WARN", "nest: casting", "" if cast else "Continuously Casting Dashboards isn't set up (docs/NEST_HUB.md)")
        import generate_nest_hub as gnh
        nc = gnh.merge(gnh.DEFAULTS, cfg.get("nest_hub"))
        rn = dict(cfg.get("rename") or {}, **(nc.get("rename") or {}))
        flows = {}
        for key in gnh.DEFAULTS["meters"]:
            spec = nc["meters"].get(key)
            if key == "battery_capacity" and isinstance(spec, (int, float)):
                continue
            ent = spec["entity"] if isinstance(spec, dict) else spec
            ent = rn.get(ent, ent)
            s = states.get(ent)
            if s is None or s["state"] in ("unavailable", "unknown"):
                report("FAIL" if s is None else "WARN", "nest meter " + key, "%s %s - set nest_hub.meters.%s"
                       % (ent, "doesn't exist" if s is None else "has no value", key))
                continue
            if key in gnh.POWER_METERS:
                unit = (s.get("attributes") or {}).get("unit_of_measurement")
                want = str(spec.get("unit", "kW")) if isinstance(spec, dict) else "kW"
                if unit != want:
                    report("FAIL", "nest meter " + key, "%s is in %s but the config says %s: add unit: %s" % (ent, unit, want, unit))
                    continue
                _, k = gnh.meter(nc, key)
                flows[key] = num(s) * k
        if len(flows) == 4:
            gap = flows["grid"] + flows["solar"] - flows["battery"] - flows["house"]
            ok = abs(gap) <= max(0.4, 0.1 * sum(abs(x) for x in flows.values()))   # losses ~5-10%
            report("ok" if ok else "FAIL", "nest meter signs",
                   "grid %.1f + solar %.1f - battery charging %.1f vs house %.1f kW%s" % (flows["grid"], flows["solar"], flows["battery"],
                   flows["house"], "" if ok else " - doesn't add up: check sign: -1 on nest_hub.meters.grid / battery"))
        if str((nc.get("tariff") or {}).get("type", "fixed")) == "live":
            lv = nc["live"]
            for key in ("buy_price", "sell_price", "buy_forecast"):
                s = states.get(lv[key])
                good = s is not None and s["state"] not in ("unavailable", "unknown")
                if good and key == "buy_forecast":
                    good = bool((s.get("attributes") or {}).get("forecasts"))
                report("ok" if good else "FAIL", "nest live " + key, "%s%s" % (lv[key], "" if good else
                       " - missing, no value or no forecasts attribute: set nest_hub.live.%s" % key))
        hub = [e for e in states if e.startswith("sensor.hub_")]
        bad = [e for e in hub if states[e]["state"] in ("unavailable", "unknown")]
        report("WARN" if bad or not hub else "ok", "nest: hub sensors",
               ("no values: %s" % ", ".join(bad)) if bad else ("%d with values" % len(hub) if hub else "none found: install nest_hub"))
    return finish()


def finish():
    f, w = results.count("FAIL"), results.count("WARN")
    print("\n%d problem(s), %d warning(s)" % (f, w) if f or w else "\nall good")
    sys.exit(1 if f else 0)


if __name__ == "__main__":
    main()
