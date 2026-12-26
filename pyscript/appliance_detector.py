"""Appliance detector and discovery.
Finds known appliances in each phase's unmetered load from their on/off steps, groups the unexplained ones
into candidate devices, and lets you name them on the Devices page (phone dashboard). The page can also scan
back through the recorder history for a chosen number of days and phase.
Library (named devices + candidates) is kept in /config/appliance_library.json."""

# ==== ENGINE START ====
import math
try:
    import time
    HAVE_TIME = True
except Exception:
    HAVE_TIME = False
# ---------------- appliance discovery engine (shared by offline tests and pyscript) ----------------
# A device: {"name", "ph", "levels": [W...], "dmin", "dmed", "dmax" (s), "hidden": bool, "leadin": bool}
# A candidate (unnamed group of similar unexplained on/off events):
#   {"id", "ph", "ps": [W], "ds": [s], "hours": [24 ints], "n", "first", "last", "kwh"}

SEED_DEVICES = {
    "hot_water_dispenser": {"name": "Hot water dispenser", "ph": "b", "levels": [2280], "dmin": 20, "dmed": 50, "dmax": 120},
    "microwave":           {"name": "Microwave",           "ph": "b", "levels": [1530], "dmin": 10, "dmed": 50, "dmax": 1800, "leadin": True},
    "toaster":             {"name": "Toaster",             "ph": "b", "levels": [920, 1780], "dmin": 40, "dmed": 240, "dmax": 600},
    "coffee_machine":      {"name": "Coffee machine",      "ph": "b", "levels": [1050], "dmin": 5, "dmed": 12, "dmax": 30},
    "toilet_pump":         {"name": "Laundry pump",         "ph": "b", "levels": [640], "dmin": 10, "dmed": 45, "dmax": 120},
    "oven":                {"name": "Oven",                "ph": "c", "levels": [1600, 2400], "dmin": 20, "dmed": 600, "dmax": 14400},
}

NOISE = 60          # W: smaller differences are just the phase wobbling
MIN_EVENT = 150     # W: smallest step that can become a device
BASE_FLOOR = 30     # W: background never drops below this in one step
SMALL_UNKNOWN = 70  # W: unknown loads smaller than this fold into the background after a minute
MIN_RUNS = 3        # runs before a candidate is shown


def kind(p, q):
    """Heater-type / motor-type / electronic from the reactive power that came with a step."""
    if q is None or p <= 0:
        return ""
    r = q / p
    if r <= -0.15:
        return "electronic"
    if abs(r) < 0.15:
        return "heater-type"
    if r >= 0.3:
        return "motor-type"
    return "mixed"


def tol(p):
    if p < 400:
        return max(30, 0.3 * p)   # small loads (fridges, lamps): tighter so phase wobble doesn't match them
    return max(120, 0.15 * p)


SRC_W = {"user": 3.0, "profile": 2.0, "auto": 1.0}


def fp_dist(a, b, use_dur):
    """How different two runs look: power step (relative to its tolerance), reactive power, time of day, run length."""
    big = max(a["dp"], b["dp"])
    s = ((a["dp"] - b["dp"]) / tol(big)) ** 2
    if a.get("dq") is not None and b.get("dq") is not None:
        s += ((a["dq"] - b["dq"]) / 200.0) ** 2
    if a.get("hour") is not None and b.get("hour") is not None:
        hd = abs(a["hour"] - b["hour"]) % 24
        hd = min(hd, 24 - hd)
        s += 0.3 * (hd / 6.0) ** 2
    if use_dur and a.get("dur") and b.get("dur"):
        s += 0.5 * (math.log(max(1.0, a["dur"]) / max(1.0, b["dur"]))) ** 2
    return math.sqrt(s)


def pulse_veto(Z, C, ph, t0, t1, w):
    """A short pulse that isn't a real appliance: a smart plug on this phase changed by about the pulse's size
    around then - the plug's reading lagged or dropped to 0 for one update, so the unmetered reading jumped for a
    few seconds (a dryer cycling 90 <-> 480 W read as microwave pulses).
    C: {phase: [(time, change W)] for plugs on that phase}. Z is unused (kept for the call signature)."""
    for tc, d in C.get(ph, []):
        if t0 - 12 <= tc <= t1 + 12 and 0.5 * w <= abs(d) <= 2.0 * w:
            return True
    return False


class Library:
    def __init__(self, devices=None, cands=None, nextid=1):
        self.devices = devices if devices is not None else {}
        self.cands = cands if cands is not None else {}
        self.nextid = nextid
        self.ons = []   # [phase, time] of recent unexplained switch-ons, to spot glitches seen on every phase at once
        self.context = None     # optional fn(ph, t0, t1) -> names of metered devices running at the time
        self.on_unknown = None  # optional fn(ph, watts, t) called when an unexplained load switches on
        self.on_known = None    # optional fn(ph, slug, watts, t) when a known device switches on
        self.on_off = None      # optional fn(ph, label, watts, t, seconds) when anything switches off
        self.on_event = None    # optional fn(event) when a run has finished (fingerprint + who it was put down to)
        self.claimed = None     # optional fn(ph, t0, watts) -> True if an unexplained load was really a metered
                                # device whose plug was offline (plug fallback): don't learn it as a new device
        self.examples = []      # fingerprints of runs whose device is known: {dev, ph, dp, dq, hour, dur, src, t}
        self.vote_fn = None     # fast (compiled) copy of fingerprint_vote, when running inside Home Assistant

    # ---- fingerprints: what a run looked like, compared with runs we know ----
    def profile_examples(self, ph):
        """Every device's own profile counts as a couple of examples, so it works before anything is learned."""
        out = []
        for k in self.devices:
            dv = self.devices[k]
            if dv["ph"] != ph or dv.get("hidden"):
                continue
            qs = dv.get("qs") or []
            dq = med(qs) if len(qs) >= 3 else None
            for lv in dv["levels"]:
                out.append({"dev": k, "ph": ph, "dp": lv, "dq": dq, "hour": None, "dur": dv.get("dmed"), "src": "profile"})
        return out

    def fingerprint_vote(self, ph, fp, use_dur):
        """-> (probabilities {device: p}, p_unknown). k nearest fingerprints vote, closer ones count more."""
        if self.vote_fn is not None:
            return self.vote_fn(self.examples, self.devices, ph, fp, use_dur)
        ds = []
        exs = self.profile_examples(ph)
        for e in self.examples:
            if e["ph"] == ph and e["dev"] in self.devices and not self.devices[e["dev"]].get("hidden"):
                exs.append(e)
        for e in exs:
            ds.append([fp_dist(fp, e, use_dur), e["dev"], SRC_W.get(e.get("src"), 1.0)])
        if not ds:
            return {}, 1.0
        ds.sort()
        near = ds[:5]
        pr = {}
        tot = 0.0
        for x in near:
            if x[0] > 3.0:
                continue
            w = x[2] / ((x[0] + 0.25) ** 2)
            pr[x[1]] = pr.get(x[1], 0.0) + w
            tot += w
        pu = min(0.9, max(0.0, (ds[0][0] - 1.0) / 2.0))
        if tot <= 0:
            return {}, 1.0
        for k in pr:
            pr[k] = (1.0 - pu) * pr[k] / tot
        return pr, pu

    def learn(self, ev, dev, src):
        if dev is None or dev not in self.devices:
            return
        e = {"dev": dev, "ph": ev["ph"], "dp": ev["dp"], "dq": ev.get("dq"), "hour": ev.get("hour"),
             "dur": ev.get("dur"), "src": src, "t": ev.get("t0")}
        mine = []
        others = []
        for x in self.examples:
            if x["dev"] == dev and x.get("src") == src:
                mine.append(x)
            else:
                others.append(x)
        self.examples = others + (mine + [e])[-40:]

    def matching(self, ph, d, exclude):
        """Devices on phase ph that could have produced a d W step, best first."""
        out = []
        for k in self.devices:
            dv = self.devices[k]
            if dv["ph"] != ph or k in exclude:
                continue
            be = None
            for lv in dv["levels"]:
                err = abs(d - lv)
                if err <= tol(lv) and (be is None or err / lv < be):
                    be = err / lv
            if be is not None:
                out.append([be, dv["dmed"], k])
        return out

    def add_event(self, ph, p, dur, t0, hour, extra=None, q=None):
        if p < MIN_EVENT:
            return None
        best = None
        for cid in self.cands:
            c = self.cands[cid]
            if c["ph"] != ph:
                continue
            pm = med(c["ps"])
            dm = max(10, med(c["ds"]))
            dok = dm / 3 <= max(10, dur) <= dm * 3 or (dm >= 600 and dur >= 600)
            if abs(p - pm) <= max(60, 0.12 * pm) and dok:
                score = abs(p - pm) / pm
                if best is None or score < best[0]:
                    best = (score, cid)
        if best is None:
            cid = ph.upper() + str(self.nextid)
            self.nextid += 1
            self.cands[cid] = {"id": cid, "ph": ph, "ps": [], "ds": [], "hours": [0] * 24, "n": 0, "first": t0, "last": t0, "kwh": 0.0}
        else:
            cid = best[1]
        c = self.cands[cid]
        c["ps"] = (c["ps"] + [round(p)])[-60:]
        c["ds"] = (c["ds"] + [round(dur)])[-60:]
        c["hours"][hour] += 1
        c["n"] += 1
        c["last"] = t0
        c["kwh"] = c["kwh"] + p * dur / 3.6e6
        c["runs"] = (c.get("runs", []) + [[round(t0), round(p), round(dur), extra or [], None if q is None else round(q)]])[-40:]
        if q is not None:
            c["qs"] = (c.get("qs", []) + [round(q)])[-60:]
        return cid

    def classify(self, cid, name, hidden=False):
        """Turn a candidate into a tracked device (or add it to an existing one with the same name)."""
        c = self.cands.pop(cid)
        pm = med(c["ps"])
        ds = sorted(c["ds"])
        slug = slugify(name)
        # same name as an existing device (any spelling/case) on the same phase = add to it
        for k in self.devices:
            if self.devices[k]["name"].strip().lower() == name.strip().lower() and self.devices[k]["ph"] == c["ph"]:
                slug = k
        if slug in self.devices:
            dv = self.devices[slug]
            if dv["ph"] == c["ph"]:
                # same device, another power level (eg a second element)
                lv = dv["levels"]
                ok = True
                for x in lv:
                    if abs(x - pm) <= tol(x):
                        ok = False
                if ok:
                    dv["levels"] = sorted(lv + [round(pm)])
                dv["dmax"] = max(dv["dmax"], ds[-1] * 1.5)
                dv["dmin"] = min(dv["dmin"], ds[0])
                return slug
            slug = slug + "_" + c["ph"]
        self.devices[slug] = {"name": name, "ph": c["ph"], "levels": [round(pm)], "dmin": ds[0],
                              "dmed": med(ds), "dmax": max(60, ds[-1] * 1.5), "hidden": hidden,
                              "qs": c.get("qs", [])[-30:]}
        return slug


