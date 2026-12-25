"""Build the Nest Hub screen from the config: the dashboard view and the sensors package it uses.

    python tools/generate_nest_hub.py config/energy_monitoring.yaml
        -> build/views/nest_hub_view.json and build/packages/nest_hub.yaml

Usually you don't run this directly: tools/build.py and tools/install.py call it. The repo's
dashboards/nest_hub_view.json and packages/nest_hub.yaml are the example output (tools/build.py --examples).

The config's optional `nest_hub:` section sets the loads on the traffic light, the tariff, the meters the
screen reads and entity renames. Anything left out keeps the defaults below (Sigenergy meters, GloBird
ZEROHERO, washer / dryer / dishwasher). See docs/NEST_HUB.md.

Tariffs: `type: fixed` (time-of-use: free, peak, feed-in and super-export windows and prices) or
`type: live` (a retailer with a live price sensor, e.g. Amber: the light waits for the forecast's next
cheap interval instead of a fixed free window, and today's cost uses the actual 5-minute prices).
The templates mark the parts that differ with [[FIXED]] ... [[/FIXED]] and [[LIVE]] ... [[/LIVE]].
"""
import argparse
import copy
import json
import os
import re

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")

DEFAULTS = {
    # kWh per run: the 80th percentile of a day's use from each appliance's smart plug works well
    "loads": [{"name": "Washer", "kwh": 1.1}, {"name": "Dryer", "kwh": 2.2}, {"name": "Dishwasher", "kwh": 1.5}],
    "tariff": {
        "supply": 1.815,                 # $ per day
        "shoulder": 0.55,                # $/kWh outside the free and peak windows
        "free": [11, 14],                # hours [from, to): free grid power (and the battery only has to last until "from")
        "free_cap_kwh": 50,              # free kWh per day (0 = no cap)
        "free_over_cap_price": 0.31,     # $/kWh for free-window kWh over the cap (GloBird ~31c, from a 25 Dec 2026 bill)
        "peak": [16, 23],
        "peak_price": 0.605,
        "feed_in": {"hours": [16, 23], "price": 0.02},
        "super_export": {"hours": [18, 21], "price": 0.10, "cap_kwh": 15},   # extra credit on top of feed-in
        "credit": {"amount": 1.0, "hours": [18, 21], "max_import_kwh_per_hour": 0.03},  # daily credit (ZeroHero)
    },
    # type: live (Amber and other live-price retailers). Prices in $/kWh; sell price positive = you're paid.
    "live": {
        "buy_price": "sensor.home_general_price",
        "sell_price": "sensor.home_feed_in_price",
        "buy_forecast": "sensor.home_general_forecast",   # attribute forecasts: [{start_time, per_kwh}, ...]
        "cheap_below": 0.15,             # at or below this the light says GO, run anything
        "expensive_above": 0.40,         # price dot turns red
        "spike_above": 1.00,             # alert line
        "supply": 1.40,                  # $ per day: daily supply + the retailer's fee per day
    },
    # What the screen reads. Each power meter: an entity, or {entity, sign, unit}. sign -1 if positive means
    # exporting (grid) or discharging (battery); unit W if it reports watts. battery_capacity: entity or kWh.
    "meters": {
        "grid": "sensor.sigen_plant_grid_active_power",           # positive = buying
        "solar": "sensor.sigen_plant_pv_power",
        "house": "sensor.sigen_plant_consumed_power",
        "battery": "sensor.sigen_plant_battery_power",            # positive = charging
        "battery_soc": "sensor.sigen_plant_battery_state_of_charge",
        "battery_capacity": "sensor.sigen_plant_rated_energy_capacity",
        "grid_import_kwh": "sensor.power_meter_consumption",      # total kWh bought (only goes up)
        "grid_export_kwh": "sensor.power_meter_exported",         # total kWh sold
    },
    "rename": {},                        # {entity id in the template: your entity id}
    # extra lines in the alert strip: {when: a Jinja test (no braces), text: what to show}
    "extra_alerts": [],
}


