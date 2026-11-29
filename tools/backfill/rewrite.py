"""Write the replayed kWh into the Energy dashboard's statistics (devices + per-phase untracked).

    python tools/backfill/rewrite.py           # dry run: old vs new kWh per day
    python tools/backfill/rewrite.py --apply   # write it
    --keep coffee_machine,...                  # devices whose live-recorded kWh should be kept (e.g. ones only
                                               # caught by the fast pulse path before you had fast history)

How: recorder/import_statistics rewrites the hourly sums from the start of the replay, then
recorder/adjust_sum_statistics shifts every later row (long- and short-term) so the live sensor carries on
from the new total - no negative hours.
"""
import argparse, os, pickle, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import config, library, DATA  # noqa
from ha import call  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("--config"); ap.add_argument("--apply", action="store_true"); ap.add_argument("--keep", default="")
a = ap.parse_args(); C = config(a.config); TZ = C["timezone"]
DEV, _ = library()
A, H_end, E = pickle.load(open(os.path.join(DATA, "replay.pkl"), "rb"))
A = A.floor("h"); hours = pd.date_range(A, H_end, freq="h", inclusive="left"); E = E.reindex(hours).fillna(0)
PLUGS = {ph: [p["energy"] for p in C.get("plugs", []) if p["phase"] == ph and p.get("energy")] for ph in C["phases"]}
ids = [f"sensor.{k}_energy" for k in DEV] + [f"sensor.phase_{p}_{x}_energy" for p in C["phases"] for x in ("load", "untracked")] + sum(PLUGS.values(), [])
r = call({"type": "recorder/statistics_during_period", "start_time": A.tz_convert("UTC").isoformat(), "end_time": H_end.tz_convert("UTC").isoformat(),
          "statistic_ids": ids, "period": "hour", "types": ["sum", "state", "change"]})["result"]
st = {k: {pd.Timestamp(x["start"], unit="ms", tz="UTC").tz_convert(TZ): x for x in v} for k, v in r.items()}


def meta(i):
    return {"has_mean": False, "mean_type": 0, "has_sum": True, "name": None, "source": "recorder", "statistic_id": i,
            "unit_of_measurement": "kWh", "unit_class": "energy"}


def write(i, ser, label):
    rows = st.get(i, {})
    old_last = rows[max(rows)]["sum"] if rows else 0.0
    prev = [x for h, x in sorted(rows.items()) if h < A]
    before = prev[-1]["sum"] if prev else 0.0
    cum = ser.cumsum() + before; new_last = float(cum.iloc[-1])
    out = [{"start": h.tz_convert("UTC").isoformat(), "state": (rows[h]["state"] if h in rows and rows[h].get("state") is not None else 0.0),
            "sum": float(c)} for h, c in cum.items()]
    old = pd.Series({h: (rows[h].get("change") or 0.0) for h in hours if h in rows}, dtype=float)
    od = old.groupby(old.index.date).sum().round(2).tolist() if len(old) else "-"
    print(f"{label:24} old {od}  new {ser.groupby(ser.index.date).sum().round(2).tolist()}")
    if not a.apply: return
    call({"type": "recorder/import_statistics", "metadata": meta(i), "stats": out})
    d = new_last - old_last
    if abs(d) > 0.0005:
        call({"type": "recorder/adjust_sum_statistics", "statistic_id": i, "start_time": H_end.tz_convert("UTC").isoformat(),
              "adjustment": d, "adjustment_unit_of_measurement": "kWh"})


keep = [k for k in a.keep.split(",") if k]
for k in DEV:
    if k in keep:
        rows = st.get(f"sensor.{k}_energy", {})
        E[k] = pd.Series({h: max(0.0, (rows[h].get("change") or 0.0)) if h in rows else 0.0 for h in hours})
        continue
    write(f"sensor.{k}_energy", E[k], k)
for p in C["phases"]:
    lrows = st.get(f"sensor.phase_{p}_load_energy", {})
    load = pd.Series({h: max(0.0, (lrows[h].get("change") or 0.0)) if h in lrows else 0.0 for h in hours})
    plug = pd.Series(0.0, index=hours)
    for i in PLUGS[p]:
        for h, x in st.get(i, {}).items():
            if h in plug.index: plug[h] += max(0.0, x.get("change") or 0.0)
    devp = E[[k for k in DEV if DEV[k]["ph"] == p]].sum(axis=1)
    unt = (load - plug - devp).clip(lower=0)
    print(f"   phase {p}: load {load.sum():.2f} plugs {plug.sum():.2f} devices {devp.sum():.2f} untracked {unt.sum():.2f} kWh")
    write(f"sensor.phase_{p}_untracked_energy", unt, f"phase_{p}_untracked")
if not a.apply: print("\n(dry run) add --apply to write")
