#!/usr/bin/env python3
"""Truck commands through the Uconnect cloud: status|start|stop|lock|unlock|horn|where. Always prints one
JSON object with a spoken "say". Uconnect's status can be days stale, so status also weighs recent confirmed commands."""
import asyncio
import datetime
import json
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from utils.cars.CarUtility import (BRIEFING_FILE, CT, DRIVE_RECENT_S, HERE, HOME, REMOTE_START_S, TRUCK_EVENTS, TRUCK_STATUS,
                    clock, read_json, write_json)

VENV_PYTHON = HERE / "venv" / "bin" / "python"
WITH_CREDENTIAL = HOME / "bin" / "with-credential.py"
CREDENTIALS = {"uconnect-email": "UCONNECT_EMAIL", "uconnect-password": "UCONNECT_PASSWORD",
               "uconnect-pin": "UCONNECT_PIN"}
WRAPPED = "SUNDAY_TRUCK_WRAPPED"
RELOGGED = "SUNDAY_TRUCK_RELOGGED"
# The truck usually confirms in 10 to 40 seconds and the phone gives up after about a minute, so
# past this a command is reported as sent rather than waited on. CarRoutine.py sets it per command.
CONFIRM_S = float(os.environ.get("SUNDAY_TRUCK_CONFIRM_S", "35"))
FRESH_HOURS = 2             # a Uconnect reading older than this is not spoken as current
COMMAND_FRESH_S = 15 * 60   # a confirmed lock, unlock or stop stays current this long, unless the owner got in since
LOW_PSI = 28                # Uconnect's own low-pressure flags are set on every tire at a normal 32 psi

ACTIONS = {
    "start": ("COMMAND_ENGINE_ON", "The truck's started.", "starting the truck"),
    "stop": ("COMMAND_ENGINE_OFF", "The truck's off.", "turning the truck off"),
    "lock": ("COMMAND_DOORS_LOCK", "The truck's locked.", "locking the truck"),
    "unlock": ("COMMAND_DOORS_UNLOCK", "The truck's unlocked.", "unlocking the truck"),
    "horn": ("COMMAND_LIGHTS_HORN", "Horn and lights, done.", "honking the horn"),
}
NOTIF_ACTION = {"REON": "start", "REOFF": "stop", "RDL": "lock", "RDU": "unlock"}


def configured():
    return all(os.environ.get(v) for v in CREDENTIALS.values())


def wrap(argv):
    """Run again under the venv's python, reading the login from the vault on the way only when this
    process was not started with one. Returns when both are already right, so a caller that holds the
    login in its own environment -- the car gateway does -- spends nothing on the vault per command.
    Reading all three credentials costs 1.3-2.1s on the Pi, most of a 3-second spoken answer."""
    if os.environ.get(WRAPPED):
        return
    python = str(VENV_PYTHON if VENV_PYTHON.is_file() else sys.executable)
    want_login = not configured() and WITH_CREDENTIAL.is_file()
    if not want_login and python == sys.executable:
        return
    os.environ[WRAPPED] = "1"
    again = [python, str(Path(__file__).resolve())] + argv
    if not want_login:
        os.execv(python, again)
    pairs = ["%s=%s" % kv for kv in CREDENTIALS.items()]
    os.execv(sys.executable, [sys.executable, str(WITH_CREDENTIAL)] + pairs + ["--"] + again)


def relogin(argv):
    """Run again with the login read from the vault, for one Uconnect refused. A login given in the
    environment by a long-running caller can have been rotated since that caller started, which the
    per-command vault read used to hide; this gets the current one. Once per command, never a loop."""
    if os.environ.get(RELOGGED) or not WITH_CREDENTIAL.is_file():
        return
    os.environ[RELOGGED] = "1"
    os.environ[WRAPPED] = "1"
    pairs = ["%s=%s" % kv for kv in CREDENTIALS.items()]
    os.execv(sys.executable, [sys.executable, str(WITH_CREDENTIAL)] + pairs
             + ["--", sys.executable, str(Path(__file__).resolve())] + argv)


def miles(value, unit):
    """A distance said in miles: the NAFTA API reports kilometers even on a US truck."""
    return float(value) * (0.621371 if str(unit or "").lower() in ("km", "kilometers") else 1)


