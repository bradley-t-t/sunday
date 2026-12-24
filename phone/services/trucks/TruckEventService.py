"""The truck's recent past: commands sent from here, Uconnect's notifications, the briefing's times and the last status read."""
import fcntl
import time

from constants.cars.CarConfig import BRIEFING_FILE, TRUCK_EVENTS, TRUCK_STATUS
from services.files.CarFileService import read_json, write_json
from utils.trucks.TruckStatusUtility import aware

NOTIF_ACTION = {"REON": "start", "REOFF": "stop", "RDL": "lock", "RDU": "unlock"}


def load_local_events():
    return read_json(TRUCK_EVENTS).get("events") or []


def record_event(action, ok, at=None, source="sunday"):
    """Remember a command sent from here, so later status can use it."""
    if action not in ("start", "stop", "lock", "unlock"):
        return
    ev = {"action": action, "ok": bool(ok), "at": (at or time.time()), "source": source}
    try:
        TRUCK_EVENTS.parent.mkdir(parents=True, exist_ok=True)
        with open(TRUCK_EVENTS.with_name("truck-events.lock"), "w") as held:      # each command is a process of its own
            fcntl.flock(held, fcntl.LOCK_EX)
            write_json(TRUCK_EVENTS, {"events": (load_local_events() + [ev])[-100:]})
    except OSError:
        pass


def remember_status(out, at=None):
    """Keep the last status read, so the phone's widgets can show it without asking the truck."""
    if not out.get("ok"):
        return
    try:
        write_json(TRUCK_STATUS, dict(out, at=(at or time.time())))
    except OSError:
        pass


def parse_notifications(raw):
    """Successful remote start/stop/lock/unlock from Uconnect, including the official app."""
    block = (raw or {}).get("notifications") if isinstance(raw, dict) else raw
    items = (block or {}).get("items") if isinstance(block, dict) else (block if isinstance(block, list) else [])
    out = []
    for n in items or []:
        if not isinstance(n, dict):
            continue
        action = NOTIF_ACTION.get(n.get("eventName"))
        if not action:
            continue
        data = ((n.get("notification") or {}).get("data") or {})
        status = (data.get("status") or data.get("response") or "").upper()
        ts = n.get("timestamp")
        at = aware(ts)
        if at is None:
            continue
        out.append({"action": action, "ok": status == "SUCCESS", "at": at.timestamp(), "source": "uconnect"})
    return out


def load_briefing_times():
    """CarPlay arm and Driving Focus play times from the briefing state file."""
    st = read_json(BRIEFING_FILE)

    def ts(key):
        try:
            v = float(st.get(key) or 0)
        except (TypeError, ValueError):
            return None
        return v if v > 0 else None
    armed_at, gathered_at = ts("armed_at"), ts("gathered_at")
    if armed_at and armed_at > (gathered_at or 0):
        armed_at = None         # its briefing is still being gathered, by a read this arm would make stale
    return {"armed_at": armed_at, "gathered_at": gathered_at, "last": ts("last")}


def merge_events(*groups):
    """Dedupe the same command from here and from notifications (within 30 seconds)."""
    evs = []
    for g in groups:
        evs.extend(g or [])
    evs = [e for e in evs if e.get("action") and e.get("at")]
    evs.sort(key=lambda e: e["at"])
    out = []
    for e in evs:
        if out and e["action"] == out[-1]["action"] and abs(e["at"] - out[-1]["at"]) < 30 and e.get("ok") == out[-1].get("ok"):
            continue
        out.append(e)
    return out