def merge(a, b):
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def hour_label(h):
    h = int(h) % 24
    return "12am" if h == 0 else "12pm" if h == 12 else ("%dam" % h if h < 12 else "%dpm" % (h - 12))


def span_label(a, b):
    la, lb = hour_label(a), hour_label(b)
    return (la[:-2] if la[-2:] == lb[-2:] else la) + "–" + lb


def cents(p):
    return "%dc" % int(p * 100 + 1e-6)


def num(x):
    return ("%g" % x) if isinstance(x, float) else str(x)


POWER_METERS = ("grid", "solar", "house", "battery")

# The live tariff's "how long must the battery last" maths, shared by the light and sensor.hub_battery_outlook.
# Needs pn / pa / pm (night, aircon and morning kWh), soc and cap set before it. Sets pr, fi (prices now), cheap,
# nx.t (next cheap interval) and nx.e (end of the current cheap run), hrs (hours until cheap), need (kWh) and
# socp (battery level expected by 4pm if it keeps charging from solar).
# Night hours (6pm-6am) use the night + aircon kWh; 6-10am the morning kWh; daytime is left to solar.
LIVE_RUNWAY = (
    "{%- set pr = states('@BUY_PRICE@') | float(0) -%}{%- set fi = states('@SELL_PRICE@') | float(0) -%}"
    "{%- set cheap = has_value('@BUY_PRICE@') and pr <= @CHEAP_BELOW@ -%}"
    "{%- set fcs = state_attr('@BUY_FORECAST@', 'forecasts') or [] -%}{%- set nx = namespace(t=none, e=none) -%}"
    "{%- for f in fcs -%}{%- set fs = f.start_time | as_datetime -%}"
    "{%- if nx.t is none and fs > now() and f.per_kwh | float(9) <= @CHEAP_BELOW@ -%}{%- set nx.t = fs -%}{%- endif -%}"
    "{%- if cheap and nx.e is none and fs > now() and f.per_kwh | float(0) > @CHEAP_BELOW@ -%}{%- set nx.e = fs -%}{%- endif -%}"
    "{%- endfor -%}"
    "{%- set until = nx.t if nx.t is not none else (((fcs | last).end_time | as_datetime) if fcs | count > 0 else now() + timedelta(hours=12)) -%}"
    "{%- set hrs = [0, (until - now()).total_seconds() / 3600] | max -%}"
    "{%- set nh = namespace(n=0, d=0) -%}{%- for i in range((hrs * 4) | round(0, 'ceil') | int) -%}"
    "{%- set hh = (now() + timedelta(minutes=15 * i)).hour -%}"
    "{%- if hh >= 18 or hh < 6 -%}{%- set nh.n = nh.n + 0.25 -%}{%- elif hh < 10 -%}{%- set nh.d = nh.d + 0.25 -%}{%- endif -%}"
    "{%- endfor -%}{%- set need = ((pn + pa) * nh.n / 12 + pm * nh.d / 4) / 0.95 -%}"
    # charging from solar before 4pm: count half the current rate until then (capped at full)
    "{%- set bnow = states('sensor.sigen_plant_battery_power') | float(0) -%}"
    "{%- set h16 = [0, (16 * 60 - now().hour * 60 - now().minute) / 60] | max if now().hour >= 6 else 0 -%}"
    "{%- set socp = [100, soc + ([0, bnow] | max) * 0.5 * h16 / cap * 100] | min if cap > 0 else soc -%}")


def meter(c, key):
    """(entity, factor) for a meter: factor = sign / 1000 for W."""
    m = c["meters"][key]
    if isinstance(m, dict):
        ent, sign, unit = m["entity"], m.get("sign", 1), str(m.get("unit", "kW"))
    else:
        ent, sign, unit = m, 1, "kW"
    return ent, sign * (0.001 if unit == "W" else 1)


