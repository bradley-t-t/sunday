#!/usr/bin/env python3
"""The spoken briefing on getting in the truck, built with no model. CarPlay only arms it, since it often
connects during a remote start; Driving Focus plays it within ARM_WINDOW_S. Usage: [--force]."""
import datetime
import struct
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from services.briefings.BriefingSourceService import gather
from utils.briefings.BriefingTextUtility import compose
from constants.cars.CarConfig import BRIEFING_FILE
from services.files.CarFileService import log, read_json, write_json

DEBOUNCE_FILE = BRIEFING_FILE

DEBOUNCE_S = 30 * 60
ARM_WINDOW_S = 20 * 60
_state_lock = threading.Lock()      # over each read of DEBOUNCE_FILE and its write: an arm and a play can overlap


def _load_state():
    return read_json(DEBOUNCE_FILE)


def _save_state(payload):
    write_json(DEBOUNCE_FILE, payload)


def _stamp(st, key):
    """The time kept under key in the state, 0.0 when there is none."""
    try:
        return float(st.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def last_briefing():
    return _stamp(_load_state(), "last")


def mark_briefing(at=None):
    """Record a briefing that was actually spoken, and consume the arm."""
    with _state_lock:
        st = _load_state()
        st["last"] = float(at if at is not None else time.time())
        st["armed_at"] = 0
        _save_state(st)


def debounced(now=None, force=False):
    if force:
        return False
    now = time.time() if now is None else now
    return now - last_briefing() < DEBOUNCE_S


def is_armed(now=None, force=False):
    if force:
        return True
    now = time.time() if now is None else now
    at = _stamp(_load_state(), "armed_at")
    return at > 0 and (now - at) < ARM_WINDOW_S


def arm_briefing(now=None):
    """CarPlay just connected: remember that, and gather the words so play is quick."""
    at = time.time()
    with _state_lock:
        st = _load_state()
        st["armed_at"] = at        # past gathered_at until the words are gathered
        _save_state(st)
    now = now or datetime.datetime.now()
    said = ""
    try:
        said = compose(now=now, **gather(now))
    except Exception:
        log("briefing: not gathered when armed\n%s" % traceback.format_exc())
    with _state_lock:
        st = _load_state()
        st["said"] = said
        if st.get("armed_at") == at:       # not played while the words were gathered
            st["gathered_at"] = time.time()
        _save_state(st)
    return {"ok": True, "said": said, "skipped": "", "armed": True}


def silent_wav(ms=200, rate=24000):
    """A short silent WAV so the shortcut has something to play on a skip."""
    n = max(1, int(rate * ms / 1000))
    data = b"\x00\x00" * n
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(data))
    return hdr + data


def build_briefing(force=False, now=None):
    """{said, skipped} for the gateway. skipped is 'debounce', 'not-armed', or ''."""
    if debounced(force=force):
        return {"said": "", "skipped": "debounce"}
    if not is_armed(force=force):
        return {"said": "", "skipped": "not-armed"}
    now = now or datetime.datetime.now()
    st = _load_state()
    gathered_at = _stamp(st, "gathered_at")
    cached = (st.get("said") or "").strip()
    if cached and gathered_at >= _stamp(st, "armed_at") and (time.time() - gathered_at) < ARM_WINDOW_S:
        return {"said": cached, "skipped": ""}
    parts = gather(now)
    said = compose(now=now, **parts)
    return {"said": said, "skipped": ""}


if __name__ == "__main__":
    print(build_briefing(force="--force" in sys.argv).get("said", ""))