def psi(value, unit):
    return float(value) * (0.145038 if str(unit or "").lower() == "kpa" else 1)


def _now(now=None):
    return now or datetime.datetime.now(datetime.timezone.utc)


def _aware(dt):
    if dt is None:
        return None
    if isinstance(dt, (int, float)):
        if dt > 1e12:
            dt = dt / 1000.0
        return datetime.datetime.fromtimestamp(dt, datetime.timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def age_hours(stamp, now=None):
    stamp = _aware(stamp)
    if stamp is None:
        return None
    return (_now(now) - stamp).total_seconds() / 3600


def age_phrase(hours):
    if hours < 36:
        return "about %d hours" % round(hours)
    return "about %d days" % round(hours / 24)


def is_fresh(stamp, now=None):
    hours = age_hours(stamp, now)
    return hours is not None and hours < FRESH_HOURS


def speak_time(stamp, now=None):
    """A short clock time in CT, e.g. 'at 6:17 PM' or 'yesterday at 8:49 PM'."""
    stamp = _aware(stamp)
    now = _now(now)
    if stamp is None:
        return None
    local = stamp.astimezone(CT)
    today = now.astimezone(CT).date()
    at = clock(stamp.timestamp(), CT)
    if local.date() == today:
        return "at %s" % at
    if local.date() == today - datetime.timedelta(days=1):
        return "yesterday at %s" % at
    return "on %s at %s" % (local.strftime("%A"), at)


def _doors(v):
    doors = [v.door_driver_locked, v.door_passenger_locked, v.door_rear_left_locked, v.door_rear_right_locked]
    return [d for d in doors if d is not None]


def _range_miles(v):
    rng = v.distance_to_empty if v.distance_to_empty is not None else v.range_gas
    if rng is None:
        return None
    unit = v.distance_to_empty_unit if v.distance_to_empty is not None else v.range_gas_unit
    return miles(rng, unit)


def _low_tires(v):
    low = []
    for w in ("front_left", "front_right", "rear_left", "rear_right"):
        value = getattr(v, "wheel_%s_pressure" % w, None)
        if value is not None and psi(value, getattr(v, "wheel_%s_pressure_unit" % w, None)) < LOW_PSI:
            low.append(w.replace("_", " "))
    return low


def load_local_events():
    return read_json(TRUCK_EVENTS).get("events") or []


def record_event(action, ok, at=None, source="sunday"):
    """Remember a command sent from here, so later status can use it."""
    if action not in ("start", "stop", "lock", "unlock"):
        return
    ev = {"action": action, "ok": bool(ok), "at": (at or time.time()), "source": source}
    try:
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
        at = _aware(ts)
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
    return {"armed_at": ts("armed_at"), "gathered_at": ts("gathered_at"), "last": ts("last")}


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


def last_success(events, action):
    found = None
    for e in events or []:
        if e.get("action") == action and e.get("ok"):
            found = e
    return found


def later_ts(*vals):
    vals = [v for v in vals if v]
    return max(vals) if vals else None


def infer_ignition(events, entered_at, now, notes):
    """(running, its source) from past commands and when the owner got in, adding what's too old to `notes`."""
    now_ts = now.timestamp()
    last_start = last_success(events, "start")
    last_stop = last_success(events, "stop")
    ignition_on = None
    ignition_src = None

    def driving():
        """(running, its source) from when the owner got in, noted instead once that isn't recent."""
        if now_ts - entered_at <= DRIVE_RECENT_S:
            return True, "you were driving %s" % speak_time(entered_at, now)
        notes.append("You were driving %s." % speak_time(entered_at, now))
        return None, None

    start_at = last_start["at"] if last_start else None
    stop_at = last_stop["at"] if last_stop else None
    if start_at and (not stop_at or start_at > stop_at):
        if entered_at and entered_at > start_at:
            ignition_on, ignition_src = driving()
        elif now_ts - start_at <= REMOTE_START_S:
            ignition_on = True
            ignition_src = "a remote start the truck confirmed %s" % speak_time(start_at, now)
        else:
            notes.append("A remote start the truck confirmed %s would have shut off after about 15 minutes." %
                         speak_time(start_at, now))
    elif stop_at and (not start_at or stop_at > start_at) and (not entered_at or stop_at >= entered_at):
        if now_ts - stop_at <= COMMAND_FRESH_S:
            ignition_on = False
            ignition_src = "a stop the truck confirmed %s" % speak_time(stop_at, now)
        else:
            notes.append("The last remote stop the truck confirmed was %s." % speak_time(stop_at, now))
    elif entered_at:
        ignition_on, ignition_src = driving()
    return ignition_on, ignition_src


def infer_lock(events, entered_at, now, notes):
    """(locked, its source) from past commands, adding what's too old to `notes`."""
    now_ts = now.timestamp()
    last_lock = last_success(events, "lock")
    last_unlock = last_success(events, "unlock")
    locked = None
    lock_src = None

    door = None
    for ev in (last_lock, last_unlock):
        if ev and (door is None or ev["at"] > door["at"]):
            door = ev
    if door:
        door_after_enter = not entered_at or door["at"] >= entered_at
        if door_after_enter and now_ts - door["at"] <= COMMAND_FRESH_S:
            locked = door["action"] == "lock"
            lock_src = "a remote %s the truck confirmed %s" % (door["action"], speak_time(door["at"], now))
        elif door_after_enter:
            notes.append("The last remote %s the truck confirmed was %s." % (
                door["action"], speak_time(door["at"], now)))
        else:
            notes.append("The last remote %s the truck confirmed was %s, before you got in." % (
                door["action"], speak_time(door["at"], now)))
    return locked, lock_src


def infer_state(v, events, briefing, now=None):
    """Running and locked, only when the evidence is still current. Always includes a source."""
    now = _now(now)
    status_fresh = is_fresh(getattr(v, "timestamp_status", None), now)
    info_fresh = is_fresh(getattr(v, "timestamp_info", None), now)
    drive_at = (briefing or {}).get("last")
    entered_at = later_ts(drive_at, (briefing or {}).get("armed_at"), (briefing or {}).get("gathered_at"))

    ignition_on = None
    ignition_src = None
    locked = None
    lock_src = None
    notes = []  # older facts, spoken only when no current value can be stated

    if status_fresh:
        if v.ignition_on is not None:
            ignition_on = v.ignition_on
            ignition_src = "the truck's report %s" % speak_time(v.timestamp_status, now)
        known = _doors(v)
        if known:
            locked = all(known)
            lock_src = "the truck's report %s" % speak_time(v.timestamp_status, now)
    else:
        ignition_on, ignition_src = infer_ignition(events, entered_at, now, notes)
        locked, lock_src = infer_lock(events, entered_at, now, notes)

    drove_after_info = False
    info_at = _aware(getattr(v, "timestamp_info", None))
    if entered_at and info_at and entered_at > info_at.timestamp():
        drove_after_info = True
    info_current = info_fresh and not drove_after_info

    return {
        "ignition_on": ignition_on,
        "locked": locked,
        "ignition_source": ignition_src,
        "lock_source": lock_src,
        "notes": notes,
        "info_current": info_current,
        "drove_after_info": drove_after_info,
        "status_fresh": status_fresh,
        "info_fresh": info_fresh,
        "entered_at": entered_at,
    }


def status_line(v, inferred, now=None):
    """What a status read sounds like. Stale values are never spoken as current."""
    now = _now(now)
    bits = []
    ign, locked = inferred.get("ignition_on"), inferred.get("locked")
    if ign is not None or locked is not None:
        parts = []
        if ign is not None:
            parts.append("running" if ign else "off")
        if locked is not None:
            parts.append("locked" if locked else "not locked")
        line = "The truck is " + " and ".join(parts) + "."
        srcs = [s for s in (inferred.get("ignition_source"), inferred.get("lock_source")) if s]
        # If both facts share one source, say it once.
        if srcs and len(set(srcs)) == 1:
            line += " That's from %s." % srcs[0]
        elif srcs:
            if inferred.get("ignition_source") and ign is not None:
                line += " Running is from %s." % inferred["ignition_source"] if ign else " That it's off is from %s." % inferred["ignition_source"]
            if inferred.get("lock_source") and locked is not None:
                line += " The lock is from %s." % inferred["lock_source"]
        bits.append(line)
    else:
        bits.append("I couldn't get a current reading of whether the truck is running or locked.")
        bits.extend(inferred.get("notes") or [])
        if not inferred.get("notes"):
            hours = age_hours(getattr(v, "timestamp_status", None), now)
            if hours is not None:
                bits.append("The last report of that was %s ago." % age_phrase(hours))

    if inferred.get("info_current"):
        rng = _range_miles(v)
        if rng is not None:
            bits.append("About %d miles of range." % round(rng, -1))
        low = _low_tires(v)
        if low:
            bits.append("The %s tire%s low." % (" and ".join(low), "s are" if len(low) > 1 else " is"))
    else:
        rng = _range_miles(v)
        if rng is not None and getattr(v, "timestamp_info", None) is not None:
            extra = "About %d miles of range, from a report %s" % (round(rng, -1), speak_time(v.timestamp_info, now))
            if inferred.get("drove_after_info"):
                extra += ", before you started driving"
            extra += "."
            bits.append(extra)
        low = _low_tires(v)
        if low and is_fresh(getattr(v, "timestamp_info", None), now):
            bits.append("The %s tire%s low in that report." % (" and ".join(low), "s are" if len(low) > 1 else " is"))
    return " ".join(bits)


def status_fields(v, inferred, now=None):
    """Structured fields for the briefing and the widgets. Stale or superseded readings are omitted."""
    now = _now(now)
    rng = _range_miles(v)
    info_current = inferred.get("info_current")
    return {
        "ignition_on": inferred.get("ignition_on"),
        "locked": inferred.get("locked"),
        "range_miles": int(round(rng, -1)) if info_current and rng is not None else None,
        "low_tires": _low_tires(v) if info_current else [],
        "hours_old": age_hours(getattr(v, "timestamp_status", None), now),
        "hours_old_info": age_hours(getattr(v, "timestamp_info", None), now),
        "fresh_status": bool(inferred.get("status_fresh")),
        "fresh_info": bool(info_current),
        "ignition_source": inferred.get("ignition_source"),
        "lock_source": inferred.get("lock_source"),
    }


async def request_live(client, vin, v):
    """Ask the truck to upload a fresh report if it supports that, and wait for the stamps."""
    from py_uconnect import command as C
    from py_uconnect.exceptions import CommandTimeoutError
    cmd = None
    for candidate in (C.COMMAND_DEEP_REFRESH, C.COMMAND_REFRESH_LOCATION):
        if v.supports(candidate):
            cmd = candidate
            break
    if cmd is None:
        return v, False
    before_status, before_info = v.timestamp_status, v.timestamp_info
    try:
        ok = await client.command_verify(vin, cmd, timeout=CONFIRM_S)
    except CommandTimeoutError:
        ok = None
    if ok is False:
        vehicles = await client.refresh()
        return vehicles.get(vin) or v, False
    loop = asyncio.get_running_loop()
    deadline = loop.time() + CONFIRM_S
    while True:
        vehicles = await client.refresh()
        nv = vehicles.get(vin)
        if nv is not None:
            v = nv
            if v.timestamp_status != before_status or v.timestamp_info != before_info:
                return v, True
        if loop.time() + 2 >= deadline:
            return v, False
        await asyncio.sleep(2)


async def raw_notifications(client, vin):
    try:
        return await client.api.get_vehicle_notifications(vin)
    except Exception:
        traceback.print_exc()
        return {}


async def fetch_notifications(client, vin):
    return parse_notifications(await raw_notifications(client, vin))


async def command_verdict(client, vin, cid, action, tries=4, gap=2):
    """True/False from every result Uconnect posted for this command, or None if none yet.
    A success anywhere wins; a start refused because the ignition is on counts as running."""
    seen = None
    for i in range(tries):
        raw = await raw_notifications(client, vin)
        block = (raw or {}).get("notifications") if isinstance(raw, dict) else None
        items = (block or {}).get("items") if isinstance(block, dict) else []
        for n in items or []:
            if not isinstance(n, dict) or n.get("correlationId") != cid:
                continue
            data = ((n.get("notification") or {}).get("data") or {})
            status = str(data.get("status") or "").upper()
            response = str(data.get("response") or "").upper()
            if status == "SUCCESS" or response == "SUCCESS":
                return True
            if action == "start" and "IGNITION_ON" in response:
                return True
            if status in ("FAIL", "FAILED", "FAILURE"):
                seen = False
        if i + 1 < tries:
            await asyncio.sleep(gap)
    return seen


async def run(action):
    import py_uconnect
    from py_uconnect import command as C
    from py_uconnect.exceptions import (AuthenticationError, CommandTimeoutError,
                                        PinAuthenticationError, UconnectError)
    s = os.environ
    brand = py_uconnect.BRANDS.get(s.get("UCONNECT_BRAND") or "RAM_US")
    if brand is None:
        return {"ok": False, "say": "The truck's brand setting is wrong."}
    try:
        async with py_uconnect.Client(s["UCONNECT_EMAIL"], s["UCONNECT_PASSWORD"], s["UCONNECT_PIN"], brand) as client:
            vehicles = await client.refresh()
            if not vehicles:
                return {"ok": False, "say": "Your Ram account has no vehicle on it."}
            vin = s.get("UCONNECT_VIN") or next(iter(vehicles))
            v = vehicles.get(vin)
            if v is None:
                return {"ok": False, "say": "The truck's VIN isn't on your Ram account."}
            if action == "where":
                # Where Ram's service last saw it parked: a read of the cloud, never a command.
                loc = v.location
                if not loc or loc.latitude is None or loc.longitude is None:
                    return {"ok": False, "say": "Ram's service doesn't know where the truck is."}
                return {"ok": True, "say": "", "lat": loc.latitude, "lon": loc.longitude,
                        "at": loc.updated.timestamp() if loc.updated else None}
            if action == "status":
                v, _ = await request_live(client, vin, v)
                events = merge_events(load_local_events(), await fetch_notifications(client, vin))
                inferred = infer_state(v, events, load_briefing_times())
                out = {"ok": True, "say": status_line(v, inferred)}
                out.update(status_fields(v, inferred))
                remember_status(out)
                return out
            name, done, doing = ACTIONS[action]
            cmd = getattr(C, name)
            if not v.supports(cmd):
                return {"ok": False, "say": "Your truck's connected service doesn't offer %s." % doing}
            cid = None
            try:
                cid = await client.command(vin, cmd)
                ok = await client.wait_for_operation(vin, cid, timeout=CONFIRM_S)
            except CommandTimeoutError:
                ok = None
            if ok is not True and cid:
                # Uconnect can post START_SUCCESS then FAILED_IGNITION_ON for one start, and the
                # library reports only the newest, so read the verdict from all of them.
                verdict = await command_verdict(client, vin, cid, action)
                if verdict is not None:
                    ok = verdict
            if ok is None:
                record_event(action, False)
                return {"ok": True, "confirmed": False, "say": "Sent. The truck hasn't confirmed yet."}
            record_event(action, ok)
            return {"ok": ok, "confirmed": ok is True, "say": done if ok else "The truck refused %s." % doing}
    except PinAuthenticationError:
        return {"ok": False, "say": "The Ram app PIN I have is wrong.", "refused_login": True}
    except AuthenticationError:
        return {"ok": False, "say": "The Ram account sign-in failed.", "refused_login": True}
    except UconnectError as e:
        return {"ok": False, "say": "The Ram service didn't answer.", "error": type(e).__name__}


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ACTIONS and action not in ("status", "where"):
        print(json.dumps({"ok": False, "say": "I don't know that truck command."}))
        return 2
    wrap(sys.argv[1:])
    if not configured():
        print(json.dumps({"ok": False, "say": "The truck isn't connected yet."}))
        return 1
    try:
        out = asyncio.run(run(action))
    except Exception as e:  # anything else still has to come back as a sentence
        traceback.print_exc()
        out = {"ok": False, "say": "Something went wrong reaching the truck.", "error": type(e).__name__}
    if out.pop("refused_login", False):
        # Only returns when the login already came from the vault, so there is nothing fresher to try.
        relogin(sys.argv[1:])
    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