def select(text, mode):
    """Keep the [[FIXED]] or [[LIVE]] parts of a template."""
    drop, keep = ("LIVE", "FIXED") if mode == "fixed" else ("FIXED", "LIVE")
    text = re.sub(r"(?ms)^\[\[%s\]\]\n.*?^\[\[/%s\]\]\n" % (drop, drop), "", text)
    text = re.sub(r"(?s)\[\[%s\]\].*?\[\[/%s\]\]" % (drop, drop), "", text)
    text = re.sub(r"(?m)^\[\[/?%s\]\]\n" % keep, "", text)
    return re.sub(r"\[\[/?%s\]\]" % keep, "", text)


def values(c):
    t = c["tariff"]
    f0, f1 = t["free"]
    p0, p1 = t["peak"]
    fe = t.get("feed_in") or {"hours": [0, 0], "price": 0}
    se = t.get("super_export") or {"hours": [0, 0], "price": 0, "cap_kwh": 0}
    cr = t.get("credit") or {"amount": 0, "hours": [0, 0], "max_import_kwh_per_hour": 0}
    sell = se["hours"] if se.get("price") else fe["hours"]
    return {
        "LOADS": "[" + ", ".join("('%s', %s)" % (l["name"].replace("'", ""), num(float(l["kwh"]))) for l in c["loads"]) + "]",
        "FREE_FROM": f0, "FREE_TO": f1, "FREE_FROM_MIN": f0 * 60, "MORNING_MIN": max(60, (f0 - 6) * 60),
        "FREE_FROM_LABEL": hour_label(f0), "FREE_TO_LABEL": hour_label(f1), "FREE_CAP": t.get("free_cap_kwh") or 9999,
        "FREE_OVER": num(t["free_over_cap_price"] if t.get("free_over_cap_price") is not None else t["shoulder"]),
        "PEAK_FROM": p0, "PEAK_TO": p1, "PEAK_TO_LABEL": hour_label(p1), "PEAK": num(t["peak_price"]),
        "PEAK_PRICE": cents(t["peak_price"]), "SHOULDER": num(t["shoulder"]), "SHOULDER_PRICE": cents(t["shoulder"]),
        "SUPPLY": num(t["supply"]),
        "FEED_FROM": fe["hours"][0], "FEED_TO": fe["hours"][1], "FEED": num(fe["price"]), "FEED_PRICE": cents(fe["price"]),
        "SUPER_FROM": se["hours"][0], "SUPER_TO": se["hours"][1], "SUPER": num(se["price"]),
        "SUPER_PRICE": cents(se["price"]), "SUPER_CAP": se.get("cap_kwh") or 9999,
        "SELL_FROM": sell[0], "SELL_LABEL": span_label(*sell), "SELL_TO_LABEL": hour_label(sell[1]),
        "ZH_FROM": cr["hours"][0], "ZH_TO": cr["hours"][1], "ZH_MAX": num(cr["max_import_kwh_per_hour"]),
        "ZH_CREDIT": num(cr["amount"]) if isinstance(cr["amount"], float) and cr["amount"] != int(cr["amount"]) else int(cr["amount"]),
    }


def alerts_jinja(alerts):
    """The config's extra_alerts as Jinja that adds to the alert list (al.l), JSON-escaped for the view."""
    out = ""
    for a in alerts or []:
        text = str(a["text"]).replace("\\", "").replace("'", "\\'")
        out += "{%%- if %s -%%}{%%- set al.l = al.l + ['%s'] -%%}{%%- endif -%%}\n" % (a["when"].strip(), text)
    return json.dumps(out, ensure_ascii=False)[1:-1]


def fill(text, vals, rename):
    for k, v in vals.items():
        text = text.replace("@%s@" % k, str(v))
    left = re.findall(r"@[A-Z_]+@", text)
    assert not left, "unfilled placeholders: %s" % sorted(set(left))
    for old, new in (rename or {}).items():
        text = re.sub(r"(?<![\w.])%s(?![\w])" % re.escape(old), new, text)
    return text


