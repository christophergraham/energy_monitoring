"""Fetch whole days of house, per-phase vote meter and plug readings -> data/day_YYYY-MM-DD.pkl
Only needed to replay a period from before the per-phase sensors existed (replay.py --house-until).

    python tools/backfill/fetch_days.py 2026-11-27 2026-11-28
"""
import argparse, os, pickle, sys, time
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import config, DATA  # noqa
from ha import call  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("days", nargs="+"); ap.add_argument("--config")
a = ap.parse_args(); C = config(a.config); TZ = C["timezone"]; m = C["meters"]
ids = [m["house_power"]] + list((m.get("vote_phase_power") or {}).values()) + [p["entity"] for p in C.get("plugs", [])]
for day in a.days:
    f = os.path.join(DATA, f"day_{day}.pkl")
    if os.path.exists(f):
        continue
    A = pd.Timestamp(day, tz=TZ); B = A + pd.Timedelta(days=1); t = time.time()
    r = call({"type": "history/history_during_period", "start_time": A.tz_convert("UTC").isoformat(),
              "end_time": B.tz_convert("UTC").isoformat(), "entity_ids": ids, "minimal_response": True, "no_attributes": True})["result"]
    out = {}
    for e, v in r.items():
        s = pd.Series({pd.Timestamp(x.get("lu", x.get("lc")), unit="s", tz="UTC"): pd.to_numeric(x["s"], errors="coerce") for x in v}, dtype=float).sort_index()
        out[e] = s[~s.index.duplicated(keep="last")]
    pickle.dump(out, open(f, "wb"))
    print(day, len(out), "entities", round(time.time() - t, 1), "s")
