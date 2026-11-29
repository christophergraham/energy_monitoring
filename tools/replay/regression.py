"""Regression check: replay data/phases.pkl (from tools/backfill/fetch_phases.py) with two engine versions and
compare kWh per device and unexplained kWh per phase. Run it before deploying any detector change.

    python tools/replay/regression.py --old old_detector.py [--new pyscript/appliance_detector.py]
"""
import argparse, copy, os, pickle, sys, time
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import config, engine, library, DATA  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("--old"); ap.add_argument("--new"); ap.add_argument("--config")
a = ap.parse_args(); C = config(a.config); TZ = C["timezone"]
DEV, EX = library()
_, _, PHS = pickle.load(open(os.path.join(DATA, "phases.pkl"), "rb"))


def run(path):
    ns = engine(path); lib = ns["Library"](copy.deepcopy(DEV)); lib.examples = copy.deepcopy(EX)
    E, U = {}, {}
    for ph in C["phases"]:
        s = PHS[ph].tz_convert(TZ); s = s[~s.index.duplicated(keep="last")].dropna().resample("5s").last().ffill().dropna()
        P = ns["Phase"](ph, lib); U[ph] = 0.0
        for t, x in s.items():
            P.sample(t.timestamp(), float(x), t.hour)
            for k in P.on: E[k] = E.get(k, 0) + P.on[k]["p"] * 5 / 3.6e6
            for u in P.unknown: U[ph] += u["p"] * 5 / 3.6e6
    return E, U


res = {}
for name, path in (("old", a.old), ("new", a.new)):
    if name == "old" and not path: continue
    t = time.time(); res[name] = run(path); print(name, "replayed in", round(time.time() - t, 1), "s")
rows = sorted(set(k for r in res.values() for k in r[0]))
print("%-22s %8s %8s" % ("device kWh", "old", "new"))
for k in rows:
    print("%-22s %8s %8.3f" % (k, ("%.3f" % res["old"][0].get(k, 0)) if "old" in res else "-", res["new"][0].get(k, 0)))
for ph in C["phases"]:
    print("%-22s %8s %8.3f" % ("unknown, phase " + ph.upper(), ("%.3f" % res["old"][1][ph]) if "old" in res else "-", res["new"][1][ph]))
