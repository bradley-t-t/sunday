#!/usr/bin/env python3
"""Late answers pushed to the phone the moment they land, through Sunday's ntfy server (deploy/ntfy).

The Sunday app is signed by a personal Apple team, which Apple gives no push, so once iOS put the
app to sleep a follow-up waited until the app was opened again. Now each new follow-up waits
CLAIM_S for the app to claim it (/followups/claim: the app is awake and says or shows it itself);
one nobody claims is pushed, and the phone's ntfy app shows it at once (the Mac mirrors it). A claim
after the push is told so, and the app shows nothing more, so a follow-up is never shown twice.

followup-pushes.json in the gateway's state folder: {"start": n, "claimed": {n: at}, "pushed": {n: {"at", "id", "added"}}}.
Follow-ups up to "start" (the newest when this first ran) are never pushed.
ops/sunday-device-check.py reads "pushed" to time how long the phone took to read each one.
"""
import json
import threading
import time
import urllib.request

from utils.cars.CarUtility import STATE, VOICE_DATA, log, read_json, write_json

CONFIG = VOICE_DATA / "ntfy.json"    # deploy/ntfy/setup.sh writes it: url, topic and the Pi's write token
FILE = STATE / "followup-pushes.json"
CLAIM_S = 4         # how long a new follow-up waits for an awake app to claim it
STALE_S = 600       # one older than this is given up on: the app shows it when it next opens
KEEP = 200
TICK_S = 0.5        # how often followups.json is read; the voice server writes it from another process

_lock = threading.Lock()
_state = None


def _load():
    global _state
    if _state is None:
        s = read_json(FILE)
        _state = {"start": int(s.get("start") or 0), "claimed": dict(s.get("claimed") or {}),
                  "pushed": dict(s.get("pushed") or {})}
    return _state


def _save(s):
    for k in ("claimed", "pushed"):
        s[k] = {n: s[k][n] for n in sorted(s[k], key=int)[-KEEP:]}
    try:
        write_json(FILE, s)
    except OSError as e:
        log("push state not saved: %s" % e)


def claim(n: int) -> bool:
    """The app is saying or showing follow-up n itself. True when it was already pushed."""
    with _lock:
        s = _load()
        if str(n) in s["pushed"]:
            return True
        s["claimed"][str(n)] = time.time()
        _save(s)
        return False


def _publish(item: dict, cfg: dict) -> str:
    text = item.get("brief") or item.get("text") or ""
    body = {"topic": cfg["topic"], "title": "Sunday", "message": text[:1000],
            "click": "sunday://followup/%d" % int(item["n"])}
    req = urllib.request.Request(cfg["url"].rstrip("/"), data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + cfg["token"],
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read()).get("id") or ""


def _tick(items: list, seen: dict, cfg: dict):
    now = time.time()
    with _lock:
        s = _load()
        if not s["start"]:
            s["start"] = max([int(i.get("n", 0)) for i in items] or [1])
            _save(s)
        for i in items:
            n = int(i.get("n", 0))
            k = str(n)
            if n <= s["start"] or k in s["claimed"] or k in s["pushed"]:
                continue
            if now - seen.setdefault(n, now) < CLAIM_S:
                continue
            added = float(i.get("at") or now)
            if now - added > STALE_S:
                s["claimed"][k] = now
                log("follow-up %d not pushed: %.0f s old" % (n, now - added))
                _save(s)
                continue
            # Under the lock, so a claim lands wholly before or after the push.
            try:
                s["pushed"][k] = {"at": time.time(), "id": _publish(i, cfg), "added": added}
                log("follow-up %d pushed %.1f s after it landed" % (n, time.time() - added))
                _save(s)
            except Exception as e:  # the next tick tries again, until the follow-up is stale
                log("follow-up %d not pushed: %s: %s" % (n, type(e).__name__, e))


def watch(items_fn):
    """Runs for good on its own thread: items_fn gives the follow-ups as followups.json holds them."""
    seen: dict = {}
    missing = False
    tick = threading.Event()
    while True:
        try:
            cfg = read_json(CONFIG)
            if cfg.get("topic") and cfg.get("token"):
                missing = False
                _tick(items_fn(), seen, cfg)
            elif not missing:
                missing = True
                log("no %s: follow-ups wait for the app to open (deploy/ntfy/setup.sh sets it up)" % CONFIG)
        except Exception as e:
            log("push watch: %s: %s" % (type(e).__name__, e))
        tick.wait(TICK_S)


def start(items_fn):
    threading.Thread(target=watch, args=(items_fn,), daemon=True, name="follow-up pushes").start()