def live_values(c, vals):
    lv = c["live"]
    vals.update({"BUY_PRICE": lv["buy_price"], "SELL_PRICE": lv["sell_price"], "BUY_FORECAST": lv["buy_forecast"],
                 "CHEAP_BELOW": num(float(lv["cheap_below"])), "EXPENSIVE_ABOVE": num(float(lv["expensive_above"])),
                 "SPIKE_ABOVE": num(float(lv["spike_above"]))})
    if str(c["tariff"].get("type", "fixed")) == "live":
        vals["SUPPLY"] = num(float(lv["supply"]))


def apply_meters(text, c, json_text):
    """Swap the default (Sigenergy) meter entities for the config's, with sign and unit factors."""
    for key, default in DEFAULTS["meters"].items():
        mine = c["meters"].get(key, default)
        if key == "battery_capacity" and isinstance(mine, (int, float)):
            text = text.replace("states('%s') | float(32.24)" % default, num(float(mine)))
            q = '\\"%s\\"' % default if json_text else '"%s"' % default
            text = text.replace(q + ", ", "").replace(", " + q, "")
            continue
        ent = mine["entity"] if isinstance(mine, dict) else mine
        text = re.sub(r"(?<![\w.])%s(?![\w])" % re.escape(default), ent, text)
        if key in POWER_METERS:
            _, k = meter(c, key)
            if k != 1:
                text = text.replace("states('%s') | float(0)" % ent, "(states('%s') | float(0) * %s)" % (ent, num(float(k))))
    return text


def build(config_path=None):
    """(view, package text) for a config file (or a config dict). The config's top-level `rename:` applies too;
    nest_hub.rename wins where both name the same entity."""
    if isinstance(config_path, dict):
        cfg = config_path
    else:
        cfg = yaml.safe_load(open(config_path, encoding="utf-8")) if config_path else {}
    cfg = cfg or {}
    c = merge(DEFAULTS, cfg.get("nest_hub"))
    rename = dict(cfg.get("rename") or {}, **(c["rename"] or {}))
    mode = str(c["tariff"].get("type", "fixed"))
    if mode not in ("fixed", "live"):
        raise SystemExit("nest_hub.tariff.type must be fixed or live, not %r" % mode)
    vals = values(c)
    live_values(c, vals)
    vals["EXTRA_ALERTS"] = alerts_jinja(c.get("extra_alerts"))
    out = []
    for name, is_json in (("nest_hub_view.json", True), ("nest_hub.yaml", False)):
        text = select(open(os.path.join(ROOT, "templates", name), encoding="utf-8").read(), mode)
        text = text.replace("@LIVE_RUNWAY@", LIVE_RUNWAY)
        text = apply_meters(fill(text, vals, rename), c, is_json)
        out.append(text)
    return json.loads(out[0]), out[1]


def darken(view):
    """The night view: black backgrounds and the whole screen at 60% brightness. (The cards set their own
    background colours, so a theme alone barely dims them.)"""
    s = json.dumps(view).replace("#111214", "#000000").replace("#1b1c1e", "#0a0a0b")
    s = s.replace("background: #000000; }", "background: #000000; filter: brightness(0.6); }", 1)
    return json.loads(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", nargs="?", help="energy_monitoring.yaml (optional: defaults without it)")
    ap.add_argument("--view", default=os.path.join(ROOT, "build", "views", "nest_hub_view.json"))
    ap.add_argument("--package", default=os.path.join(ROOT, "build", "packages", "nest_hub.yaml"))
    a = ap.parse_args()
    for p in (a.view, a.package):
        os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    view, pkg = build(a.config)
    json.dump(view, open(a.view, "w", encoding="utf-8", newline="\n"), indent=1, ensure_ascii=False)
    open(a.package, "w", encoding="utf-8", newline="\n").write(pkg)
    print("wrote", os.path.normpath(a.view), "and", os.path.normpath(a.package))


if __name__ == "__main__":
    main()
