"""Shared helpers for the offline tools: config, time zone, the detector engine."""
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)


def config(path=None):
    path = path or os.environ.get("EM_CONFIG") or os.path.join(ROOT, "config", "energy_monitoring.yaml")
    if not os.path.exists(path):
        path = os.path.join(ROOT, "config", "energy_monitoring.example.yaml")
    c = yaml.safe_load(open(path))
    c["phases"] = [str(p).lower() for p in c.get("phases", ["a", "b", "c"])]
    c.setdefault("timezone", "UTC")
    for p in c.get("plugs", []):
        p["phase"] = str(p.get("phase", "a")).lower()
    return c


def engine(path=None):
    """The detector's engine (Library, Phase, ...) as a plain-Python namespace."""
    src = open(path or os.path.join(ROOT, "pyscript", "appliance_detector.py")).read()
    a, b = "\n# ==== ENGINE START ====\n", "\n# ==== ENGINE END ====\n"
    ns = {}
    exec(src[src.index(a) + len(a):src.index(b)], ns)
    return ns


def library(path=None):
    """Your device library: copy /config/appliance_library.json from Home Assistant to data/library.json."""
    path = path or os.path.join(DATA, "library.json")
    if not os.path.exists(path):
        path = os.path.join(ROOT, "examples", "library.example.json")
    d = json.load(open(path))
    return d.get("devices", d), d.get("examples", [])
