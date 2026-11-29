"""Tiny Home Assistant client used by the replay / backfill tools.

Set HA_URL (e.g. http://homeassistant.local:8123) and HA_TOKEN (a long-lived access token) in the
environment. Never commit the token."""
import json, os, urllib.request
from urllib.parse import urlparse

URL = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
TOK = os.environ["HA_TOKEN"]


def rest(path, data=None, method=None):
    req = urllib.request.Request(URL + path, data=json.dumps(data).encode() if data is not None else None,
                                 method=method or ("POST" if data is not None else "GET"),
                                 headers={"Authorization": "Bearer " + TOK, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
        try:
            return json.loads(body or b"null")
        except ValueError:
            return body.decode()


_ws = None
_n = [0]


def call(msg):
    """One websocket command (recorder/statistics_during_period, history/..., lovelace/config, energy/...)."""
    global _ws
    if _ws is None:
        import websocket  # pip install websocket-client
        u = urlparse(URL)
        _ws = websocket.create_connection(("wss" if u.scheme == "https" else "ws") + "://" + u.netloc + "/api/websocket", timeout=60)
        json.loads(_ws.recv())
        _ws.send(json.dumps({"type": "auth", "access_token": TOK}))
        a = json.loads(_ws.recv())
        assert a["type"] == "auth_ok", a
    _n[0] += 1
    msg = dict(msg, id=_n[0])
    _ws.send(json.dumps(msg))
    while True:
        r = json.loads(_ws.recv())
        if r.get("id") == _n[0] and r.get("type") == "result":
            return r
