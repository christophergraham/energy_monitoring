"""Replay a short window on one phase and print the detector's story - the main tool for fixing mistakes.

    python tools/replay/story.py --phase b --start "2026-11-29 12:25" [--end "2026-11-29 13:10"] [--engine path]

Feeds every recorded reading through the fast pulse path and 5 s ticks through the decoder (like live),
prints each decision, short pulses, and the fingerprint vote for every finished run.
"""
import argparse, copy, os, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import config, engine, library  # noqa
from ha import call  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("--phase", required=True); ap.add_argument("--start", required=True)
ap.add_argument("--end"); ap.add_argument("--engine"); ap.add_argument("--config")
a = ap.parse_args(); C = config(a.config); TZ = C["timezone"]; ph = a.phase.lower()
ns = engine(a.engine); DEV, EX = library()
A = pd.Timestamp(a.start, tz=TZ); B = pd.Timestamp(a.end, tz=TZ) if a.end else pd.Timestamp.now(tz=TZ)
e = f"sensor.phase_{ph}_unmetered"
h = call({"type": "history/history_during_period", "start_time": A.tz_convert("UTC").isoformat(), "end_time": B.tz_convert("UTC").isoformat(),
          "entity_ids": [e], "minimal_response": True, "no_attributes": True})["result"].get(e, [])
ev = []
for x in h:
    try: ev.append((float(x.get("lu", x.get("lc"))), float(x["s"])))
    except (TypeError, ValueError): pass
lib = ns["Library"](copy.deepcopy(DEV)); lib.examples = copy.deepcopy(EX)
P = ns["Phase"](ph, lib)
fmt = lambda t: pd.Timestamp(t, unit="s", tz="UTC").tz_convert(TZ).strftime("%H:%M:%S")
runs = []


def on_event(r):
    pr, pu = lib.fingerprint_vote(r["ph"], r, True)
    top = sorted(((v, k) for k, v in pr.items()), reverse=True)[:3]
    runs.append("%s  %-20s %5d W %5d s   vote: %s" % (fmt(r["t0"]), r["dev"] or "unknown", r["dp"], r["dur"] or 0,
                                                      ", ".join("%s %d%%" % (k, 100 * v) for v, k in top) or "-"))


lib.on_event = on_event
if not ev: sys.exit("no readings")
nt = ev[0][0]; cur = ev[0][1]; pu = None
for t, x in ev:
    while nt <= t:
        P.sample(nt, cur, pd.Timestamp(nt, unit="s", tz="UTC").tz_convert(TZ).hour); nt += 5
    cur = x
    pu, e2 = P.pulse(pu, t, x)
    if e2 and e2[0] == "end":
        runs.append("%s  %-20s %5d W %5d s   (short pulse)" % (fmt(t), e2[1], e2[2], e2[3]))
        P.buf = [x] * 3; P.level = x; P.pend = None
print("== decisions"); [print(fmt(n[0]), n[1]) for n in P.log]
print("== finished runs"); [print(r) for r in runs]
print("== now:", {k: int(v["p"]) for k, v in P.on.items()}, "unknown", [int(u["p"]) for u in P.unknown], "background", int(P.base or 0))
