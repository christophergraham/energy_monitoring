"""Fetch each phase's unmetered reading (every recorded change) for a period -> data/phases.pkl

    python tools/backfill/fetch_phases.py --start "2026-11-27 00:00" [--end "2026-11-29 14:00"]
"""
import argparse, os, pickle, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import config, DATA  # noqa
from ha import call  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("--start", required=True); ap.add_argument("--end"); ap.add_argument("--config")
a = ap.parse_args(); C = config(a.config); TZ = C["timezone"]
A = pd.Timestamp(a.start, tz=TZ)
B = pd.Timestamp(a.end, tz=TZ) if a.end else pd.Timestamp.now(tz=TZ).floor("h")
out = {}
for ph in C["phases"]:
    ids = [f"sensor.phase_{ph}_untracked", f"sensor.phase_{ph}_unmetered"]
    ser = {}
    t = A
    while t < B:
        t2 = min(t + pd.Timedelta(hours=8), B)
        h = call({"type": "history/history_during_period", "start_time": t.tz_convert("UTC").isoformat(),
                  "end_time": t2.tz_convert("UTC").isoformat(), "entity_ids": ids, "minimal_response": True,
                  "no_attributes": True})["result"]
        for e in ids:
            ser.setdefault(e, []).extend((pd.Timestamp(x.get("lu", x.get("lc")), unit="s", tz="UTC"),
                                          pd.to_numeric(x["s"], errors="coerce")) for x in h.get(e, []))
        t = t2
    S = {}
    for e, v in ser.items():
        s = pd.Series(dict(v), dtype=float).sort_index()
        S[e] = s[~s.index.duplicated(keep="last")].dropna()
    um, ut = S.get(ids[1], pd.Series(dtype=float)), S.get(ids[0], pd.Series(dtype=float))
    first = um.index[0] if len(um) else B.tz_convert("UTC")
    # before the unmetered sensor existed, untracked was the same thing
    out[ph] = pd.concat([ut[ut.index < first], um]).sort_index()
    print(ph, len(out[ph]), "readings")
pickle.dump((A, B, out), open(os.path.join(DATA, "phases.pkl"), "wb"))
print("saved data/phases.pkl", A, "->", B)