def med(xs):
    if not xs:
        return 0
    s = sorted(xs)
    return s[len(s) // 2]


def slugify(name):
    out = ""
    for ch in name.lower():
        if ch.isalnum():
            out += ch
        elif out and out[-1] != "_":
            out += "_"
    return out.strip("_") or "device"


class Hyp:
    """One possible explanation of what is running on a phase."""

    def __init__(self, base):
        self.base = base
        self.on = {}          # device -> {"p", "t0", "q"}
        self.unknown = []     # {"p", "t0", "q"}
        self.cost = 0.0
        self.last_off = {}
        self.note = ""        # what this branch decided at the last step
        self.act = None       # (kind, device, watts, seconds) of the last step, for learning/hooks
        self.over = 0         # ticks the reading has been away from this explanation
        self.notes = []       # this explanation's own story, shown as "recent on/off"
        self.gaps = {}        # device -> recent off-to-on gaps (seconds): thermostat rhythm
        self.runs = {}        # device -> recent on-durations (seconds)
        self.lastp = {}       # device -> watts of its last run

    def copy(self):
        h = Hyp(self.base)
        on = {}
        for k in self.on:
            on[k] = dict(self.on[k])
        h.on = on
        un = []
        for u in self.unknown:
            un.append(dict(u))
        h.unknown = un
        h.cost = self.cost
        h.last_off = dict(self.last_off)
        h.over = self.over
        h.notes = self.notes
        g = {}
        for k in self.gaps:
            g[k] = list(self.gaps[k])
        h.gaps = g
        rr = {}
        for k in self.runs:
            rr[k] = list(self.runs[k])
        h.runs = rr
        h.lastp = dict(self.lastp)
        return h

    def total(self):
        s = self.base
        for k in self.on:
            s += self.on[k]["p"]
        for u in self.unknown:
            s += u["p"]
        return s

    def key(self):
        ks = []
        for k in self.on:
            ks.append(k + ":" + str(int(self.on[k]["p"] / 50)))
        for u in self.unknown:
            ks.append("?" + str(int(u["p"] / 50)))
        ks.sort()
        return "|".join(ks)


BEAM = 10
CLS_W = 0.35        # how much the fingerprint vote counts against the profile/timing logic
SWITCH = 0.5        # cost of saying something switched on/off
UNKNOWN_ON = 2.0    # cost of saying "something we don't know"


class Phase:
    """Tracks what's running on one phase. Several explanations are kept side by side and scored as time goes on
    (does the power match? are devices running for a plausible time? did something just cycle off?) - the best
    one is shown. Background only drifts slowly; a step is always explained by a device or an unknown load."""

    def __init__(self, ph, lib):
        self.ph = ph
        self.lib = lib
        self.hyps = []
        self.buf = []
        self.level = None      # settled reading
        self.pend = None
        self.qbuf = []
        self.dq = None
        self.v = 0
        self.log = []
        self.events = []
        self.base = None
        self.quiet = None
        self.on = {}
        self.unknown = []
        self.last_off = {}
        self.hold = False      # a short pulse is being tracked from the fast readings: don't step on it

    # ---- short pulses (microwave defrost, coffee machine) seen in the fast readings between ticks ----
    def pulse_match(self, w, t=0):
        devs = self.lib.devices
        # a device that has just been pulsing (defrost) most likely carries on
        rp = getattr(self, "rpulse", {})
        # whichever device pulsed in the last 90 s carries on (a coffee machine's heater pulsing while it brews,
        # its readings often caught part-way so they look smaller): most recent first
        last = None
        for k in rp:
            if k in devs and not devs[k].get("burst") and t - rp[k] < 90 and (last is None or rp[k] > rp[last]):
                last = k
        if last is not None:
            lv = devs[last]["levels"][0]
            vr = devs[last].get("var")
            if (vr and vr[0] <= w <= vr[1] * 1.05) or (not vr and 0.25 * lv <= w <= 1.3 * lv):
                return last
        for k in rp:
            vr = devs[k].get("var") if k in devs else None
            if vr and t - rp[k] < 600 and vr[0] <= w <= vr[1] * 1.05:
                return k
        # the start of a normal run (toilet pump 640 W, air fryer 1.8 kW) isn't a pulse: if a device that runs for
        # longer matches, leave it to the main detector instead of showing "microwave" for its first 12 seconds
        pulser = False
        runner = False
        for k in devs:
            dv = devs[k]
            if dv["ph"] != self.ph or dv.get("hidden") or dv.get("burst") or dv.get("var"):
                continue
            for lv in dv["levels"]:
                if abs(w - lv) <= tol(lv):
                    if dv.get("dmed", 999) <= 30:
                        pulser = True
                    elif dv.get("dmin", 0) >= 10:
                        runner = True
        if runner and not pulser:
            return None
        best = None
        bc = 9.0
        for k in devs:
            dv = devs[k]
            if dv["ph"] != self.ph or dv.get("hidden"):
                continue
            if dv.get("burst"):
                continue
            for lv in dv["levels"]:
                if abs(w - lv) <= tol(lv) and (dv.get("dmed", 999) <= 30 or dv.get("var")):
                    c = abs(w - lv) / tol(lv)
                    if c < bc:
                        bc = c
                        best = k
        if best is None:
            for k in devs:
                vr = devs[k].get("var")
                if vr and devs[k]["ph"] == self.ph and max(vr[0], 450) <= w <= vr[1] * 1.05:
                    best = k
        return best

    def burst_match(self, w):
        """Devices that only show as a burst of a few seconds (a garage door motor)."""
        devs = self.lib.devices
        for k in devs:
            b = devs[k].get("burst")
            if b and devs[k]["ph"] == self.ph and not devs[k].get("hidden") and b[0] <= w <= b[1]:
                return k
        return None

    def _vetoed(self, t0, t1, w):
        vd = getattr(self, "veto_data", None)
        return vd is not None and pulse_veto(vd[0], vd[1], self.ph, t0, t1, w)

    def pulse(self, pu, t, x):
        """Feed every reading as it arrives. Returns (pu, event): ("show", dev, w), ("end", dev, w, secs),
        ("long", dev, w) when it turns out to be a normal run, or None."""
        pu, e = self._pulse(pu, t, x)
        if e is not None and e[0] == "end" and self._vetoed(t - e[3], t, e[2]):
            self.vetoed = getattr(self, "vetoed", 0) + 1
            return pu, ("veto", e[1], e[2], e[3])
        return pu, e

    def _pulse(self, pu, t, x):
        if not self.hyps:
            return pu, None
        if pu is not None and t - pu["last"] > 12:
            # readings stopped: close it
            self.hold = False
            if pu.get("dev") and pu["dev"] != "-":
                return None, ("end", pu["dev"], pu["w"], pu["last"] - pu["t0"])
            pu = None
        ref = self.hyps[0].total()
        if x < 20 or x < 0.3 * ref:
            # a half-updated reading (the parts of the phase sum arrive at slightly different moments)
            if pu is not None and not pu.get("dev"):
                return None, None
            return pu, None
        ex = x - ref
        if pu is None:
            if ex >= 250:
                return {"t0": t, "last": t, "ps": [ex], "dev": None, "w": ex}, None
            return None, None
        if ex >= 150:
            if pu["dev"] == "-":
                pu["last"] = t
                return pu, None
            pu["ps"] = (pu["ps"] + [ex])[-20:]
            pu["last"] = t
            if pu["dev"] is None and len(pu["ps"]) >= 3 and t - pu["t0"] >= 1.5:
                ps = sorted(pu["ps"])
                k = self.pulse_match(ps[len(ps) // 2], t)
                pu["dev"] = k if k else "-"
            if pu["dev"] and pu["dev"] != "-":
                ps = sorted(pu["ps"])
                pu["w"] = ps[len(ps) // 2]
                self.hold = True
                if t - pu["t0"] > 12:
                    # not a pulse: a normal run, which the main detector judges with everything else
                    self.hold = False
                    return {"t0": pu["t0"], "last": t, "ps": [], "dev": "-", "w": 0}, ("long", pu["dev"], ex, pu["t0"])
                return pu, ("show", pu["dev"], ex)
            return pu, None
        # back down
        self.hold = False
        if pu["dev"] is None and len(pu["ps"]) >= 2 and t - pu["t0"] <= 8 and min(pu["ps"]) >= 0.7 * max(pu["ps"]):
            # a real burst holds steady for its few readings; a half-updated reading decays away (1969, 1064, 196)
            ps = sorted(pu["ps"])
            w = ps[len(ps) // 2]
            k = self.burst_match(w)
            if k and self._vetoed(pu["t0"], t, w):
                return None, None
            if k:
                if not hasattr(self, "rpulse"):
                    self.rpulse = {}
                self.rpulse[k] = t
                # a burst alone could be a sensor blip: it only counts once the opener's light confirms it,
                # or while the light is already on (the door closing)
                if k in self.on and len(pu["ps"]) >= 2:
                    return None, ("end", k, w, max(3.0, t - pu["t0"]))
                return None, None
        if pu["dev"] and pu["dev"] != "-":
            if not hasattr(self, "rpulse"):
                self.rpulse = {}
            self.rpulse[pu["dev"]] = t
            return None, ("end", pu["dev"], pu["w"], t - pu["t0"])
        return None, None

    # ---- public view = best explanation ----
    def _sync(self):
        if not self.hyps:
            return
        b = self.hyps[0]
        self.on = b.on
        self.unknown = b.unknown
        self.base = b.base
        self.quiet = b.base
        self.last_off = b.last_off
        self.log = b.notes

    def collapse(self):
        """Something outside (you, via the page) changed the state: keep only the shown explanation."""
        if not self.hyps:
            return
        b = self.hyps[0]
        b.on = self.on
        b.unknown = self.unknown
        if self.base is not None:
            b.base = self.base
        b.cost = 0.0
        self.hyps = [b]

    def explained(self):
        return self.hyps[0].total() if self.hyps else (self.base or 0)

    def power(self, k):
        return self.on[k]["p"] if k in self.on else 0

    def ev(self, t, msg):
        if self.hyps:
            self.hyps[0].notes = (self.hyps[0].notes + [[t, msg]])[-30:]
            self.log = self.hyps[0].notes

    def _qmed(self, a, b):
        xs = []
        for x in self.qbuf:
            if a <= x[0] <= b:
                xs.append(x[1])
        return med(xs) if xs else None

    # ---- scoring helpers ----
    def _recency(self, h, k, t, lv=None):
        b = self._recency0(h, k, t)
        lp = h.lastp.get(k)
        if lv is not None and lp is not None and abs(lv - lp) > tol(lp):
            b *= 0.3      # coming back, but not at the power it has been cycling at
        return b

    def _recency0(self, h, k, t):
        lo = h.last_off.get(k)
        if lo is None:
            return 0.0
        gs = h.gaps.get(k) or []
        if len(gs) >= 2:
            # a cycling device (air fryer, oven thermostat) comes back on in its own rhythm
            m = sorted(gs)[len(gs) // 2]
            g = t - lo
            if abs(g - m) <= max(10, 0.35 * m):
                return 1.5
            if g < 0.6 * m:
                return 0.1
            return 0.6 if g < 900 else 0.0
        if t - lo < 180:
            return 1.5
        if t - lo < 900:
            return 0.8
        return 0.0

    def _dur_cost(self, k, dur, h=None):
        """How unlikely is it that device k ran for dur seconds? Uses its usual run time and,
        for a device cycling right now, the length of its last few runs."""
        dv = self.lib.devices[k]
        c = 0.0
        if dur < dv.get("dmin", 0) * 0.5:
            c += 0.8
        if dv.get("dmed", 0) >= 300 and dur < 0.05 * dv["dmed"]:
            c += 1.0          # a towel heater that usually runs an hour doesn't run 10 s
        if dv.get("long") and dv.get("dmed", 0) > 0:
            # a pump that runs for hours doesn't stop after one: when something of a similar size goes off
            # early in its run, it is much more likely to be that other thing (replay 19 Dec: 185 -> 342 of 360 min)
            if dur < 0.25 * dv["dmed"]:
                c += 2.5
            elif dur < 0.5 * dv["dmed"]:
                c += 1.2
        rs = (h.runs.get(k) or []) if h is not None else []
        if len(rs) >= 2 and not dv.get("var"):
            m = sorted(rs)[len(rs) // 2]
            if dur < 0.5 * m:
                c += 1.5          # it has been running ~40 s each time: off after 10 s is unlikely
            elif dur < 0.75 * m:
                c += 0.6
        return c

    def _dgated(self, k):
        """Short, regular appliances (hot water dispenser, coffee machine, pump...) have a run length that is part
        of what they are. A 2,164 W load that has been on for several minutes is not the dispenser even though
        the watts match: past dgate_limit it is handed to another device on this phase that fits the watts
        and the run time (a sandwich maker), or becomes an unknown to be learned as a new device."""
        dv = self.lib.devices[k]
        if dv.get("dgate") is not None:
            return bool(dv["dgate"])
        if dv.get("var") or dv.get("burst") or dv.get("hidden") or self._surge(k):
            return False
        if any([w in dv["name"].lower() for w in ("lamp", "light", "heater", "warmer", "iron", "oven")]):
            return False      # these run as long as the person leaves them on (a heat lamp for the whole shower)
        return dv.get("runs", 0) >= 5 and dv.get("dmed", 600) <= 300 and dv.get("dmax", 3600) <= 1200

    def _dgate_limit(self, k):
        dv = self.lib.devices[k]
        return max(1.5 * dv["dmax"], dv["dmax"] + 60)

    def _surge(self, k):
        dv = self.lib.devices[k]
        if dv.get("surge") is not None:
            return dv["surge"]
        if dv.get("burst"):
            return True       # the opener's light settles after the motor stops
        n = dv["name"].lower()
        return "fridge" in n or "freezer" in n

    def _var_late(self, h, k, t):
        dv = self.lib.devices[k]
        return 0.8 if t - h.on[k]["t0"] > dv["dmax"] else 0.0

    def _combos(self, h, t, sd):
        """A variable-power device (microwave on defrost) changing level in the same moment
        another device switches on or off. sd is the signed step."""
        devs = self.lib.devices
        out = []
        for v in h.on:
            vr = devs[v].get("var")
            if not vr:
                continue
            pv = h.on[v]["p"]
            late = self._var_late(h, v, t)
            for k in devs:
                dk = devs[k]
                if k == v or dk["ph"] != self.ph or dk.get("hidden") or dk.get("var") or dk.get("burst"):
                    continue
                if k in h.on:
                    nv = pv + sd + h.on[k]["p"]
                    if abs(nv) <= tol(pv) * 0.5 and nv < vr[0]:
                        nv = 0
                    if (nv == 0 or vr[0] <= nv <= vr[1] * 1.05) and abs(nv - pv) >= NOISE:
                        c = SWITCH * 0.5 + 0.9 + late + abs(nv - pv) / 600.0 + self._dur_cost(k, t - h.on[k]["t0"], h)
                        out.append([c, "combo", k, v, nv, 0, h.on[k]["p"]])
                else:
                    for lv in dk["levels"]:
                        nv = pv + sd - lv
                        if abs(nv) <= tol(pv) * 0.5 and nv < vr[0]:
                            nv = 0
                        if (nv == 0 or vr[0] <= nv <= vr[1] * 1.05) and abs(nv - pv) >= NOISE:
                            c = SWITCH + 0.9 + late + abs(nv - pv) / 600.0 - self._recency(h, k, t, lv)
                            out.append([c, "combo", k, v, nv, 1, lv])
        return out

    # ---- branching on a step ----
    def _ups(self, h, t, d):
        devs = self.lib.devices
        out = []
        for k in devs:
            dv = devs[k]
            if dv["ph"] != self.ph or dv.get("hidden"):
                continue
            if dv.get("burst"):
                lt = getattr(self, "rpulse", {}).get(k)
                li = dv.get("light")
                st0 = getattr(self, "step_t0", t)
                if li and k not in h.on and lt is not None and -6 <= st0 - lt <= 12 and li[0] <= d <= li[1]:
                    # the opener's light comes on with the motor
                    out.append([SWITCH - 1.0, "on", k, d])
                continue
            for lv in dv["levels"]:
                if k in h.on:
                    p = h.on[k]["p"]
                    # moving up to a higher level, or (groups) another one switching on
                    if lv > p + NOISE and abs(p + d - lv) <= tol(lv):
                        out.append([2 * abs(p + d - lv) / tol(lv) + 0.3, "lvl+", k, d])
                    if dv.get("group") and abs(d - lv) <= tol(lv):
                        out.append([2 * abs(d - lv) / tol(lv) + 0.2, "add", k, d])
                else:
                    if abs(d - lv) <= tol(lv):
                        out.append([2 * abs(d - lv) / tol(lv) + SWITCH - self._recency(h, k, t, lv) + self._ccost(k), "on", k, d])
                    elif self._surge(k) and lv < d <= lv * 1.7:
                        # compressors (fridges, freezers) start with a surge and settle back over a minute
                        out.append([0.4 + SWITCH - self._recency(h, k, t, lv), "on", k, d])
            vr = dv.get("var")
            lo = h.last_off.get(k)
            if vr and k not in h.on and lo is not None and t - lo < 90 and max(vr[0], MIN_EVENT) <= d <= vr[1] * 0.6 \
                    and h.runs.get(k) and h.runs[k][-1] < 120:
                # a variable device pulsing (defrost): back on at whatever level, soon after it paused.
                # Never cheaper than a device whose own profile fits the step.
                out.append([SWITCH + 0.6 + d / 2000.0, "on", k, d])
            if dv.get("var") and k in h.on:
                p = h.on[k]["p"]
                if p + d <= dv["var"][1] * 1.05:
                    out.append([0.6 + d / 600.0 + self._var_late(h, k, t), "lvl+", k, d])
            if dv.get("group") and k not in h.on:
                for l1 in dv["levels"]:
                    for l2 in dv["levels"]:
                        if abs(d - l1 - l2) <= tol(l1 + l2):
                            out.append([2 * abs(d - l1 - l2) / tol(l1 + l2) + SWITCH + 0.6 - self._recency(h, k, t),
                                        "on", k, d])
        # two different devices together
        if d >= 600:
            ks = []
            for k in devs:
                if devs[k]["ph"] == self.ph and k not in h.on and not devs[k].get("hidden") and not devs[k].get("burst"):
                    ks.append(k)
            for i in range(len(ks)):
                for j in range(i + 1, len(ks)):
                    for l1 in devs[ks[i]]["levels"]:
                        for l2 in devs[ks[j]]["levels"]:
                            if abs(d - l1 - l2) <= tol(l1 + l2):
                                c = 2 * abs(d - l1 - l2) / tol(l1 + l2) + 2 * SWITCH + 1.5
                                c -= 0.5 * (self._recency(h, ks[i], t, l1) + self._recency(h, ks[j], t, l2))
                                out.append([c, "pair", ks[i], l1, ks[j], l2])
        out = out + self._combos(h, t, d)
        if d < MIN_EVENT:
            # a clean step of 80 W or more is a load switching on (lights, TV, a fridge), not background creep
            out.append([0.3 + d / 40.0, "base", None, d])
        # a step that looks like a device we know (on this phase) should be that device, not a new unknown
        known = False
        for k in devs:
            if devs[k]["ph"] != self.ph or devs[k].get("hidden"):
                continue
            for lv in devs[k]["levels"]:
                if abs(d - lv) <= tol(lv):
                    known = True
        out.append([UNKNOWN_ON + (1.0 if known else (0.0 if d >= MIN_EVENT else 0.4)), "unk+", None, d])
        return out

    def _downs(self, h, t, d):
        devs = self.lib.devices
        out = []
        for k in h.on:
            p = h.on[k]["p"]
            dur = t - h.on[k]["t0"]
            if abs(p - d) <= tol(p):
                out.append([2 * abs(p - d) / tol(p) + SWITCH * 0.5 + self._dur_cost(k, dur, h), "off", k, d])
            for lv in devs[k]["levels"]:
                if lv < p - NOISE and abs(p - d - lv) <= tol(lv):
                    out.append([2 * abs(p - d - lv) / tol(lv) + 0.3, "lvl-", k, d])
                if devs[k].get("group") and d < p - NOISE and abs(d - lv) <= tol(lv):
                    out.append([2 * abs(d - lv) / tol(lv) + 0.4, "lvl-", k, d])
            vr = devs[k].get("var")
            if vr and p - d >= vr[0]:
                out.append([0.6 + d / 600.0 + self._var_late(h, k, t), "lvl-", k, d])
        for i in range(len(h.unknown)):
            p = h.unknown[i]["p"]
            if abs(p - d) <= tol(p):
                out.append([2 * abs(p - d) / tol(p) + 0.3, "unk-", i, d])
        # several things off together
        items = []
        for k in h.on:
            items.append(["dev", k, h.on[k]["p"]])
        for i in range(len(h.unknown)):
            items.append(["unk", i, h.unknown[i]["p"]])
        n = len(items)
        if 1 < n <= 6:
            for m in range(1, 2 ** n):
                tot = 0
                cnt = 0
                for i in range(n):
                    if m & (1 << i):
                        tot += items[i][2]
                        cnt += 1
                if cnt > 1 and abs(tot - d) <= tol(tot):
                    dc = 0.0
                    for i in range(n):
                        if m & (1 << i) and items[i][0] == "dev":
                            dc += self._dur_cost(items[i][1], t - h.on[items[i][1]]["t0"], h)
                    out.append([2 * abs(tot - d) / tol(tot) + SWITCH * cnt + dc, "multi", m, d])
        out = out + self._combos(h, t, -d)
        if d < 250:
            out.append([0.3 + d / 60.0, "base", None, -d])
        else:
            # a big drop nothing explains: something we didn't see switch on has gone off (keep it honest: costly)
            out.append([4.0, "drift", None, -d])
        return out

    def _apply(self, h, t, opt, hour):
        devs = self.lib.devices
        kind = opt[1]
        n = h.copy()
        n.cost += opt[0]
        n.act = None
        if kind == "on":
            n.on[opt[2]] = {"p": opt[3], "t0": t, "q": self.dq}
            n.note = "%s on (%d W)" % (devs[opt[2]]["name"], opt[3])
            n.act = ("on", opt[2], opt[3], 0)
        elif kind == "lvl+":
            n.on[opt[2]]["p"] += opt[3]
            n.on[opt[2]]["tc"] = t
            n.note = "%s up to %d W" % (devs[opt[2]]["name"], n.on[opt[2]]["p"])
        elif kind == "add":
            n.on[opt[2]]["p"] += opt[3]
            n.note = "%s: another one on, now %d W" % (devs[opt[2]]["name"], n.on[opt[2]]["p"])
        elif kind == "pair":
            sc = opt[3] if False else 1.0
            n.on[opt[2]] = {"p": opt[3], "t0": t, "q": None}
            n.on[opt[4]] = {"p": opt[5], "t0": t, "q": None}
            n.note = "%s and %s on together" % (devs[opt[2]]["name"], devs[opt[4]]["name"])
            n.act = ("on", opt[2], opt[3], 0)
        elif kind == "unk+":
            n.unknown.append({"p": opt[3], "t0": t, "q": self.dq})
            n.note = "unknown on (%d W)" % opt[3]
            n.act = ("unk+", None, opt[3], 0)
        elif kind == "base":
            # a house always has some background: a drop never takes it below BASE_FLOOR
            # (a reading that low means something we thought was background just switched off)
            n.base = max(min(n.base, BASE_FLOOR), n.base + opt[3])
            n.note = ""
        elif kind == "off":
            r = n.on.pop(opt[2])
            n.last_off[opt[2]] = t
            n.note = "%s off (%d W, %d s)" % (devs[opt[2]]["name"], r["p"], t - r["t0"])
            n.act = ("off", opt[2], r["p"], t - r["t0"], r.get("q"), r.get("pm"))
        elif kind == "lvl-":
            n.on[opt[2]]["p"] -= opt[3]
            n.on[opt[2]]["tc"] = t
            n.note = "%s down to %d W" % (devs[opt[2]]["name"], n.on[opt[2]]["p"])
        elif kind == "unk-":
            u = n.unknown.pop(opt[2])
            n.note = "unknown %d W off after %d s" % (u["p"], t - u["t0"])
            n.act = ("unk-", None, u["p"], t - u["t0"], u.get("q"), u["t0"])
        elif kind == "multi":
            items = []
            for k in h.on:
                items.append(["dev", k])
            for i in range(len(h.unknown)):
                items.append(["unk", i])
            drop = []
            names = []
            for i in range(len(items)):
                if opt[2] & (1 << i):
                    if items[i][0] == "dev":
                        r = n.on.pop(items[i][1])
                        n.last_off[items[i][1]] = t
                        names.append(devs[items[i][1]]["name"])
                    else:
                        drop.append(items[i][1])
            drop.sort()
            for j in range(len(drop) - 1, -1, -1):
                n.unknown.pop(drop[j])
                names.append("unknown")
            n.note = "%s off together" % ", ".join(names)
        elif kind == "combo":
            k = opt[2]
            v = opt[3]
            if opt[5]:
                n.on[k] = {"p": opt[6], "t0": t, "q": None}
                n.act = ("on", k, opt[6], 0)
                w = "on"
            else:
                r = n.on.pop(k)
                n.last_off[k] = t
                n.act = ("off", k, r["p"], t - r["t0"], r.get("q"))
                w = "off"
            if opt[4] == 0:
                n.on.pop(v)
                n.last_off[v] = t
                n.note = "%s %s (%d W) as %s paused" % (devs[k]["name"], w, opt[6], devs[v]["name"])
            else:
                n.on[v]["p"] = opt[4]
                n.on[v]["tc"] = t
                n.note = "%s %s (%d W), %s now %d W" % (devs[k]["name"], w, opt[6], devs[v]["name"], opt[4])
        elif kind == "drift":
            # take the drop off the unknowns first, then the background - never silently off a running device
            left = -opt[3]
            keep = []
            for u in n.unknown:
                if left > 0:
                    take = min(u["p"], left)
                    u["p"] -= take
                    left -= take
                if u["p"] >= MIN_EVENT:
                    keep.append(u)
            n.unknown = keep
            if left > 0:
                n.base = max(min(n.base, BASE_FLOOR), n.base - left)
            n.note = "unexplained drop %d W" % (-opt[3])
        for k in n.on:
            if n.on[k]["p"] > n.on[k].get("pm", 0):
                n.on[k]["pm"] = n.on[k]["p"]
        for k in h.on:
            if k not in n.on:
                n.runs[k] = ((n.runs.get(k) or []) + [t - h.on[k]["t0"]])[-5:]
                pk = h.on[k].get("pm", h.on[k]["p"])
                if pk >= MIN_EVENT:
                    n.lastp[k] = pk
        for k in n.on:
            if k not in h.on and k in h.last_off and t - h.last_off[k] < 900:
                n.gaps[k] = ((n.gaps.get(k) or []) + [t - h.last_off[k]])[-5:]
        return n

    def _ccost(self, k):
        """Extra cost from the fingerprint vote (0 when the fingerprints all say it's this device)."""
        pk = getattr(self, "_pk", None)
        if not pk:
            return 0.0
        return CLS_W * math.log(1.0 / max(pk.get(k, 0.0), 0.05)) - CLS_W * math.log(1.0 / max(pk.get("_top", 1.0), 0.05))

    def _step(self, t, d, hour):
        self._pk = None
        if d > 0:
            pr, pu = self.lib.fingerprint_vote(self.ph, {"dp": d, "dq": self.dq, "hour": hour}, False)
            top = 0.0
            for k in pr:
                top = max(top, pr[k])
            pr["_top"] = top
            self._pk = pr
        cands = []
        for h in self.hyps:
            opts = self._ups(h, t, d) if d > 0 else self._downs(h, t, -d)
            for o in opts:
                n = self._apply(h, t, o, hour)
                if n.note:
                    n.notes = (h.notes + [[t, n.note]])[-30:]
                cands.append(n)
        self._prune(cands)
        b = self.hyps[0]
        self._after_step(t, b, d, hour)

    def _after_step(self, t, b, d, hour):
        """Learning and hooks follow the explanation that is now shown."""
        a = b.act
        lib = self.lib
        if a is None:
            return
        if a[0] == "unk+" and lib.on_unknown and a[2] >= 80:
            lib.on_unknown(self.ph, a[2], t)
        if a[0] == "unk+" and a[2] >= MIN_EVENT:
            lib.ons = (lib.ons + [[self.ph, t]])[-20:]
        if a[0] == "on" and lib.on_known:
            lib.on_known(self.ph, a[1], a[2], t)
        if a[0] == "off":
            dv = lib.devices.get(a[1])
            if dv is not None:
                dur = a[3]
                dv["runs"] = dv.get("runs", 0) + 1
                if a[4] is not None:
                    dv["qs"] = (dv.get("qs", []) + [round(a[4])])[-30:]
                cap = 16 * 3600 if dv.get("long") else min(max(8 * dv["dmed"], 600), 4 * 3600)
                if dur * 1.3 > dv["dmax"] and dur * 1.3 <= cap:
                    dv["dmax"] = round(dur * 1.3)
            if lib.on_off:
                lib.on_off(self.ph, a[1], a[2], t, a[3])
            if lib.on_event:
                t0 = t - a[3]
                lib.on_event({"ph": self.ph, "dev": a[1], "dp": a[5] if len(a) > 5 and a[5] else a[2], "dq": a[4], "dur": a[3], "t0": t0,
                              "hour": time.localtime(t0).tm_hour if HAVE_TIME else hour})
        # A short "unknown" that a smart plug on this phase explains: the plug's device switched on (or off) and
        # the plug took ~10 s to report it, so the unmetered reading jumped until it did (the pool chlorinator,
        # 650 W, showed up as a mystery 10-second load several times an afternoon).
        plug_lag = False
        if a[0] == "unk-" and a[3] <= 25:
            vd = getattr(self, "veto_data", None)
            if vd is not None:
                for tc, dd in vd[1].get(self.ph, []):
                    if a[5] - 3 <= tc <= t + 15 and 0.6 * a[2] <= abs(dd) <= 1.6 * a[2]:
                        plug_lag = True
        # an unknown that was a metered device running while its plug was offline: not a new device either
        if a[0] == "unk-" and lib.claimed and lib.claimed(self.ph, a[5], a[2]):
            plug_lag = True
        if a[0] == "unk-" and lib.on_event and a[2] >= MIN_EVENT and not plug_lag:
            lib.on_event({"ph": self.ph, "dev": None, "dp": a[2], "dq": a[4], "dur": a[3], "t0": a[5],
                          "hour": time.localtime(a[5]).tm_hour if HAVE_TIME else hour})
        if a[0] == "unk-":
            p, dur, q, t0 = a[2], a[3], a[4], a[5]
            if lib.on_off:
                lib.on_off(self.ph, None, p, t, dur)
            if p >= MIN_EVENT and not plug_lag:
                glitch = False
                if dur <= 20:
                    for o in lib.ons:
                        if o[0] != self.ph and abs(o[1] - t0) <= 10:
                            glitch = True
                if not glitch:
                    extra = lib.context(self.ph, t0, t) if lib.context else None
                    cid = lib.add_event(self.ph, p, dur, t0, hour, extra, q)
                    self.events.append([t0, p, dur, cid])

    def _prune(self, cands):

        order = []
        for h in cands:
            order.append([h.cost, len(order), h])
        order.sort()
        seen = {}
        out = []
        for x in order:
            k = x[2].key()
            if k in seen:
                continue
            seen[k] = True
            out.append(x[2])
            if len(out) >= BEAM:
                break
        m = out[0].cost
        for h in out:
            h.cost -= m
        self.hyps = out
        self._sync()

    def refit(self, t, why):
        self.collapse()

    # ---- every reading ----
    def sample(self, t, raw, hour, q=None):
        if q is not None:
            self.qbuf = (self.qbuf + [[t, q]])[-40:]
        self.buf = (self.buf + [raw])[-3:]
        v = sorted(self.buf)[len(self.buf) // 2]
        self.v = v
        lt = getattr(self, "lt", None)
        self.lt = t
        f = 1.0 if lt is None else max(0.2, min(2.0, (t - lt) / 5.0))   # per-tick weights are per 5 s
        if not self.hyps:
            h = Hyp(self.base if self.base is not None else v)
            if self.on:
                h.on = self.on
                h.unknown = self.unknown
            self.hyps = [h]
            self.level = v
            self._sync()
            return
        devs = self.lib.devices
        # ongoing scoring: devices past their usual run time slowly lose credibility; readings that don't match
        # an explanation count against it; background drifts slowly only when the explanation fits
        for h in self.hyps:
            for k in list(h.on.keys()):
                if k not in devs:
                    del h.on[k]
                    continue
                el = t - h.on[k]["t0"]
                if self._dgated(k) and el > self._dgate_limit(k):
                    pnow = h.on[k]["p"]
                    t0k = h.on[k]["t0"]
                    qk = h.on[k].get("q")
                    del h.on[k]
                    alt = None
                    for k2 in devs:
                        d2 = devs[k2]
                        if (k2 != k and k2 not in h.on and d2["ph"] == self.ph and not d2.get("hidden") and not d2.get("burst")
                                and not d2.get("var") and not self._surge(k2) and el <= 1.5 * d2.get("dmax", 600)
                                and any([abs(pnow - lv) <= tol(lv) for lv in d2["levels"]])):
                            alt = k2
                    if alt:
                        h.on[alt] = {"p": pnow, "t0": t0k, "q": qk}
                    else:
                        h.unknown.append({"p": pnow, "t0": t0k, "q": qk})
                    continue
                if el < 120 and self._surge(k):
                    rr = v - h.total()
                    if abs(rr) < 0.6 * h.on[k]["p"]:
                        h.on[k]["p"] = max(devs[k]["levels"][0] * 0.6, h.on[k]["p"] + 0.5 * rr)
                    h.on[k]["pk"] = max(h.on[k].get("pk", 0), h.on[k]["p"])
                if devs[k].get("burst") and ((el > 20 and el < 120 and h.on[k]["p"] < 0.8 * h.on[k].get("pk", h.on[k]["p"]))
                                             or el > devs[k].get("light_max", 360)):
                    # Not the garage after all: its light is steady and goes off on a timer within a few minutes. A
                    # level that sags by a fifth in the first minute or two, or a "light" still on after 6 minutes,
                    # is a compressor whose start-up inrush looked like the door motor: the fridge or freezer on
                    # this phase (or an unknown load if none matches).
                    pnow = h.on[k]["p"]
                    t0k = h.on[k]["t0"]
                    del h.on[k]
                    alt = None
                    for k2 in devs:
                        d2 = devs[k2]
                        if (k2 not in h.on and d2["ph"] == self.ph and not d2.get("hidden") and not d2.get("burst")
                                and self._surge(k2) and abs(pnow - d2["levels"][0]) <= max(tol(d2["levels"][0]), 0.5 * d2["levels"][0])):
                            alt = k2
                    if alt:
                        h.on[alt] = {"p": pnow, "t0": t0k, "q": None}
                    else:
                        h.unknown.append({"p": pnow, "t0": t0k, "q": None})
                    continue
                if devs[k].get("var") and t - h.on[k].get("tc", h.on[k]["t0"]) > 120:
                    h.cost += 0.05 * f
                # A device that switched on stays on until a step that matches it switches it off - a heat lamp
                # runs as long as the shower does. Only appliances that cycle on their own (fridges, freezers)
                # have a natural run length; for them an impossibly long run means we missed the off.
                if self._surge(k) and el > min(devs[k]["dmax"], max(2400, 3 * devs[k].get("dmed", 600))):
                    h.cost += 0.05 * f
            r = v - h.total()
            if abs(r) < NOISE:
                h.base = max(0, h.base + 0.03 * f * r)
                h.over = 0
            else:
                h.over += f
                h.cost += 0.002 * f * min(abs(r), 2000) / 50
            # tiny unknowns fold into background after a minute; big ones last until they go off (max 6 h)
            keep = []
            for u in h.unknown:
                # (a house never has zero background: if the background ran dry, a long-running "unknown" is it)
                if (u["p"] < SMALL_UNKNOWN and t - u["t0"] > 60) or t - u["t0"] > 12 * 3600 or (h.base < 10 and t - u["t0"] > 1800):
                    h.base += u["p"]
                else:
                    keep.append(u)
            h.unknown = keep
        if self.hold:
            self.pend = None
            self._prune(self.hyps)
            return
        # step detection on the reading itself (not on any one explanation)
        d = v - self.level
        if abs(d) < NOISE:
            self.pend = None
            self.level += 0.1 * d
        else:
            sign = 1 if d > 0 else -1
            if self.pend and self.pend[0] == sign and abs(d - self.pend[1]) < max(80, 0.10 * abs(d)):
                self.pend = [sign, (self.pend[1] + d) / 2, self.pend[2] + 1, self.pend[3]]
            else:
                self.pend = [sign, d, 1, t]
            need = 2 if abs(d) >= 250 else 3
            if self.pend[2] >= need:
                step = self.pend[1]
                qa = self._qmed(self.pend[3] - 30, self.pend[3] - 6)
                qb = self._qmed(t - 6, t)
                self.dq = (qb - qa) if (qa is not None and qb is not None) else None
                self.step_t0 = self.pend[3]
                self.pend = None
                self.level = v
                self._step(t, step, hour)
        # everything has to add up: when the reading has been steady for a while and an explanation
        # still doesn't match it, that explanation must change (switch something off/on) to fit
        if self.pend is None and len(self.buf) == 3 and max(self.buf) - min(self.buf) < max(NOISE, 0.06 * v):
            cands = []
            fixed = False
            for h in self.hyps:
                r = v - h.total()
                # a reading below the story (something went off unseen) is fixed sooner than one above it
                # a reading below the story (something went off unseen) is fixed sooner than one above it
                if h.over >= 3 and abs(r) >= (max(1.2 * NOISE, 0.08 * v) if r < 0 else max(2 * NOISE, 0.08 * v)):
                    opts = self._ups(h, t, r) if r > 0 else self._downs(h, t, -r)
                    if abs(r) < 300:
                        # no clear switch was seen: most likely the background crept (fridge compressor, lights)
                        opts.append([0.4 + abs(r) / 300.0, "base", None, r])
                    for o in opts:
                        n = self._apply(h, t, o, hour)
                        n.cost += 0.3
                        n.over = 0
                        if n.note:
                            n.notes = (h.notes + [[t, n.note]])[-30:]
                        cands.append(n)
                    fixed = True
                else:
                    h.act = None
                    cands.append(h)
            if fixed:
                self.level = v
                self._prune(cands)
                self._after_step(t, self.hyps[0], 0, hour)
                return
        # keep the best first
        self._prune(self.hyps)


# ==== ENGINE END ====


# ---------------- Home Assistant glue (pyscript) ----------------
import json
import time

LIBFILE = "/config/appliance_library.json"
# Your meters and plugs live in /config/energy_monitoring.yaml (see config/energy_monitoring.example.yaml).
# The values below are only the defaults of the house this was built on; the file overrides them at load.
CONFIG_FILE = "/config/energy_monitoring.yaml"
NOTIFY = {"service": "notify"}   # config "notify:": e.g. mobile_app_<your phone> (default: notify.notify)
PHASES = ["a", "b", "c"]
ABS_PLUGS = ["sensor.hot_water_power"]
VOTE_SIGN = {"sign": -1}
QSRC = {"a": "sensor.sigen_plant_grid_phase_a_reactive_power", "b": "sensor.sigen_plant_grid_phase_b_reactive_power",
        "c": "sensor.sigen_plant_grid_phase_c_reactive_power"}   # kvar, every ~5 s
SRC = {"a": "sensor.phase_a_unmetered", "b": "sensor.phase_b_unmetered", "c": "sensor.phase_c_unmetered"}
ICON = {"hot_water_dispenser": "mdi:kettle-steam", "microwave": "mdi:microwave", "toaster": "mdi:toaster",
        "coffee_machine": "mdi:coffee-maker", "toilet_pump": "mdi:washing-machine", "oven": "mdi:stove"}
# devices whose kWh comes from a Riemann helper already (sensor.<slug>_energy); new ones get their kWh from here
HELPER_ENERGY = ["hot_water_dispenser", "microwave", "toaster", "coffee_machine", "toilet_pump", "oven"]

G = {"find": None, "watch": None, "watch_hit": 0, "watch_sent": 0, "lib": None, "ph": {}, "day": None, "stats": {}, "was_p": {}, "dirty": False, "last_save": 0, "pub_devs": [],
     "today": {}, "last_tick": None, "pulse": {}, "pulse_p": {}, "events": [], "evid": 1, "conf": {}, "rsel": None,
     "veto_z": {}, "veto_c": {}, "plug_trig": [], "plug_last": {}, "fb": {}, "fb_claims": []}
# plugs with "fallback: true": entity -> {"name", "ph", "watts" (config: typical running W, optional)}
FALLBACK = {}


@pyscript_compile
def _read_yaml(path):
    import os
    if not os.path.exists(path):
        return None
    import yaml
    with open(path) as f:
        return yaml.safe_load(f)


def _apply_config(cfg):
    """Take meters and plugs from /config/energy_monitoring.yaml (keeps the built-in defaults if there is no file)."""
    if not cfg:
        log.info("appliance detector: no %s, using built-in meters" % CONFIG_FILE)
        return
    m = cfg.get("meters") or {}
    phs = [str(x).lower() for x in (cfg.get("phases") or ["a", "b", "c"])]
    PHASES.clear()
    PHASES.extend(phs)
    SRC.clear()
    QSRC.clear()
    for ph in phs:
        SRC[ph] = "sensor.phase_%s_unmetered" % ph
        q = (m.get("grid_phase_reactive") or {}).get(ph)
        if q:
            QSRC[ph] = q
    if m.get("house_power"):
        VOTE_SIGN["house"] = m["house_power"]
    HPH.clear()
    for ph in (m.get("vote_phase_power") or {}):
        HPH[str(ph).lower()] = m["vote_phase_power"][ph]
    VOTE_SIGN["sign"] = float(m.get("vote_phase_sign", -1))
    METERED.clear()
    METERED_NAMES.clear()
    ALWAYS_BUSY.clear()
    ABS_PLUGS.clear()
    FALLBACK.clear()
    NOTIFY["service"] = str(cfg.get("notify") or "notify").replace("notify.", "", 1)
    for pl in (cfg.get("plugs") or []):
        e = pl["entity"]
        METERED.append(e)
        METERED_NAMES[e] = [pl.get("name") or e, str(pl.get("phase", "a")).lower()]
        if pl.get("always_busy"):
            ALWAYS_BUSY.append(e)
        if pl.get("abs"):
            ABS_PLUGS.append(e)
        if pl.get("fallback"):
            FALLBACK[e] = {"name": pl.get("name") or e, "ph": str(pl.get("phase", "a")).lower(),
                           "watts": float(pl["fallback_watts"]) if pl.get("fallback_watts") else None}
    log.info("appliance detector: %d phases, %d metered devices from %s" % (len(PHASES), len(METERED), CONFIG_FILE))


@pyscript_compile
def _read_file(path):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return None


@pyscript_compile
def _write_file(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    import os
    os.replace(tmp, path)


def _load():
    txt = task.executor(_read_file, LIBFILE)
    data = None
    if txt:
        try:
            data = json.loads(txt)
        except Exception:
            data = None
    if data:
        lib = Library(data.get("devices", {}), data.get("cands", {}), data.get("nextid", 1))
        G["stats"] = data.get("stats", {})
        G["day"] = data.get("day")
        lib.examples = data.get("examples", [])
        G["events"] = data.get("events", [])
        G["evid"] = data.get("evid", 1)
        G["conf"] = data.get("conf", {})
    else:
        devs = {}
        for k in SEED_DEVICES:
            devs[k] = dict(SEED_DEVICES[k])
        lib = Library(devs, {}, 1)
        G["stats"] = {}
    for k in lib.devices:
        dv = lib.devices[k]
        cap = min(max(8 * dv.get("dmed", 60), 600), 4 * 3600)
        if dv.get("dmax", 0) > cap and k not in ("oven", "towel_heater") and not dv.get("var") and not dv.get("long"):
            dv["dmax"] = cap
    G["lib"] = lib
    lib.context = _live_context
    lib.on_unknown = _live_on_unknown
    lib.on_known = _live_on_known
    lib.on_off = _live_on_off
    lib.on_event = _live_on_event
    lib.claimed = _fb_claimed
    G["fb"] = (data or {}).get("fb") or {}
    try:
        lib.vote_fn = _make_vote(task.executor(_read_file, SELF))
    except Exception as ex:
        log.warning("appliance fingerprint vote runs slow: %s" % ex)
    _apply_config(task.executor(_read_yaml, CONFIG_FILE))
    phs = {}
    for ph in PHASES:
        phs[ph] = Phase(ph, lib)
        G["veto_c"].setdefault(ph, [])
        phs[ph].veto_data = (G["veto_z"], G["veto_c"])
    G["ph"] = phs
    # carry on where we left off after a reload, so devices that are on aren't folded into the background
    if data and data.get("live") and time.time() - data.get("saved", 0) < 600:
        for ph in G["ph"]:
            sv = data["live"].get(ph)
            if sv and sv.get("base") is not None:
                P = G["ph"][ph]
                P.base = sv["base"]
                P.quiet = sv.get("quiet") or sv["base"]
                on = {}
                for k in sv.get("on", {}):
                    if k in lib.devices:
                        on[k] = sv["on"][k]
                P.on = on
                P.unknown = sv.get("unknown", [])
    G["dirty"] = True
    _publish_review()


def _plug_trigger(e, ph, ab):
    """Note big changes on a smart plug, so a short jump on its phase caused by the plug's reading lagging (or
    dropping to 0 for one update) isn't taken for an appliance pulse (Phase.pulse -> pulse_veto)."""
    @state_trigger(e)
    def _plug_changed(value=None, old_value=None):
        try:
            v = float(value)
            o = float(old_value)
        except Exception:
            return
        if ab:
            v = abs(v)
            o = abs(o)
        if abs(v - o) < 100:
            return
        t = time.time()
        lst = G["veto_c"].setdefault(ph, [])
        lst.append((t, v - o))
        keep = []
        for x in lst:
            if t - x[0] < 120:
                keep.append(x)
        lst[:] = keep
    return _plug_changed


def _poll_plugs(t):
    """Every 5 s: note big changes on each smart plug (by phase), for pulse_veto and the plug-lag check.
    (Polled rather than one trigger per plug: the per-plug triggers didn't reliably start.)"""
    for e in METERED_NAMES:
        try:
            v = float(state.get(e))
        except Exception:
            continue
        if e in ABS_PLUGS:
            v = abs(v)
        o = G["plug_last"].get(e)
        G["plug_last"][e] = v
        if o is None or abs(v - o) < 100:
            continue
        lst = G["veto_c"].setdefault(METERED_NAMES[e][1], [])
        lst.append((t, v - o))
        if len(lst) > 40:
            keep = []
            for x in lst:
                if t - x[0] < 120:
                    keep.append(x)
            lst[:] = keep


def _watch_plugs():
    G["plug_trig"] = []
    for e in METERED_NAMES:
        G["plug_trig"].append(_plug_trigger(e, METERED_NAMES[e][1], e in ABS_PLUGS))


# ---- plug fallback ("fallback: true" on a plug) ----
# A plug that drops off WiFi reads "unavailable", the phase-maths templates count it as 0 W, and its device's watts
# land in the phase's unmetered load: the engine sees an unexplained step about the size of the plug's last
# reading (the pool heat pump's Sonoff: "unknown 2918 W, heater-type" the minute it went offline). While the plug
# is offline that unknown - and any later one the same size on that phase, as the device cycles - is put down to
# the plug's device: shown as sensor.<plug>_fallback (detected: true, so phase X untracked takes it off and the
# house untracked template subtracts it) and never learned as a new device.
FB_TOL = 0.3        # an unknown within 30% (at least 200 W) of the device's running watts is the device
FB_MIN_RUN = 100    # W: plug readings above this are "running" and update the expected watts
FB_KEEP = 600       # s: a claimed load still counts as the device this long after it goes (the step down can lag)


def _fb_id(e):
    return "sensor." + e.split(".", 1)[-1] + "_fallback"


def _fb_reading(e):
    try:
        v = float(state.get(e))
    except Exception:
        return None
    if e in ABS_PLUGS:
        v = abs(v)
    try:
        if state.getattr(e).get("unit_of_measurement") == "kW":
            v = v * 1000
    except Exception:
        pass
    return v


def _fb_claimed(ph, t0, w):
    """Engine hook: was the unexplained load that started at t0 a plug-fallback device?"""
    for c in G["fb_claims"]:
        if c[0] == ph and abs(c[1] - t0) < 1:
            return True
    return False


def _fb_match(e, s, P):
    """The unexplained load on the plug's phase that is its device, or None."""
    run = s.get("run") or FALLBACK[e]["watts"]
    if not run:
        return None
    best = None
    for u in P.unknown:
        if u["p"] < MIN_EVENT:
            continue
        if s.get("claim") is not None and abs(u["t0"] - s["claim"]) < 1:
            return u   # keep the one already claimed, even if its watts have drifted
        if u["t0"] < s["off"] - 180:
            continue   # was already running before the plug went offline: something else
        if abs(u["p"] - run) > max(200, FB_TOL * run):
            continue
        if _fb_claimed(P.ph, u["t0"], u["p"]) and abs(u["t0"] - (s.get("claim") or -1)) >= 1:
            continue   # another offline plug's device
        if best is None or abs(u["p"] - run) < abs(best["p"] - run):
            best = u
    return best


def _fb_tick(t, dt):
    keep = []
    for c in G["fb_claims"]:
        if c[2] is None or t - c[2] < FB_KEEP:
            keep.append(c)
    G["fb_claims"] = keep
    for e in FALLBACK:
        f = FALLBACK[e]
        P = G["ph"].get(f["ph"])
        if P is None:
            continue
        s = G["fb"].setdefault(e, {"run": None, "off": None, "claim": None, "kwh": 0.0})
        v = _fb_reading(e)
        w = 0
        if v is not None:
            if s.get("off") is not None:
                P.ev(t, "%s plug back online (%d W)" % (f["name"], v))
                G["dirty"] = True
            s["off"] = None
            _fb_release(e, s, t)
            if v > FB_MIN_RUN:
                s["run"] = round(v)
        else:
            if s.get("off") is None:
                # first time we see it offline; after a restart with no record, any matching load will do
                s["off"] = t if G["last_tick"] is not None else 0
                s["kwh"] = 0.0
                P.ev(t, "%s plug offline (last %d W): watching phase %s for it" % (f["name"], s.get("run") or 0, f["ph"].upper()))
                G["dirty"] = True
            u = _fb_match(e, s, P)
            if u is not None:
                if s.get("claim") is None or abs(u["t0"] - s["claim"]) >= 1:
                    _fb_release(e, s, t)
                    s["claim"] = u["t0"]
                    P.ev(t, "%s (plug offline) on: %d W" % (f["name"], u["p"]))
                    G["dirty"] = True
                have = False
                for c in G["fb_claims"]:
                    if c[3] == e and abs(c[1] - u["t0"]) < 1:
                        c[2] = None
                        have = True
                if not have:   # (also after a restart: the claim is saved, the list isn't)
                    G["fb_claims"].append([f["ph"], u["t0"], None, e])
                w = u["p"]
            else:
                _fb_release(e, s, t)
            s["kwh"] = s.get("kwh", 0.0) + w * dt / 3.6e6
        off = s.get("off") is not None
        state.set(_fb_id(e), int(round(w)), {
            "friendly_name": f["name"] + " (plug offline)" if off else f["name"] + " fallback",
            "unit_of_measurement": "W", "device_class": "power", "state_class": "measurement",
            "icon": "mdi:power-plug-off" if off else "mdi:power-plug", "detected": True, "phase": f["ph"].upper(),
            "running": w > 0, "plug": e, "plug_offline": off,
            "offline_since": time.strftime("%H:%M", time.localtime(s["off"])) if off and s["off"] else None,
            "expected_w": s.get("run") or f["watts"], "kwh_while_offline": round(s.get("kwh", 0.0), 3)})


def _fb_release(e, s, t):
    """The claimed load has gone (or the plug is back): keep the claim a while so its step down isn't learned."""
    if s.get("claim") is None:
        return
    for c in G["fb_claims"]:
        if c[3] == e and abs(c[1] - s["claim"]) < 1 and c[2] is None:
            c[2] = t
    s["claim"] = None


ALWAYS_BUSY = ["sensor.smart_plug_mini_power_4", "sensor.smart_plug_mini_power_5", "sensor.smart_plug_mini_power_6",
               "sensor.dryer_current_consumption", "sensor.smart_plug_mini_power_10", "sensor.fishpond_current_consumption",
               "sensor.chlorinator_pool_power", "sensor.smart_plug_mini_power_2"]


def _live_context(ph, t0, t1):
    """Metered devices drawing power right now (when an unexplained load has just finished)."""
    out = []
    for e in METERED_NAMES:
        if e in ALWAYS_BUSY:
            continue
        try:
            v = abs(float(state.get(e)))
        except Exception:
            continue
        if v > 30:
            out.append(e)
    return out


def _live_on_unknown(ph, w, t):
    """Learn mode: collect the switch-on. Watch mode: tell the phone when a watched candidate seems to start."""
    F = G.get("find")
    if F and F["state"] == "listening":
        F["ons"].append([ph, None, w, t, G["ph"][ph].dq])
    cid = G.get("watch")
    c = G["lib"].cands.get(cid) if cid else None
    if not c or c["ph"] != ph:
        return
    pm = med(c["ps"])
    if abs(w - pm) > max(60, 0.15 * pm):
        return
    G["watch_hit"] = t
    if t - G.get("watch_sent", 0) < 120:
        return
    G["watch_sent"] = t
    msg = "%s may have just switched on: %d W on phase %s at %s. Look for what just started." % (
        cid, w, ph.upper(), time.strftime("%H:%M:%S", time.localtime(t)))
    try:
        service.call("notify", NOTIFY["service"], title="Mystery device running", message=msg)
    except Exception:
        pass
    persistent_notification.create(title="Mystery device running", message=msg, notification_id="appliance_watch")


def _save():
    lib = G["lib"]
    live = {}
    for ph in G["ph"]:
        P = G["ph"][ph]
        live[ph] = {"base": P.base, "quiet": P.quiet, "on": P.on, "unknown": P.unknown}
    data = {"devices": lib.devices, "cands": lib.cands, "nextid": lib.nextid, "stats": G["stats"], "day": G["day"],
            "live": live, "saved": time.time(), "examples": lib.examples, "events": G["events"][-80:],
            "evid": G["evid"], "conf": G["conf"], "fb": G["fb"]}
    task.executor(_write_file, LIBFILE, json.dumps(data))
    G["dirty"] = False
    G["last_save"] = time.time()


def _stat(k):
    if k not in G["stats"]:
        G["stats"][k] = {"uses": 0, "kwh": 0.0, "total": 0.0}
    return G["stats"][k]


def _hours_text(hours):
    tot = 0
    for h in hours:
        tot += h
    if tot == 0:
        return ""
    parts = [["night", range(0, 6)], ["morning", range(6, 12)], ["afternoon", range(12, 18)], ["evening", range(18, 24)]]
    out = []
    for p in parts:
        n = 0
        for h in p[1]:
            n += hours[h]
        if n * 4 >= tot:
            out.append(p[0])
    return ", ".join(out)


def _dur_text(s):
    if s < 90:
        return "%d s" % s
    if s < 5400:
        return "%d min" % round(s / 60)
    return "%.1f h" % (s / 3600)


@pyscript_compile
def _today_from_history(hass_obj, entity_ids, start_ts, end_ts):
    """Uses and kWh since midnight for each detected-device power sensor, from the recorder."""
    import datetime
    from homeassistant.components.recorder import history
    utc = datetime.timezone.utc
    raw = history.get_significant_states(hass_obj, datetime.datetime.fromtimestamp(start_ts, utc),
                                         datetime.datetime.fromtimestamp(end_ts, utc), entity_ids=entity_ids,
                                         include_start_time_state=True, significant_changes_only=False,
                                         minimal_response=True, no_attributes=True)
    out = {}
    for eid in entity_ids:
        pts = []
        for x in raw.get(eid, []):
            if isinstance(x, dict):
                st = x.get("state")
                tt = x.get("last_changed") or x.get("last_updated")
                if isinstance(tt, str):
                    tt = datetime.datetime.fromisoformat(tt)
            else:
                st = x.state
                tt = x.last_changed
            try:
                v = float(st)
            except Exception:
                v = 0.0
            pts.append((max(tt.timestamp(), start_ts), v))
        pts.sort()
        uses = 0
        kwh = 0.0
        prev = None
        for i in range(len(pts)):
            t, v = pts[i]
            t2 = pts[i + 1][0] if i + 1 < len(pts) else end_ts
            if v > 0 and (prev is None or prev <= 0) and t > start_ts:
                uses += 1
            kwh += v * (t2 - t) / 3.6e6
            prev = v
        out[eid] = [uses, kwh]
    return out


@pyscript_compile
def _first_seen(hass_obj, entity_ids, start_ts):
    """When each sensor first had a state today (later than midnight = it didn't exist yet)."""
    import datetime
    from homeassistant.components.recorder import history
    utc = datetime.timezone.utc
    raw = history.get_significant_states(hass_obj, datetime.datetime.fromtimestamp(start_ts, utc), None,
                                         entity_ids=entity_ids, include_start_time_state=True,
                                         significant_changes_only=False, minimal_response=True, no_attributes=True)
    out = {}
    for eid in entity_ids:
        lst = raw.get(eid, [])
        if not lst:
            out[eid] = start_ts + 86400
            continue
        x = lst[0]
        tt = x.get("last_changed") if isinstance(x, dict) else x.last_changed
        if isinstance(tt, str):
            tt = datetime.datetime.fromisoformat(tt)
        out[eid] = max(start_ts, tt.timestamp())
    return out


@pyscript_compile
def _replay_before(hass_obj, path, start_ts, cutoffs, devices, phases="abc"):
    """Replay the per-phase readings from midnight to each device's first sensor reading, counting its runs."""
    import datetime
    from homeassistant.components.recorder import history
    src = open(path).read()
    eng = src.split("# ==== ENGINE START ====")[1].split("# ==== ENGINE END ====")[0]
    ns = {}
    exec(eng, ns)
    end_ts = max(cutoffs.values()) if cutoffs else start_ts
    if end_ts <= start_ts + 60:
        return {}
    utc = datetime.timezone.utc
    ids = []
    for ph in phases:
        ids += ["sensor.phase_%s_unmetered" % ph, "sensor.phase_%s_untracked" % ph]
    raw = history.get_significant_states(hass_obj, datetime.datetime.fromtimestamp(start_ts, utc),
                                         datetime.datetime.fromtimestamp(end_ts, utc), entity_ids=ids,
                                         include_start_time_state=True, significant_changes_only=False,
                                         minimal_response=True, no_attributes=True)

    def series(eid):
        out = []
        for x in raw.get(eid, []):
            if isinstance(x, dict):
                st = x.get("state")
                tt = x.get("last_changed") or x.get("last_updated")
                if isinstance(tt, str):
                    tt = datetime.datetime.fromisoformat(tt)
            else:
                st = x.state
                tt = x.last_changed
            try:
                v = float(st)
            except Exception:
                continue
            if v == v:
                out.append((tt.timestamp(), v))
        out.sort()
        return out

    lib = ns["Library"](dict(devices))
    res = {}
    for ph in phases:
        um = series("sensor.phase_%s_unmetered" % ph)
        ut = series("sensor.phase_%s_untracked" % ph)
        first_um = um[0][0] if um else end_ts + 1
        ser = [x for x in ut if x[0] < first_um] + um
        if not ser:
            continue
        P = ns["Phase"](ph, lib)
        i = 0
        cur = None
        t = start_ts - (start_ts % 5) + 5
        on_prev = {}
        while t < end_ts:
            while i < len(ser) and ser[i][0] <= t:
                cur = ser[i][1]
                i += 1
            if cur is not None:
                P.sample(t, cur, datetime.datetime.fromtimestamp(t).hour)
                for k in P.on:
                    if t < cutoffs.get(k, 0):
                        r = res.setdefault(k, [0, 0.0])
                        r[1] += P.on[k]["p"] * 5 / 3.6e6
                        if not on_prev.get(k):
                            r[0] += 1
                on_prev = {}
                for k in P.on:
                    on_prev[k] = True
            t += 5
    return res


def _refresh_today():
    lib = G["lib"]
    ids = []
    for k in lib.devices:
        if not lib.devices[k].get("hidden"):
            ids.append("sensor." + k + "_power")
    lt = time.localtime()
    midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    try:
        today = task.executor(_today_from_history, hass, ids, midnight, time.time())
    except Exception as ex:
        log.warning("appliance today stats: %s" % ex)
        return
    # runs earlier today, before a device's sensor existed, come from replaying that part of the day (once a day)
    day = time.strftime("%Y-%m-%d")
    if G.get("pre_day") != day:
        G["pre_day"] = day
        G["pre"] = {}
        try:
            cut = task.executor(_first_seen, hass, ids, midnight)
            cutoffs = {}
            for eid in cut:
                if cut[eid] > midnight + 300:
                    cutoffs[eid[7:-6]] = cut[eid]
            if cutoffs:
                G["pre"] = task.executor(_replay_before, hass, SELF, midnight, cutoffs, lib.devices, "".join(PHASES))
        except Exception as ex:
            log.warning("appliance replay of earlier today: %s" % ex)
    for k in G.get("pre", {}):
        eid = "sensor." + k + "_power"
        r = today.get(eid, [0, 0.0])
        today[eid] = [r[0] + G["pre"][k][0], r[1] + G["pre"][k][1]]
    G["today"] = today


def _publish(dt):
    lib = G["lib"]
    now_s = time.time()
    day = time.strftime("%Y-%m-%d")
    if G["day"] != day:
        G["day"] = day
        for k in G["stats"]:
            G["stats"][k]["uses"] = 0
            G["stats"][k]["kwh"] = 0.0
        G["dirty"] = True
    shown = []
    for k in lib.devices:
        dv = lib.devices[k]
        P = G["ph"][dv["ph"]]
        p = max(P.power(k), G["pulse_p"].get(k, 0))
        st = _stat(k)
        st["total"] += G["was_p"].get(k, 0) * dt / 3.6e6   # energy of the last interval at the power it had
        G["was_p"][k] = p
        on = p > 0
        td = G.get("today", {}).get("sensor." + k + "_power")
        if td:
            st["uses"] = td[0]
            st["kwh"] = td[1]
        if dv.get("hidden"):
            continue
        shown.append(k)
        state.set("sensor." + k + "_power", int(round(p)), {
            "friendly_name": dv["name"] + " power", "unit_of_measurement": "W", "device_class": "power",
            "state_class": "measurement", "icon": ICON.get(k, "mdi:flash"), "running": on, "detected": True,
            "phase": dv["ph"].upper(), "uses_today": st["uses"], "kwh_today": round(st["kwh"], 3),
            "confidence": _confidence(k),
            "on_since": time.strftime("%H:%M", time.localtime(P.on[k]["t0"])) if k in P.on else None,
            "longer_than_usual": bool(k in P.on and now_s - P.on[k]["t0"] > max(60, 1.5 * dv.get("dmed", 300)))})
        if k not in HELPER_ENERGY:
            state.set("sensor." + k + "_energy", round(st["total"], 3), {
                "friendly_name": dv["name"] + " energy", "unit_of_measurement": "kWh", "device_class": "energy",
                "state_class": "total_increasing", "icon": ICON.get(k, "mdi:flash")})
    # devices that were forgotten: blank their sensors
    for k in G["pub_devs"]:
        if k not in shown:
            state.set("sensor." + k + "_power", 0, {"friendly_name": k + " (removed)", "detected": False})
    G["pub_devs"] = shown


def _publish_lists():
    lib = G["lib"]
    days = 1.0
    cl = []
    for cid in lib.cands:
        c = lib.cands[cid]
        if c["n"] < MIN_RUNS:
            continue
        span = max(1.0, (time.time() - c["first"]) / 86400)
        cl.append([-c["n"], cid, {
            "id": cid, "phase": c["ph"].upper(), "power": med(c["ps"]), "run": _dur_text(med(c["ds"])),
            "runs": c["n"], "per_day": round(c["n"] / span, 1), "kwh": round(c["kwh"], 3),
            "when": _hours_text(c["hours"]), "last": time.strftime("%a %-d %b %H:%M", time.localtime(c["last"])),
            "source": "history" if c.get("scan") else "live", "phase_sure": int(c.get("conf", 1) * 100)}])
    cl.sort()
    cands = []
    labels = []
    for x in cl:
        c = x[2]
        cands.append(c)
        labels.append("%s · phase %s%s · %d W · runs %s · %s a day" % (c["id"], c["phase"], "" if c["phase_sure"] >= 80 else "?",
                                                                     c["power"], c["run"], c["per_day"]))
    few = 0
    for cid in lib.cands:
        if lib.cands[cid]["n"] < MIN_RUNS:
            few += 1
    devs = []
    names = []
    for k in lib.devices:
        dv = lib.devices[k]
        st = _stat(k)
        lv = []
        for x in dv["levels"]:
            lv.append(str(int(x)))
        devs.append({"name": dv["name"], "slug": k, "phase": dv["ph"].upper(), "levels": " / ".join(lv) + " W",
                     "kind": kind(dv["levels"][0], med(dv["qs"])) if dv.get("qs") else "",
                     "run": _dur_text(dv["dmed"]), "hidden": dv.get("hidden", False),
                     "running": G["ph"][dv["ph"]].power(k) > 0,
                     "uses_today": st["uses"], "kwh_today": round(st["kwh"], 3)})
        names.append(dv["name"])
    names.sort()
    log = []
    for ph in G["ph"]:
        for e in G["ph"][ph].log:
            log.append([e[0], ph.upper(), e[1]])
    log.sort()
    recent = []
    for e in log[-20:]:
        recent.append(time.strftime("%H:%M:%S", time.localtime(e[0])) + " · " + e[1] + " · " + e[2])
    recent.reverse()
    unk = {}
    for ph in PHASES:
        unk[ph.upper()] = []
    for ph in G["ph"]:
        for u in G["ph"][ph].unknown:
            if u["p"] >= MIN_EVENT and not _fb_claimed(ph, u["t0"], u["p"]):
                unk[ph.upper()].append({"w": int(u["p"]), "since": time.strftime("%H:%M", time.localtime(u["t0"])),
                                        "kind": kind(u["p"], u.get("q")) if u.get("q") is not None else ""})
    metered = []
    for e in METERED_NAMES:
        metered.append({"entity": e, "name": METERED_NAMES[e][0], "phase": METERED_NAMES[e][1].upper()})
    state.set("sensor.appliance_candidates", len(cands), {
        "unknown_now": unk, "metered": metered,
        "friendly_name": "Undiscovered devices", "icon": "mdi:magnify-scan", "unit_of_measurement": "found",
        "candidates": cands, "seen_once_or_twice": few, "devices": devs, "recent": recent,
        "baseline": _baselines()})
    G["labels"] = labels
    _set_options("input_select.appliance_candidate", ["(pick one)"] + labels)
    _publish_slots()
    _set_options("input_select.appliance_device", ["(pick one)"] + names)


WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _hints(ph, p, d, per_day, hours):
    """Rough rule-of-thumb guesses (not AI) from power, run length and timing."""
    night = 0
    tot = 0
    for h in range(24):
        tot += hours[h]
        if h < 6:
            night += hours[h]
    nightish = tot > 0 and night * 5 >= tot
    meal = 0
    for h in [6, 7, 8, 11, 12, 13, 17, 18, 19]:
        meal += hours[h]
    mealish = tot > 0 and meal * 10 >= tot * 6
    out = []
    if 60 <= p <= 300 and 300 <= d <= 3600 and per_day >= 6:
        out.append("Fridge/freezer compressor or a pump that cycles all day")
    if 400 <= p <= 1200 and d <= 120 and nightish:
        out.append("Pump (pressure, toilet/macerator or circulation) - short runs at any hour")
    if 1500 <= p <= 3000 and d <= 300 and mealish:
        out.append("Kettle / dispenser / microwave / cooktop element - short, around mealtimes")
    if 1000 <= p <= 3500 and d >= 600:
        out.append("Heater, oven, dryer or other heating element running for a while")
    if 100 <= p <= 600 and d >= 1800 and not nightish:
        out.append("TV, computer, lights or a small heater left on for hours")
    if p >= 1800 and d >= 1800 and nightish:
        out.append("Something big overnight - EV charger, storage heater, pool or spa heater")
    if 150 <= p <= 400 and 60 <= d <= 900 and mealish:
        out.append("Rangehood, blender/mixer or other small kitchen appliance")
    if not out:
        out.append("No obvious match - check the run times below against what was on")
    return out


def _publish_detail():
    lib = G["lib"]
    cid = _cid(state.get("input_select.appliance_candidate") or "")
    c = lib.cands.get(cid)
    if not c:
        state.set("sensor.appliance_candidate_detail", "none", {"friendly_name": "Discovered device detail",
                                                                 "icon": "mdi:magnify"})
        return
    ps = sorted(c["ps"])
    ds = sorted(c["ds"])
    span = max(1.0, (time.time() - c["first"]) / 86400)
    wd = [0] * 7
    runs = []
    for r in c.get("runs", []):
        lt = time.localtime(r[0])
        wd[lt.tm_wday] += 1
    withc = {}
    nruns = 0
    for r in c.get("runs", []):
        nruns += 1
        for e in (r[3] if len(r) > 3 else []):
            withc[e] = withc.get(e, 0) + 1
    together = []
    for e in withc:
        if withc[e] * 3 >= nruns and withc[e] >= 2:
            together.append([-withc[e], METERED_NAMES.get(e, [e])[0] + " (%d of %d runs)" % (withc[e], nruns)])
    together.sort()
    tg = []
    for x in together:
        tg.append(x[1])
    plugs = []
    for e in METERED_NAMES:
        if METERED_NAMES[e][1] == c["ph"]:
            plugs.append(e)
    for r in reversed(c.get("runs", [])[-15:]):
        if r[0] >= 1795901860:   # per-phase unmetered sensor exists from 29 Nov 2026 08:37
            ents = ["sensor.phase_" + c["ph"] + "_unmetered"]
        else:
            ents = ["sensor.sigen_plant_consumed_power", "sensor.power_meter_phase_" + c["ph"] + "_active_power"]
        a = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r[0] - 600))
        b = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r[0] + r[2] + 600))
        url = "/history?entity_id=" + ",".join(ents + plugs) + "&start_date=" + a + "&end_date=" + b
        names = []
        for e in (r[3] if len(r) > 3 else []):
            names.append(METERED_NAMES.get(e, [e])[0])
        runs.append({"when": time.strftime("%a %-d %b %H:%M", time.localtime(r[0])), "w": r[1], "for": _dur_text(r[2]),
                     "url": url, "with": ", ".join(names),
                     "type": kind(r[1], r[4]) if len(r) > 4 and r[4] is not None else ""})
    mx = 1
    for h in c["hours"]:
        mx = max(mx, h)
    bars = []
    for h in range(24):
        n = c["hours"][h]
        bars.append({"h": h, "n": n, "bar": "█" * int(round(8 * n / mx)) if n else ""})
    pm = med(ps)
    dm = med(ds)
    state.set("sensor.appliance_candidate_detail", cid, {
        "friendly_name": "Discovered device detail", "icon": "mdi:magnify",
        "phase": c["ph"].upper(), "phase_sure": int(c.get("conf", 1) * 100),
        "source": "history scan" if c.get("scan") else "live",
        "power_min": ps[0], "power_med": pm, "power_max": ps[-1],
        "run_min": _dur_text(ds[0]), "run_med": _dur_text(dm), "run_max": _dur_text(ds[-1]),
        "runs": c["n"], "per_day": round(c["n"] / span, 1), "kwh": round(c["kwh"], 3),
        "kwh_per_day": round(c["kwh"] / span, 3), "first": time.strftime("%a %-d %b %H:%M", time.localtime(c["first"])),
        "last": time.strftime("%a %-d %b %H:%M", time.localtime(c["last"])),
        "weekdays": wd, "hours": bars, "recent_runs": runs, "hints": _hints(c["ph"], pm, dm, c["n"] / span, c["hours"]),
        "together": tg, "watching": G.get("watch") == cid,
        "kind": kind(pm, med(c["qs"])) if c.get("qs") else "", "var": med(c["qs"]) if c.get("qs") else None,
        "last_seen_live": time.strftime("%H:%M:%S", time.localtime(G["watch_hit"])) if G.get("watch") == cid and G["watch_hit"] else ""})


@state_trigger("input_select.appliance_candidate")
def appliance_detail_on_pick():
    if G["lib"] is not None:
        _publish_detail()
        _publish_slots()


def _set_options(entity, opts):
    cur = state.getattr(entity) or {}
    if cur.get("options") != opts:
        try:
            input_select.set_options(entity_id=entity, options=opts)
        except Exception:
            pass


@time_trigger("startup")
def appliance_detector_start():
    _load()
    _find_status("idle", "")
    _refresh_today()
    _publish(0)
    _publish_lists()
    _publish_detail()


@state_trigger("sensor.phase_a_unmetered", "sensor.phase_b_unmetered", "sensor.phase_c_unmetered")
def appliance_pulse_watch(var_name=None, value=None):
    """Short bursts between the 5 s ticks (microwave defrost pulses, coffee machine)."""
    if G["lib"] is None:
        return
    ph = var_name[13:14]
    P = G["ph"].get(ph)
    if P is None:
        return
    try:
        x = float(value)
    except Exception:
        return
    t = time.time()
    pu, e = P.pulse(G["pulse"].get(ph), t, x)
    G["pulse"][ph] = pu
    _pulse_event(P, e, t, x)


def _pulse_event(P, e, t, x):
    if e is None:
        return
    k = e[1]
    eid = "sensor." + k + "_power"
    if e[0] == "show":
        G["pulse_p"][k] = e[2]
        state.set(eid, int(round(e[2])))
    elif e[0] == "end":
        if k not in G["pulse_p"]:
            # an end-only burst (garage door): show it for its few seconds
            state.set(eid, int(round(e[2] + P.power(k))))
            task.sleep(max(1.0, min(5.0, e[3])))
        G["pulse_p"].pop(k, None)
        state.set(eid, int(round(P.power(k))))
        P.ev(t, "%s pulse %d W, %d s" % (G["lib"].devices[k]["name"], e[2], e[3]))
        t0 = t - e[3]
        _live_on_event({"ph": P.ph, "dev": k, "dp": e[2], "dq": None, "dur": e[3], "t0": t0,
                        "hour": time.localtime(t0).tm_hour, "pulse": True})
        P.buf = [x, x, x]
        P.level = x
        P.pend = None
        G["dirty"] = True
    elif e[0] == "long":
        # a normal run after all: hand it back to the main detector (which saw the step held back)
        G["pulse_p"].pop(k, None)
        state.set(eid, int(round(P.power(k))))
    elif e[0] == "veto":
        # a smart plug's reading lagged or blipped, not an appliance: undo the display and carry on
        G["pulse_p"].pop(k, None)
        state.set(eid, int(round(P.power(k))))
        P.ev(t, "ignored a %d W, %d s jump (a plug's reading lagged)" % (e[2], e[3]))
        P.buf = [x, x, x]
        P.level = x
        P.pend = None


GAP_SINCE = {}


def _check_adds_up(ph, t, v, hour, q):
    """The devices shown on a phase must add up to what the phase reads. The engine reconciles this itself when the
    reading is steady, but if something upstream stops it (a pulse hold, a pending step, a stale hypothesis) the
    page ends up showing a kettle on at 2.3 kW while the phase reads 460 W. This is the guard at the glue level:
    if the gap has lasted 45 s, say why in the log, clear whatever is holding the engine back and make it reconcile."""
    try:
        P = G["ph"][ph]
        if not P.hyps:
            return
        gap = P.v - P.hyps[0].total()
        state.set("sensor.appliance_gap_" + ph, int(round(gap)),
                  {"unit_of_measurement": "W", "friendly_name": "Phase %s: reading minus devices" % ph.upper()})
        if abs(gap) < max(200, 0.25 * max(P.v, 0)):
            GAP_SINCE.pop(ph, None)
            return
        since = GAP_SINCE.setdefault(ph, t)
        if t - since < 45:
            return
        log.warning("appliance detector phase %s: reading %d W but devices add up to %d W for %d s "
                    "(hold=%s pend=%s over=%s on=%s) - forcing a reconcile"
                    % (ph, int(P.v), int(P.hyps[0].total()), int(t - since), P.hold, P.pend,
                       [round(h.over, 1) for h in P.hyps[:3]], list(P.on.keys())))
        P.hold = False
        G["pulse"][ph] = None
        P.pend = None
        for h in P.hyps:
            h.over = max(h.over, 3)
        P.buf = [v, v, v]
        P.sample(t, v, hour, q)
        GAP_SINCE[ph] = t
    except Exception as ex:
        log.warning("appliance detector adds-up check failed: %s" % ex)



@time_trigger("period(now, 5s)")
def appliance_detector_tick():
    if G["lib"] is None:
        _load()
    t = time.time()
    hour = time.localtime(t).tm_hour
    _poll_plugs(t)
    for ph in G["ph"]:
        try:
            v = float(state.get(SRC[ph]))   # (not there yet while Home Assistant is starting)
        except Exception:
            continue
        q = None
        try:
            q = float(state.get(QSRC[ph])) * 1000
        except Exception:
            q = None
        pu = G["pulse"].get(ph)
        if pu is not None and t - pu["last"] > 12:
            G["pulse"][ph], e = G["ph"][ph].pulse(pu, t, v)
            G["ph"][ph].hold = False
            _pulse_event(G["ph"][ph], e, t, v)
        G["ph"][ph].sample(t, v, hour, q)
        _check_adds_up(ph, t, v, hour, q)
    dt = 5 if G["last_tick"] is None else min(60, t - G["last_tick"])
    try:
        _fb_tick(t, dt)
    except Exception as ex:
        log.warning("appliance detector plug fallback failed: %s" % ex)
    G["last_tick"] = t
    _find_tick(t)
    _publish_now()
    _publish(dt)
    if G["dirty"] or t - G["last_save"] > 60:
        _save()


def _baselines():
    out = {}
    for ph in G["ph"]:
        out[ph.upper()] = int(G["ph"][ph].base or 0)
    return out


def _publish_now():
    unk = {}
    for ph in PHASES:
        unk[ph.upper()] = []
    for ph in G["ph"]:
        for u in G["ph"][ph].unknown:
            if u["p"] >= MIN_EVENT and not _fb_claimed(ph, u["t0"], u["p"]):
                unk[ph.upper()].append({"w": int(u["p"]), "since": time.strftime("%H:%M", time.localtime(u["t0"])),
                                        "kind": kind(u["p"], u.get("q")) if u.get("q") is not None else ""})
    n = 0
    for x in unk:
        n += len(unk[x])
    bg = {}
    for ph in G["ph"]:
        bg[ph.upper()] = int(G["ph"][ph].base or 0)
    state.set("sensor.appliance_unknown_now", n, {"friendly_name": "Unrecognised loads on", "icon": "mdi:help-circle-outline",
                                                  "loads": unk, "background": bg})


@time_trigger("period(now, 30s)")
def appliance_detector_lists():
    if G["lib"] is not None:
        _refresh_today()
        _publish_lists()
        _publish_detail()


def _cid(candidate):
    return str(candidate).split(" ")[0].strip()


@service
def appliance_track(candidate=None, name=None):
    """Name a discovered candidate so it is tracked as a device (same name as an existing device = add to it)."""
    cid = _cid(candidate)
    name = (name or "").strip()
    if cid not in G["lib"].cands or not name:
        log.warning("appliance_track: unknown candidate %s or empty name" % candidate)
        return
    slug = G["lib"].classify(cid, name)
    log.info("appliance_track: %s -> %s" % (cid, slug))
    _save()
    _publish_lists()


@service
def appliance_ignore(candidate=None):
    """Hide a candidate (still recognised so it stops coming back, but left in 'Phase X other')."""
    cid = _cid(candidate)
    if cid not in G["lib"].cands:
        return
    G["lib"].classify(cid, "Ignored " + cid, hidden=True)
    _save()
    _publish_lists()


@service
def appliance_forget(device=None):
    """Stop tracking a device; its future runs become candidates again."""
    lib = G["lib"]
    for k in list(lib.devices.keys()):
        if lib.devices[k]["name"] == device:
            del lib.devices[k]
            for ph in G["ph"]:
                if k in G["ph"][ph].on:
                    del G["ph"][ph].on[k]
                G["ph"][ph].collapse()
    _save()
    _publish(0)
    _publish_lists()


@service
def appliance_import(data=None):
    """Add candidates found by a history back-scan: data = JSON list of {ph, ps, ds, hours, n, first, last, kwh}."""
    lib = G["lib"]
    try:
        items = json.loads(data)
    except Exception:
        log.warning("appliance_import: bad data")
        return
    added = 0
    for it in items:
        ph = it.get("ph")
        if ph not in PHASES:
            continue
        pm = med(it["ps"])
        dm = max(10, med(it["ds"]))
        # already a tracked device?
        if lib.matching(ph, pm, {}):
            continue
        target = None
        for cid in lib.cands:
            c = lib.cands[cid]
            if c["ph"] == ph and abs(med(c["ps"]) - pm) <= max(60, 0.12 * pm):
                cd = max(10, med(c["ds"]))
                if cd / 3 <= dm <= cd * 3 or (cd >= 600 and dm >= 600):
                    target = cid
        if target is None:
            target = ph.upper() + str(lib.nextid)
            lib.nextid += 1
            lib.cands[target] = {"id": target, "ph": ph, "ps": [], "ds": [], "hours": [0] * 24, "n": 0,
                                 "first": it["first"], "last": it["last"], "kwh": 0.0}
        c = lib.cands[target]
        c["ps"] = (it["ps"] + c["ps"])[-60:]
        c["ds"] = (it["ds"] + c["ds"])[-60:]
        hrs = []
        for h in range(24):
            hrs.append(c["hours"][h] + it["hours"][h])
        c["hours"] = hrs
        c["n"] += it["n"]
        c["first"] = min(c["first"], it["first"])
        c["last"] = max(c["last"], it["last"])
        c["kwh"] += it["kwh"]
        added += 1
    log.info("appliance_import: %d groups added" % added)
    _save()
    _publish_lists()


# ---------------- history scan (runs natively in a worker thread) ----------------
SELF = "/config/pyscript/appliance_detector.py"
HOUSE = "sensor.sigen_plant_consumed_power"
HPH = {"a": "sensor.power_meter_phase_a_active_power", "b": "sensor.power_meter_phase_b_active_power",
       "c": "sensor.power_meter_phase_c_active_power"}
METERED = ["sensor.sonoff_1001e87340_power", "sensor.sonoff_1001e87833_power", "sensor.sonoff_1001e8783f_power",
           "sensor.smart_plug_mini_power_2", "sensor.smart_plug_mini_power", "sensor.smart_plug_mini_power_3",
           "sensor.fishpond_current_consumption", "sensor.dryer_current_consumption", "sensor.smart_plug_mini_power_6",
           "sensor.smart_plug_mini_power_4", "sensor.smart_plug_mini_power_5", "sensor.smart_plug_mini_power_7",
           "sensor.smart_plug_mini_power_8", "sensor.smart_plug_mini_power_9", "sensor.smart_plug_mini_power_10",
           "sensor.tesla_power", "sensor.chlorinator_pool_power", "sensor.hot_water_power"]
SCAN = {"running": False}
METERED_NAMES = {
    "sensor.sonoff_1001e87340_power": ["Aircon upstairs", "a"], "sensor.sonoff_1001e8783f_power": ["Pool heat pump", "a"],
    "sensor.fishpond_current_consumption": ["Pool solar", "a"], "sensor.smart_plug_mini_power_4": ["Freezer", "a"],
    "sensor.smart_plug_mini_power_8": ["TV downstairs", "a"], "sensor.tesla_power": ["Tesla", "a"],
    "sensor.chlorinator_pool_power": ["Pool chlorinator", "a"],
    "sensor.smart_plug_mini_power_2": ["Pool robot", "a"], "sensor.smart_plug_mini_power": ["Washing machine", "b"],
    "sensor.smart_plug_mini_power_3": ["Dishwasher", "b"], "sensor.dryer_current_consumption": ["Office", "b"],
    "sensor.smart_plug_mini_power_5": ["Fridge", "b"], "sensor.smart_plug_mini_power_7": ["TV upstairs", "b"],
    "sensor.smart_plug_mini_power_9": ["Dryer", "b"],
    "sensor.sonoff_1001e87833_power": ["Aircon downstairs", "c"], "sensor.smart_plug_mini_power_6": ["Outdoor fridge", "c"],
    "sensor.smart_plug_mini_power_10": ["Sonos", "c"], "sensor.hot_water_power": ["Hot water", "c"]}


@pyscript_compile
def _scan_day(hass_obj, path, start_ts, end_ts, seeds, house, hph, metered, tzname, vote_sign=-1, abs_plugs=("sensor.hot_water_power",)):
    """Replay one day of the whole-house unmetered load through the detector; return the unexplained on/off events
    with a phase vote from the grid meter's per-phase readings."""
    import datetime
    import zoneinfo
    from homeassistant.components.recorder import history
    src = open(path).read()
    eng = src.split("# ==== ENGINE START ====")[1].split("# ==== ENGINE END ====")[0]
    ns = {}
    exec(eng, ns)
    tz = zoneinfo.ZoneInfo(tzname)
    utc = datetime.timezone.utc
    start = datetime.datetime.fromtimestamp(start_ts, utc)
    end = datetime.datetime.fromtimestamp(end_ts, utc)
    ids = [house] + list(hph.values()) + metered
    raw = history.get_significant_states(hass_obj, start, end, entity_ids=ids, include_start_time_state=True,
                                         significant_changes_only=False, minimal_response=True, no_attributes=True)

    def series(eid):
        out = []
        for s in raw.get(eid, []):
            if isinstance(s, dict):
                st = s.get("state")
                tt = s.get("last_changed") or s.get("last_updated")
                if isinstance(tt, str):
                    tt = datetime.datetime.fromisoformat(tt)
            else:
                st = s.state
                tt = s.last_changed
            try:
                v = float(st)
            except Exception:
                continue
            if v != v:
                continue
            out.append((tt.timestamp(), v))
        out.sort()
        return out

    hs = series(house)
    if not hs:
        return []
    mets = []
    for e in metered:
        mets.append((e, series(e)))
    grid = {}
    for ph in hph:
        g = []
        for t, v in series(hph[ph]):
            g.append((t, vote_sign * v))   # we want + = buying
        grid[ph] = g
    seeds_h = {}
    for k in seeds:
        d = dict(seeds[k])
        d["ph"] = "h"
        seeds_h[k] = d
    lib = ns["Library"](seeds_h)
    P = ns["Phase"]("h", lib)
    ptr = {"h": 0}
    cur = {"h": None}
    mptr = [0] * len(mets)
    mval = [0.0] * len(mets)
    t = max(start_ts, hs[0][0])
    t = t - (t % 5) + 5
    while t < end_ts:
        while ptr["h"] < len(hs) and hs[ptr["h"]][0] <= t:
            cur["h"] = hs[ptr["h"]][1]
            ptr["h"] += 1
        if cur["h"] is None:
            t += 5
            continue
        tot = cur["h"] * 1000.0
        for i in range(len(mets)):
            ser = mets[i][1]
            while mptr[i] < len(ser) and ser[mptr[i]][0] <= t:
                mval[i] = ser[mptr[i]][1]
                mptr[i] += 1
            tot -= abs(mval[i]) if mets[i][0] in abs_plugs else mval[i]
        P.sample(t, tot, datetime.datetime.fromtimestamp(t, tz).hour)
        t += 5

    def at(g, tt):
        lo = None
        for x in g:
            if x[0] <= tt:
                lo = x[1]
            else:
                break
        return lo

    def after(g, a, b):
        for x in g:
            if a < x[0] < b:
                return x[1]
        return None

    def vote(t0, t1, p):
        if t1 - t0 >= 12:
            d = {}
            for ph in grid:
                pre = at(grid[ph], t0 - 3)
                post = after(grid[ph], t0 + 4, min(t1 - 2, t0 + 60))
                if pre is None or post is None:
                    d = None
                    break
                d[ph] = post - pre
            if d:
                s = sorted(d.items(), key=lambda x: -x[1])
                if s[0][1] >= 0.3 * p and s[0][1] - s[1][1] >= 0.3 * p:
                    return s[0][0]
        d = {}
        for ph in grid:
            pre = at(grid[ph], t1 - 3)
            post = after(grid[ph], t1 + 4, t1 + 60)
            if pre is None or post is None:
                return None
            d[ph] = post - pre
        s = sorted(d.items(), key=lambda x: x[1])
        if -s[0][1] >= 0.3 * p and s[1][1] - s[0][1] >= 0.3 * p:
            return s[0][0]
        return None

    # how much of the day each metered device is busy; ones busy most of the time (fridges, desk) say nothing
    busy = {}
    for e, ser in mets:
        on_t = 0.0
        for i in range(len(ser)):
            t_a = max(ser[i][0], start_ts)
            t_b = ser[i + 1][0] if i + 1 < len(ser) else end_ts
            if abs(ser[i][1]) > 30 and t_b > t_a:
                on_t += t_b - t_a
        busy[e] = on_t / max(1.0, end_ts - start_ts)

    def running(ser, a, b):
        last = None
        for x in ser:
            if x[0] <= a:
                last = x[1]
            elif x[0] <= b:
                if abs(x[1]) > 30:
                    return True
            else:
                break
        return last is not None and abs(last) > 30

    out = []
    for e in P.events:
        t0, p, dur = e[0], e[1], e[2]
        if dur < 15 or p < 150:
            continue   # 10-second blips on the whole-house reading are mostly metering noise
        w = []
        for name, ser in mets:
            if busy.get(name, 1) < 0.5 and running(ser, t0 - 600, t0 + dur + 600):
                w.append(name)
        out.append([t0, p, dur, vote(t0, t0 + dur, p), datetime.datetime.fromtimestamp(t0, tz).hour, w])
    return out


@pyscript_compile
def _scan_cluster(events, path, min_runs):
    """Group the events into candidate devices; each group's phase is the majority of its votes."""
    import math
    src = open(path).read()
    eng = src.split("# ==== ENGINE START ====")[1].split("# ==== ENGINE END ====")[0]
    ns = {}
    exec(eng, ns)
    lib = ns["Library"]()
    mem = {}
    for t0, p, dur, ph, hr, w in events:
        cid = lib.add_event("h", p, dur, t0, hr)
        if cid:
            mem.setdefault(cid, []).append([t0, p, dur, ph, hr, w])
    groups = list(mem.values())
    med = ns["med"]

    def st(g):
        return med([x[1] for x in g]), med([x[2] for x in g])

    while True:
        S = [st(g) for g in groups]
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                pi, di = S[i]
                pj, dj = S[j]
                if abs(pi - pj) > max(60, 0.10 * max(pi, pj)):
                    continue
                r = max(di, dj) / max(10, min(di, dj))
                if r > 3 and not (di >= 600 and dj >= 600):
                    continue
                sc = abs(pi - pj) / max(pi, pj) + math.log(max(r, 1)) / 10
                if best is None or sc < best[0]:
                    best = (sc, i, j)
        if best is None:
            break
        groups[best[1]] = groups[best[1]] + groups[best[2]]
        del groups[best[2]]
    res = []
    for g in groups:
        if len(g) < min_runs:
            continue
        v = {}
        for x in g:
            if x[3]:
                v[x[3]] = v.get(x[3], 0) + 1
        tot = sum(v.values())
        ph = max(v, key=v.get) if v else None
        hours = [0] * 24
        for x in g:
            hours[x[4]] += 1
        res.append({"ph": ph, "conf": (v[ph] / tot) if ph else 0, "votes": tot, "n": len(g),
                    "ps": [round(x[1]) for x in g][-60:], "ds": [round(x[2]) for x in g][-60:], "hours": hours,
                    "first": min(x[0] for x in g), "last": max(x[0] for x in g),
                    "runs": [[round(x[0]), round(x[1]), round(x[2]), x[5]] for x in sorted(g)][-40:],
                    "kwh": sum(x[1] * x[2] for x in g) / 3.6e6})
    return res


def _scan_status(state_txt, attrs):
    a = {"friendly_name": "History scan", "icon": "mdi:history"}
    for k in attrs:
        a[k] = attrs[k]
    state.set("sensor.appliance_scan", state_txt, a)


@service
def appliance_scan(days=7, phase="All"):
    """Look back over the recorder history for repeating loads and list them as discovered devices."""
    if SCAN["running"]:
        return
    SCAN["running"] = True
    try:
        days = max(1, min(30, int(float(days))))
        phase = str(phase).strip().lower()
        want = None if phase.startswith("all") else phase[:1]
        lib = G["lib"]
        tzname = str(hass.config.time_zone)
        end = time.time()
        start = end - days * 86400
        events = []
        t = start
        i = 0
        while t < end:
            i += 1
            _scan_status("scanning day %d of %d" % (i, days), {"days": days, "phase": phase.upper()})
            ev = task.executor(_scan_day, hass, SELF, t, min(t + 86400, end), lib.devices, VOTE_SIGN.get("house") or HOUSE, HPH, METERED, tzname,
                               VOTE_SIGN["sign"], list(ABS_PLUGS))
            events = events + ev
            t += 86400
        _scan_status("grouping %d events" % len(events), {"days": days, "phase": phase.upper()})
        groups = task.executor(_scan_cluster, events, SELF, MIN_RUNS)
        # replace the results of any previous scan
        for cid in list(lib.cands.keys()):
            if lib.cands[cid].get("scan"):
                del lib.cands[cid]
        found = 0
        unsure = 0
        for g in groups:
            ph = g["ph"]
            if ph is None or g["conf"] < 0.6 or g["votes"] < 2:
                unsure += 1
                continue
            if want and ph != want:
                continue
            cid = "H" + ph.upper() + str(lib.nextid)
            lib.nextid += 1
            lib.cands[cid] = {"id": cid, "ph": ph, "ps": g["ps"], "ds": g["ds"], "hours": g["hours"], "n": g["n"],
                              "first": g["first"], "last": g["last"], "kwh": g["kwh"], "scan": True, "runs": g["runs"],
                              "conf": round(g["conf"], 2)}
            found += 1
        _save()
        _publish_lists()
        _scan_status("done", {"days": days, "phase": phase.upper(), "events": len(events), "found": found,
                              "unsure_phase": unsure, "finished": time.strftime("%a %H:%M")})
    except Exception as ex:
        _scan_status("failed", {"error": str(ex)[:250]})
        log.error("appliance_scan failed: %s" % ex)
    finally:
        SCAN["running"] = False


@service
def appliance_clear_scan():
    """Remove everything the history scans found that hasn't been named."""
    lib = G["lib"]
    for cid in list(lib.cands.keys()):
        if lib.cands[cid].get("scan"):
            del lib.cands[cid]
    _save()
    _publish_lists()
    state.set("sensor.appliance_scan", "unknown", {"friendly_name": "History scan", "icon": "mdi:history"})


@service
def appliance_rename(device=None, name=None):
    """Rename a tracked device (its sensors keep their entity ids and history)."""
    name = (name or "").strip()
    if not name:
        return
    lib = G["lib"]
    for k in lib.devices:
        if lib.devices[k]["name"] == device:
            lib.devices[k]["name"] = name
    _save()
    _publish(0)
    _publish_lists()


@service
def appliance_watch(candidate=None):
    """Notify the phone the next times something like this candidate switches on (pick again to stop)."""
    cid = _cid(candidate)
    if G.get("watch") == cid or cid not in G["lib"].cands:
        G["watch"] = None
    else:
        G["watch"] = cid
        G["watch_hit"] = 0
    _publish_detail()


@service
def appliance_rename(device=None, name=None):
    """Rename a tracked device (its sensors keep their entity ids and history)."""
    name = (name or "").strip()
    if not name:
        return
    lib = G["lib"]
    for k in lib.devices:
        if lib.devices[k]["name"] == device:
            lib.devices[k]["name"] = name
    _save()
    _publish(0)
    _publish_lists()


@service
def appliance_watch(candidate=None):
    """Notify the phone the next times something like this candidate switches on (pick again to stop)."""
    cid = _cid(candidate)
    if G.get("watch") == cid or cid not in G["lib"].cands:
        G["watch"] = None
    else:
        G["watch"] = cid
        G["watch_hit"] = 0
    _publish_detail()



# ---------------- Find a device: Start, switch it on (and off), Stop, then name it ----------------
def _live_on_known(ph, slug, w, t):
    F = G.get("find")
    if F and F["state"] == "listening":
        F["ons"].append([ph, slug, w, t, G["ph"][ph].dq])


def _live_on_off(ph, slug, w, t, dur):
    F = G.get("find")
    if F and F["state"] == "listening":
        F["offs"].append([ph, slug, w, t, dur])


def _find_status(st, msg, extra=None):
    a = {"friendly_name": "Find a device", "icon": "mdi:target", "message": msg}
    if extra:
        for k in extra:
            a[k] = extra[k]
    state.set("sensor.appliance_find", st, a)


@service
def appliance_find_start():
    """Start listening: switch the mystery device on (and off again if you like), then press Stop."""
    G["find"] = {"state": "listening", "t0": time.time(), "ons": [], "offs": [], "result": None, "peaks": {}}
    _find_status("listening", "Listening... switch the device ON now (then off again if you can), then press Stop.")


def _find_tick(t):
    F = G.get("find")
    if not F or F["state"] != "listening":
        return
    # also keep the biggest unexplained blip on each phase, for loads too brief to register as a switch-on
    for ph in G["ph"]:
        P = G["ph"][ph]
        try:
            v = float(state.get(SRC[ph]))
        except Exception:
            continue
        if P.base is None:
            continue
        r = v - P.explained()
        pk = F["peaks"].get(ph)
        if r > 80:
            if pk is None or r > pk[0]:
                F["peaks"][ph] = [r, t, 1 if pk is None else pk[2] + 1]
            else:
                pk[2] += 1
    secs = int(t - F["t0"])
    n = len(F["ons"])
    _find_status("listening", "Listening for %d:%02d... %s Press Stop when done." % (
        secs // 60, secs % 60, ("saw %d switch-on%s." % (n, "" if n == 1 else "s")) if n else "nothing switched on yet."))
    if secs > 1800:
        appliance_find_stop()


@service
def appliance_find_stop():
    """Stop listening and show what switched on."""
    F = G.get("find")
    if not F or F["state"] != "listening":
        return
    lib = G["lib"]
    if not F["ons"]:
        F["state"] = "nothing"
        best = None
        for ph in F["peaks"]:
            if best is None or F["peaks"][ph][0] > best[1][0]:
                best = (ph, F["peaks"][ph])
        if best and best[1][0] >= 100:
            secs = best[1][2] * 5
            _find_status("nothing", "No steady switch-on, but a brief jump of about %d W on phase %s at %s (about %d s). "
                                    "That's too short to track automatically - it may be a motor that only runs a few "
                                    "seconds." % (best[1][0], best[0].upper(),
                                                  time.strftime("%H:%M:%S", time.localtime(best[1][1])), secs))
        else:
            _find_status("nothing", "Nothing switched on while listening (nothing over about 100 W on any phase). It may "
                                    "be very small, battery powered, or it switched on before Start. Try again.")
        return
    # biggest switch-on, adding steps on the same phase within 15 s of it (eg a lead-in then the main load)
    best = None
    for o in F["ons"]:
        if best is None or o[2] > best[2]:
            best = o
    ph = best[0]
    w = 0
    for o in F["ons"]:
        if o[0] == ph and abs(o[3] - best[3]) <= 15 and o[1] == best[1]:
            w += o[2]
    dur = None
    for f in F["offs"]:
        if f[0] == ph and f[3] > best[3] and abs(f[2] - w) <= max(150, 0.3 * w):
            dur = f[4]
            break
    others = len(F["ons"]) - 1
    if best[1]:
        F["state"] = "known"
        _find_status("known", "That was %s (already tracked): %d W on phase %s." % (
            lib.devices[best[1]]["name"], w, ph.upper()))
        return
    match = None
    for cid in lib.cands:
        c = lib.cands[cid]
        if c["ph"] == ph and abs(med(c["ps"]) - w) <= tol(w):
            match = cid
    F["state"] = "found"
    F["result"] = {"ph": ph, "w": round(w), "dur": dur, "t": best[3], "match": match}
    qk = kind(w, best[4]) if len(best) > 4 and best[4] is not None else ""
    msg = "Found: %d W on phase %s%s" % (w, ph.upper(), (" (" + qk + ")") if qk else "")
    msg += (", ran %s" % _dur_text(dur)) if dur else ", still on"
    if match:
        msg += " - looks like discovered group %s (%d earlier runs)" % (match, lib.cands[match]["n"])
    if others:
        msg += " (%d other smaller switch-on%s ignored)" % (others, "" if others == 1 else "s")
    _find_status("found", msg + ". Type a name and press Save.", {"phase": ph.upper(), "watts": round(w)})


@service
def appliance_find_save(name=None):
    """Save what Find found as a tracked device (same name as an existing device = another setting of it)."""
    F = G.get("find")
    name = (name or "").strip()
    if not F or F["state"] != "found" or not name:
        return
    r = F["result"]
    what = _add_device(name, r["ph"], r["w"], r["dur"], r["match"])
    # if it's still on, it's this device from now
    P = G["ph"][r["ph"]]
    slug = slugify(name) if slugify(name) in G["lib"].devices else None
    for k in G["lib"].devices:
        if G["lib"].devices[k]["name"] == name:
            slug = k
    if slug:
        # what you just showed it is the best fingerprint there is
        G["lib"].learn({"ph": r["ph"], "dp": float(r["w"]), "dq": P.dq, "hour": time.localtime().tm_hour,
                        "dur": r["dur"], "t0": time.time()}, slug, "user")
    if slug and not r["dur"]:
        for i in range(len(P.unknown) - 1, -1, -1):
            u = P.unknown[i]
            if abs(u["p"] - r["w"]) <= tol(r["w"]):
                P.unknown.pop(i)
                P.on[slug] = {"p": u["p"], "t0": u["t0"], "alts": []}
                break
        P.collapse()
    F["state"] = "saved"
    _find_status("saved", what)
    _publish_lists()


def _add_device(name, ph, w, dur, match):
    lib = G["lib"]
    slug = slugify(name)
    if slug in lib.devices and lib.devices[slug]["ph"] == ph:
        dv = lib.devices[slug]
        new = True
        for x in dv["levels"]:
            if abs(x - w) <= tol(x):
                new = False
        if new:
            dv["levels"] = sorted(dv["levels"] + [round(w)])
        what = "Added a %d W setting to %s." % (w, dv["name"])
    else:
        if slug in lib.devices:
            slug = slug + "_" + ph
        dm = dur if dur else 300
        lib.devices[slug] = {"name": name, "ph": ph, "levels": [round(w)], "dmin": 5, "dmed": round(dm),
                             "dmax": max(600, round(dm * 4)) if dur else 7200, "learned": not dur}
        what = "Saved %s: %d W on phase %s." % (name, w, ph.upper())
    if match and match in lib.cands:
        c = lib.cands.pop(match)
        ds = sorted(c["ds"])
        dv = lib.devices[slug]
        dv["dmed"] = med(ds)
        dv["dmax"] = max(dv["dmax"], round(ds[-1] * 1.5))
        what += " Merged discovered group %s (%d runs)." % (match, c["n"])
    _save()
    return what


@service
def appliance_find_cancel():
    G["find"] = None
    _find_status("idle", "")


@service
def appliance_add(name=None, phase=None, watts=None, seconds=None):
    """Add a device by hand."""
    ph = str(phase or "").lower()[:1]
    if ph not in PHASES or not name or not watts:
        return
    _add_device(str(name).strip(), ph, float(watts), float(seconds) if seconds else None, None)
    _publish_lists()


# ---------------- fingerprints: check recent detections ----------------
RSLOTS = 8


def _confidence(k):
    cs = G["conf"].get(k) or []
    if not cs:
        return None
    tot = 0.0
    for c in cs:
        tot += c
    return int(round(100 * tot / len(cs)))


def _live_on_event(ev):
    lib = G["lib"]
    # Coffee then a hot-water top-up: the coffee machine's heater pulses (300-1400 W, a few seconds each) look
    # just like microwave defrost pulses. When the hot water dispenser runs, "microwave" pulses on its phase in the
    # few minutes before were the coffee machine.
    if ev.get("dev") == "hot_water_dispenser" and "coffee_machine" in lib.devices:
        for e in G["events"]:
            if (e.get("pulse") and e.get("dev") == "microwave" and e.get("ph") == ev.get("ph") and not e.get("reviewed")
                    and -10 <= ev["t0"] - (e["t0"] + (e.get("dur") or 0)) <= 300):
                e["dev"] = "coffee_machine"
                e["why"] = "coffee, then topped up from the hot water dispenser"
    # pulses a few seconds apart are one use (a microwave on defrost, a coffee machine brewing): one entry, not 20
    if ev.get("pulse") and G["events"]:
        last = G["events"][-1]
        if (last.get("pulse") and last.get("dev") == ev.get("dev") and last.get("ph") == ev.get("ph")
                and not last.get("reviewed") and ev["t0"] - (last["t0"] + (last.get("dur") or 0)) < 60):
            last["dur"] = ev["t0"] + (ev.get("dur") or 0) - last["t0"]
            last["dp"] = max(last["dp"], ev["dp"])
            last["n"] = last.get("n", 1) + 1
            G["dirty"] = True
            _publish_review()
            return
    pr, pu = lib.fingerprint_vote(ev["ph"], ev, True)
    alts = []
    for k in pr:
        alts.append([round(pr[k], 2), k])
    alts.sort()
    alts.reverse()
    ev["alts"] = alts[:3]
    ev["pu"] = round(pu, 2)
    dev = ev.get("dev")
    ev["conf"] = round(pr.get(dev, 0.0), 2) if dev else 0.0
    ev["id"] = G["evid"]
    G["evid"] += 1
    if dev:
        G["conf"][dev] = ((G["conf"].get(dev) or []) + [ev["conf"]])[-10:]
        if ev["conf"] >= 0.8 and ev.get("dur", 0) >= 3:
            lib.learn(ev, dev, "auto")
    G["events"] = (G["events"] + [ev])[-80:]
    G["dirty"] = True
    _publish_review()


def _review_list():
    now = time.time()
    out = []
    for i in range(len(G["events"]) - 1, -1, -1):
        e = G["events"][i]
        if e.get("reviewed") or now - e["t0"] > 86400:
            continue
        if (e.get("dev") is None and e["dp"] >= MIN_EVENT) or (e.get("dev") and e.get("conf", 1) < 0.6):
            out.append(e)
        if len(out) >= RSLOTS:
            break
    return out


def _dname(k):
    dv = G["lib"].devices.get(k)
    return dv["name"] if dv else str(k)


def _ev_label(e):
    when = time.strftime("%a %H:%M", time.localtime(e["t0"]))
    d = int(e.get("dur") or 0)
    dtxt = ("%d s" % d) if d < 120 else ("%d min" % int(round(d / 60.0)))
    what = "%s · %s · %d W for %s" % (when, e["ph"].upper(), int(e["dp"]), dtxt)
    if e.get("dev"):
        return "%s — %s? (%d%% sure)" % (what, _dname(e["dev"]), int(100 * e.get("conf", 0)))
    if e.get("alts"):
        return "%s — unknown (closest: %s %d%%)" % (what, _dname(e["alts"][0][1]), int(100 * e["alts"][0][0]))
    return "%s — unknown" % what


def _find_event(eid):
    for e in G["events"]:
        if e["id"] == eid:
            return e
    return None


def _publish_review():
    rl = _review_list()
    ids = []
    for e in rl:
        ids.append(e["id"])
    if G["rsel"] not in ids:
        G["rsel"] = None
    for i in range(RSLOTS):
        if i < len(rl):
            sel = rl[i]["id"] == G["rsel"]
            state.set("sensor.appliance_review_%d" % (i + 1), "selected" if sel else "row",
                      {"friendly_name": _ev_label(rl[i]),
                       "icon": "mdi:radiobox-marked" if sel else ("mdi:help-circle-outline" if not rl[i].get("dev") else "mdi:progress-question")})
        else:
            state.set("sensor.appliance_review_%d" % (i + 1), "empty", {"friendly_name": "", "icon": "mdi:minus"})
    e = _find_event(G["rsel"]) if G["rsel"] else None
    ch = []
    if e:
        if e.get("dev"):
            ch.append(e["dev"])
        for a in e.get("alts", []):
            if a[1] not in ch:
                ch.append(a[1])
    names = []
    for i in range(3):
        if i < len(ch):
            names.append(_dname(ch[i]))
        else:
            names.append("")
    G["rchoices"] = ch[:3]
    for i in range(3):
        if names[i]:
            state.set("sensor.appliance_review_choice_%d" % (i + 1), "choice",
                      {"friendly_name": "It was the " + names[i], "icon": "mdi:check"})
        else:
            state.set("sensor.appliance_review_choice_%d" % (i + 1), "empty", {"friendly_name": "", "icon": "mdi:minus"})
    state.set("sensor.appliance_review_sel", "selected" if e else "none",
              {"friendly_name": "Selected detection", "label": _ev_label(e) if e else ""})
    sure = []
    for k in G["lib"].devices:
        dv = G["lib"].devices[k]
        if dv.get("hidden"):
            continue
        nu = 0
        na = 0
        for x in G["lib"].examples:
            if x["dev"] == k:
                if x.get("src") == "user":
                    nu += 1
                else:
                    na += 1
        sure.append({"name": dv["name"], "phase": dv["ph"].upper(), "confidence": _confidence(k), "taught": nu, "learned": na})
    state.set("sensor.appliance_review", len(rl), {
        "friendly_name": "Detections to check", "icon": "mdi:check-decagram-outline",
        "selected": _ev_label(e) if e else "", "choice_1": names[0], "choice_2": names[1], "choice_3": names[2],
        "devices": sure})


@pyscript_compile
def _make_vote(src):
    eng = src.split("\n# ==== ENGINE START ====\n")[1].split("\n# ==== ENGINE END ====\n")[0]
    ns = {}
    exec(eng, ns)
    L = ns["Library"]

    def vote(examples, devices, ph, fp, use_dur):
        lb = L(devices, {}, 1)
        lb.examples = examples
        return lb.fingerprint_vote(ph, fp, use_dur)
    return vote


@service
def appliance_review_pick(slot=None):
    """Select row <slot> in the 'check recent detections' list."""
    rl = _review_list()
    i = int(slot) - 1
    if 0 <= i < len(rl):
        G["rsel"] = None if G["rsel"] == rl[i]["id"] else rl[i]["id"]
    _publish_review()


def _review_teach(k):
    e = _find_event(G["rsel"]) if G["rsel"] else None
    if e is None or k is None:
        return
    G["lib"].learn(e, k, "user")
    e["reviewed"] = True
    e["answer"] = k
    if e.get("dev") != k:
        P = G["ph"][e["ph"]]
        P.ev(time.time(), "you said the %d W run at %s was %s" % (e["dp"], time.strftime("%H:%M", time.localtime(e["t0"])), _dname(k)))
    G["rsel"] = None
    G["dirty"] = True
    _save()
    _publish_review()


@service
def appliance_review_answer(choice=None):
    """It was choice 1, 2 or 3 (as shown)."""
    i = int(choice) - 1
    ch = G.get("rchoices") or []
    if 0 <= i < len(ch):
        _review_teach(ch[i])


@service
def appliance_review_other():
    """It was a different device (picked in the device list), or a new one (typed in the name box)."""
    e = _find_event(G["rsel"]) if G["rsel"] else None
    if e is None:
        return
    lib = G["lib"]
    pick = state.get("input_select.appliance_device")
    k = None
    for x in lib.devices:
        if lib.devices[x]["name"] == pick:
            k = x
    if k is None:
        name = str(state.get("input_text.appliance_name") or "").strip()
        if not name or name in ("unknown", "unavailable"):
            return
        _add_device(name, e["ph"], float(e["dp"]), float(e.get("dur") or 0) or None, None)
        for x in lib.devices:
            if lib.devices[x]["name"] == name and lib.devices[x]["ph"] == e["ph"]:
                k = x
        _publish_lists()
    _review_teach(k)


@service
def appliance_examples_add(data=None):
    """Add taught fingerprints: data = JSON list of {dev, ph, dp, dq, hour, dur}."""
    items = json.loads(data) if isinstance(data, str) else (data or [])
    for it in items:
        if it.get("dev") in G["lib"].devices:
            G["lib"].learn({"ph": it["ph"], "dp": float(it["dp"]), "dq": it.get("dq"), "hour": it.get("hour"),
                            "dur": it.get("dur"), "t0": it.get("t")}, it["dev"], it.get("src") or "user")
    G["dirty"] = True
    _save()
    _publish_review()


@service
def appliance_review_skip():
    """Not sure / ignore this one."""
    e = _find_event(G["rsel"]) if G["rsel"] else None
    if e:
        e["reviewed"] = True
        G["rsel"] = None
        G["dirty"] = True
    _publish_review()


# ---------------- selectable rows for the discovered list ----------------
SLOTS = 10


@service
def appliance_pick(slot=None):
    """Select the discovered device shown in row <slot>."""
    i = int(slot) - 1
    labels = G.get("labels", [])
    if 0 <= i < len(labels):
        input_select.select_option(entity_id="input_select.appliance_candidate", option=labels[i])
        _publish_detail()
        _publish_slots()


def _publish_slots():
    labels = G.get("labels", [])
    cur = state.get("input_select.appliance_candidate")
    for i in range(SLOTS):
        if i < len(labels):
            sel = labels[i] == cur
            state.set("sensor.appliance_row_%d" % (i + 1), "selected" if sel else "row",
                      {"friendly_name": labels[i], "icon": "mdi:radiobox-marked" if sel else "mdi:radiobox-blank"})
        else:
            state.set("sensor.appliance_row_%d" % (i + 1), "empty", {"friendly_name": "", "icon": "mdi:minus"})


@service
def appliance_is_on(device=None):
    """Tell the detector a device is on right now (fixes one that was folded into the background)."""
    lib = G["lib"]
    for k in lib.devices:
        dv = lib.devices[k]
        if dv["name"] == device and k not in G["ph"][dv["ph"]].on:
            P = G["ph"][dv["ph"]]
            p = dv["levels"][0]
            P.base = max(0, P.base - p)
            P.on[k] = {"p": p, "t0": time.time(), "alts": []}
            P.collapse()


@service
def appliance_reassign(device=None, to=None):
    """What's running now as <device> is really <to> (eg toaster -> air fryer)."""
    lib = G["lib"]
    src = None
    dst = None
    for k in lib.devices:
        if lib.devices[k]["name"].lower() == str(device).lower():
            src = k
        if lib.devices[k]["name"].lower() == str(to).lower():
            dst = k
    if not src or not dst:
        return
    P = G["ph"][lib.devices[src]["ph"]]
    if src in P.on and dst not in P.on:
        P.on[dst] = P.on.pop(src)
        P.ev(time.time(), "%s is really %s" % (lib.devices[src]["name"], lib.devices[dst]["name"]))
        P.collapse()
    _save()
    _publish(0)



@service
def appliance_set(device=None, dmed=None, dmax=None, var_lo=None, var_hi=None, burst_lo=None, burst_hi=None,
                  light_lo=None, light_hi=None, levels=None, dmin=None, long=None):
    """Adjust how long a device typically / at most runs (seconds), its power levels ("370" or "920,1780" W),
    or give it a variable power range (W)."""
    lib = G["lib"]
    for k in lib.devices:
        if lib.devices[k]["name"].lower() == str(device).lower():
            if levels:
                lv = []
                for x in str(levels).split(","):
                    if x.strip():
                        lv.append(round(float(x)))
                if lv:
                    lib.devices[k]["levels"] = sorted(lv)
            if dmin:
                lib.devices[k]["dmin"] = float(dmin)
            if burst_lo is not None and burst_hi is not None:
                lib.devices[k]["burst"] = [float(burst_lo), float(burst_hi)]
            if light_lo is not None and light_hi is not None:
                lib.devices[k]["light"] = [float(light_lo), float(light_hi)]
            if var_lo is not None and var_hi is not None:
                lib.devices[k]["var"] = [float(var_lo), float(var_hi)] if float(var_hi) > 0 else None
            if dmed:
                lib.devices[k]["dmed"] = float(dmed)
            if dmax:
                lib.devices[k]["dmax"] = float(dmax)
            if long is not None:
                # 19 Dec 2026: runs for hours (pool pump) - not cut back to the usual 4-hour limit
                lib.devices[k]["long"] = str(long).lower() in ("1", "true", "yes", "on")
    _save()
    _publish_lists()



@service
def appliance_group(device=None, on=True):
    """Mark a device as a group of look-alike appliances that can run at the same time."""
    for k in G["lib"].devices:
        if G["lib"].devices[k]["name"].lower() == str(device).lower():
            G["lib"].devices[k]["group"] = bool(on)
    _save()

log.warning("appliance_detector loaded (marker 20261221a)")
