"""Replay a period through the detector -> hourly kWh per device (data/replay.pkl).

    python tools/backfill/fetch_phases.py --start "2026-11-28 11:30"
    python tools/backfill/replay.py
    # optionally first replay an earlier stretch from the whole-house reading (before per-phase sensors existed),
    # voting each step's phase with meters.vote_phase_power:
    python tools/backfill/fetch_days.py 2026-11-27 2026-11-28
    python tools/backfill/replay.py --house-from "2026-11-27 00:00"

Per-phase part: every recorded reading goes through the fast pulse path, and 5 s ticks through the main
decoder, exactly like the live detector.
"""
import argparse, copy, os, pickle, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import config, engine, library, DATA  # noqa

ap = argparse.ArgumentParser(); ap.add_argument("--config"); ap.add_argument("--house-from")
a = ap.parse_args(); C = config(a.config); TZ = C["timezone"]; m = C["meters"]
ns = engine(); DEV, EX = library()
M, H_end, PHS = pickle.load(open(os.path.join(DATA, "phases.pkl"), "rb"))
A = pd.Timestamp(a.house_from, tz=TZ) if a.house_from else M
hours = pd.date_range(A.floor("h"), H_end, freq="h", inclusive="left")
acc = {}


def add(t, k, wh5):
    h = t.floor("h"); acc[(h, k)] = acc.get((h, k), 0) + wh5 * 5 / 3.6e6


# ---- optional: house-wide replay with phase votes
if a.house_from:
    plugs = C.get("plugs", []); vote = m.get("vote_phase_power") or {}; vs = m.get("vote_phase_sign", -1)
    parts = {}
    for d in pd.date_range(A.normalize(), M.normalize(), freq="D"):
        o = pickle.load(open(os.path.join(DATA, f"day_{d.date()}.pkl"), "rb"))
        for k, v in o.items(): parts.setdefault(k, []).append(v)
    O = {k: pd.concat(v).sort_index().dropna().tz_convert(TZ) for k, v in parts.items()}
    g = pd.date_range(A, M, freq="5s", inclusive="left")

    def ff(s):
        s = s[~s.index.duplicated(keep="last")]; return s.reindex(s.index.union(g)).ffill().reindex(g)
    unit = 1000 if O[m["house_power"]].abs().median() < 100 else 1      # kW or W
    tot = ff(O[m["house_power"]]) * unit
    for p in plugs:
        if p["entity"] in O and len(O[p["entity"]]):
            v = ff(O[p["entity"]]).fillna(0); tot = tot - (v.abs() if p.get("abs") else v)
    imp = {p: (vs * O[e])[~O[e].index.duplicated(keep="last")] for p, e in vote.items()}

    def phase_of(t, d):
        T = pd.Timestamp(t, unit="s", tz="UTC").tz_convert(TZ); r = {}
        for p, s in imp.items():
            pre = s[s.index <= T - pd.Timedelta(seconds=8)]
            post = s[(s.index > T + pd.Timedelta(seconds=3)) & (s.index < T + pd.Timedelta(seconds=60))]
            if not len(pre) or not len(post): return None
            r[p] = float(post.iloc[0] - pre.iloc[-1])
        sg = 1 if d > 0 else -1
        o = sorted(r.items(), key=lambda x: -sg * x[1])
        if len(o) > 1 and sg * o[0][1] >= 0.3 * abs(d) and sg * (o[0][1] - o[1][1]) >= 0.3 * abs(d): return o[0][0]
        return None
    HD = {k: dict(v, ph="h", orig=v["ph"]) for k, v in DEV.items()}
    lib = ns["Library"](copy.deepcopy(HD)); lib.examples = [dict(e, ph="h") for e in EX]

    class VP(ns["Phase"]):
        def _ups(self, h, t, d):
            v = phase_of(t, d); full = self.lib.devices
            self.lib.devices = {k: x for k, x in full.items() if x["orig"] == v or k in h.on}
            try: return super()._ups(h, t, d)
            finally: self.lib.devices = full
    P = VP("h", lib)
    for t, x in tot.items():
        if x != x: continue
        P.sample(t.timestamp(), float(x), t.hour)
        for k in P.on: add(t, k, P.on[k]["p"])
    print("house-wide part done")

# ---- per phase: every reading (short pulses, bursts) + 5 s ticks
lib2 = ns["Library"](copy.deepcopy(DEV)); lib2.examples = copy.deepcopy(EX)
for ph in C["phases"]:
    Q = ns["Phase"](ph, lib2)
    s = PHS[ph].tz_convert(TZ); s = s[~s.index.duplicated(keep="last")].dropna(); s = s[s.index >= M]
    if not len(s): continue
    ts = [x.timestamp() for x in s.index]; vs_ = [float(v) for v in s.values]
    nt = ts[0] - (ts[0] % 5) + 5; cur = vs_[0]; pu = None
    for t, x in zip(ts, vs_):
        while nt <= t:
            T = pd.Timestamp(nt, unit="s", tz="UTC").tz_convert(TZ)
            if pu is not None and nt - pu["last"] > 12:
                pu, e = Q.pulse(pu, nt, cur); Q.hold = False
                if e and e[0] == "end": add(T, e[1], e[2] * e[3] / 5.0)
            Q.sample(nt, cur, T.hour)
            for k in Q.on: add(T, k, Q.on[k]["p"])
            nt += 5
        cur = x
        pu, e = Q.pulse(pu, t, x)
        if e and e[0] == "end":
            add(pd.Timestamp(t, unit="s", tz="UTC").tz_convert(TZ), e[1], e[2] * e[3] / 5.0)
            Q.buf = [x] * 3; Q.level = x; Q.pend = None
    print("phase", ph, "done")
devE = pd.DataFrame(0.0, index=hours, columns=list(DEV))
for (h, k), v in acc.items():
    if h in devE.index: devE.loc[h, k] += v
pickle.dump((A, H_end, devE), open(os.path.join(DATA, "replay.pkl"), "wb"))
print(devE.groupby(devE.index.date).sum().round(3).T)
