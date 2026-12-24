"""What the phone's widgets show, from files on the Pi only."""
import time

from constants.cars.CarConfig import BRIEFING_FILE, DRIVE_RECENT_S, REMOTE_START_S, STATE, TRUCK_EVENTS, TRUCK_STATUS
from services.files.CarFileService import read_json


def widget_command(cmd, brief, now=None):
    """The last command for the widgets. A remote start counts as running only for its 15-minute cycle
    or while driven; after that the widget shows "off" at the time it shut off."""
    if not cmd or cmd.get("action") != "start" or not cmd.get("ok") or not cmd.get("at"):
        return cmd
    now = time.time() if now is None else now
    start_at = float(cmd["at"])
    drive_at = max(float((brief or {}).get(k) or 0) for k in ("last", "armed_at", "gathered_at"))
    if drive_at > start_at and now - drive_at <= DRIVE_RECENT_S:
        return cmd
    if now - start_at <= REMOTE_START_S:
        return cmd
    off_at = max(start_at + REMOTE_START_S, drive_at if drive_at > start_at else 0)
    return {"action": "stop", "ok": True, "at": min(off_at, now), "source": "remote-start-ended"}


def cached_status():
    """The widgets' data, from files on the Pi only. It never runs TruckService.py, so it never asks
    Uconnect or wakes the truck."""
    truck = read_json(TRUCK_STATUS)
    events = read_json(TRUCK_EVENTS).get("events") or []
    brief = read_json(BRIEFING_FILE)
    last_cmd = widget_command(events[-1] if events else None, brief)
    keep = ("say", "locked", "ignition_on", "range_miles", "low_tires", "at", "hours_old")
    shown = {k: truck.get(k) for k in keep} if truck else None
    # A read older than a remote start's cycle can't say the engine is on now.
    if shown and shown.get("ignition_on") and time.time() - float(shown.get("at") or 0) > REMOTE_START_S:
        shown["ignition_on"] = None
        shown["say"] = ""
    return {
        "ok": True,
        "at": time.time(),
        "truck": shown,
        "last_command": last_cmd,
        "briefing": {"said": brief.get("said") or "", "at": brief.get("last") or 0} if brief else None,
        "last_answer": read_json(STATE / "last-answer.json") or None,
    }
