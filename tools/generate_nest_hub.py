"""Build the Nest Hub screen from the config: the dashboard view and the sensors package it uses.

    python tools/generate_nest_hub.py config/energy_monitoring.yaml
        -> build/views/nest_hub_view.json and build/packages/nest_hub.yaml

Usually you don't run this directly: tools/build.py and tools/install.py call it. The repo's
dashboards/nest_hub_view.json and packages/nest_hub.yaml are the example output (tools/build.py --examples).

The config's optional `nest_hub:` section sets the loads on the traffic light, the tariff (free, peak,
feed-in and super-export windows and prices) and entity renames. Anything left out keeps the defaults
below (GloBird ZEROHERO, washer / dryer / dishwasher). See docs/NEST_HUB.md.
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
        "free_cap_kwh": 50,              # free kWh per day before the shoulder price applies (0 = no cap)
        "peak": [16, 23],
        "peak_price": 0.605,
        "feed_in": {"hours": [16, 23], "price": 0.02},
        "super_export": {"hours": [18, 21], "price": 0.10, "cap_kwh": 15},   # extra credit on top of feed-in
        "credit": {"amount": 1.0, "hours": [18, 21], "max_import_kwh_per_hour": 0.03},  # daily credit (ZeroHero)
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
    vals = values(c)
    vals["EXTRA_ALERTS"] = alerts_jinja(c.get("extra_alerts"))
    view = json.loads(fill(open(os.path.join(ROOT, "templates", "nest_hub_view.json"), encoding="utf-8").read(), vals, rename))
    pkg = fill(open(os.path.join(ROOT, "templates", "nest_hub.yaml"), encoding="utf-8").read(), vals, rename)
    return view, pkg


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
