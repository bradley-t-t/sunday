#!/usr/bin/env python3
"""The truck: remote start and stop, lock, unlock, horn and a status read, through the
Uconnect cloud the Ram app uses (py-uconnect, github.com/hass-uconnect/py-uconnect).

    truck.py status | start | stop | lock | unlock | horn | where

Prints one JSON object, {"ok": bool, "say": "<one spoken sentence>"}, and nothing else, so
car_gateway.py (and Claude, for a truck request it hears) can speak it whatever happened.

The login is the Ram/Mopar (Uconnect) account's, kept in CryptoFort like every other
secret on this Pi and read through ~/bin/with-credential.py, so it reaches this process's
environment and nowhere else (no file, command line or log):

    uconnect-email     -> UCONNECT_EMAIL      the Ram app sign-in
    uconnect-password  -> UCONNECT_PASSWORD
    uconnect-pin       -> UCONNECT_PIN        the remote-command PIN set in the Ram app

Run plainly, it re-runs itself under with-credential.py and this folder's venv (where
py-uconnect lives). UCONNECT_BRAND (default RAM_US, any name in py_uconnect.BRANDS) and
UCONNECT_VIN (when the account has more than one vehicle) may be set in the environment.

Remote commands need an active Ram Connect (Uconnect Remote) subscription on the truck.

Uconnect's remote-status snapshot (running, locked) can sit stale for days, even after a
command the truck confirmed, and this Ram does not support a live refresh (VF or
DEEPREFRESH). Status therefore also uses confirmed remote commands (ours, and ones in
Uconnect notifications, including the official app) and the drive-briefing arm/play
times, and only states running or locked when that evidence is still current. It always
names the source.
"""
import asyncio
import datetime
import json
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
VENV_PYTHON = HERE / "venv" / "bin" / "python"
WITH_CREDENTIAL = Path(os.environ.get("SUNDAY_WITH_CREDENTIAL", str(Path.home() / "bin" / "with-credential.py")))
CREDENTIALS = {"uconnect-email": "UCONNECT_EMAIL", "uconnect-password": "UCONNECT_PASSWORD",
               "uconnect-pin": "UCONNECT_PIN"}
WRAPPED = "SUNDAY_TRUCK_WRAPPED"
STATE = Path(os.environ.get("SUNDAY_CAR_STATE", str(HERE / "state")))
EVENTS_FILE = Path(os.environ.get("SUNDAY_TRUCK_EVENTS", str(STATE / "truck-events.json")))
BRIEFING_FILE = Path(os.environ.get("SUNDAY_BRIEFING_STATE", str(STATE / "briefing.json")))
STATUS_FILE = Path(os.environ.get("SUNDAY_TRUCK_STATUS", str(STATE / "truck-status.json")))
CT = ZoneInfo("America/Chicago")
# The truck usually confirms in 10 to 40 seconds. The phone gives up after about a minute,
# so past this the command is reported as sent rather than waited on.
CONFIRM_S = float(os.environ.get("SUNDAY_TRUCK_CONFIRM_S", "35"))
# A Uconnect reading older than this is not spoken as current.
FRESH_HOURS = 2
# A confirmed Ram remote start runs for a 15-minute cycle, then shuts off unless the
# driver takes over.
REMOTE_START_S = 15 * 60
# A confirmed lock or unlock is treated as current for this long, if nothing later
# (the other command, or getting in the truck) could have changed it.
COMMAND_FRESH_S = 15 * 60
# A briefing play (Driving Focus) this recent means he is still driving, so it is running.
DRIVE_RECENT_S = 5 * 60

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
    """Run again with the vault's login in the environment and the venv's python, once."""
    if os.environ.get(WRAPPED) or not WITH_CREDENTIAL.is_file():
        return
    os.environ[WRAPPED] = "1"
    python = str(VENV_PYTHON if VENV_PYTHON.is_file() else sys.executable)
    pairs = ["%s=%s" % kv for kv in CREDENTIALS.items()]
    os.execv(sys.executable, [sys.executable, str(WITH_CREDENTIAL)] + pairs + ["--", python, str(Path(__file__).resolve())] + argv)


def miles(value, unit):
    """A distance said in miles: the NAFTA API reports kilometers even on a US truck."""
    return float(value) * (0.621371 if str(unit or "").lower() in ("km", "kilometers") else 1)


def psi(value, unit):
    return float(value) * (0.145038 if str(unit or "").lower() == "kpa" else 1)


LOW_PSI = 28    # its own pressure warning flags are set on every tyre at a normal 32 psi, so they are not used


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
    clock = local.strftime("%I:%M %p").lstrip("0")
    if local.date() == today:
        return "at %s" % clock
    if local.date() == today - datetime.timedelta(days=1):
        return "yesterday at %s" % clock
    return "on %s at %s" % (local.strftime("%A"), clock)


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
    try:
        data = json.loads(EVENTS_FILE.read_text())
        return data.get("events") or []
    except (OSError, ValueError, TypeError):
        return []


def record_event(action, ok, at=None, source="sunday"):
    """Remember a command we sent, so later status can use it."""
    if action not in ("start", "stop", "lock", "unlock"):
        return
    ev = {"action": action, "ok": bool(ok), "at": (at or time.time()), "source": source}
    events = load_local_events()
    events.append(ev)
    events = events[-100:]
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        tmp = EVENTS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"events": events}))
        tmp.replace(EVENTS_FILE)
    except OSError:
        pass


def remember_status(out, at=None):
    """Keep the last status read, so the phone's widgets can show it without asking the truck."""
    if not out.get("ok"):
        return
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        tmp = STATUS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(dict(out, at=(at or time.time()))))
        tmp.replace(STATUS_FILE)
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
    try:
        st = json.loads(BRIEFING_FILE.read_text())
    except (OSError, ValueError, TypeError):
        st = {}
    def ts(key):
        try:
            v = float(st.get(key) or 0)
        except (TypeError, ValueError):
            return None
        return v if v > 0 else None
    return {"armed_at": ts("armed_at"), "gathered_at": ts("gathered_at"), "last": ts("last")}


def merge_events(*groups):
    """Dedupe the same command from us and from notifications (within 30 seconds)."""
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


def infer_state(v, events, briefing, now=None):
    """Running and locked, only when the evidence is still current. Always includes a source."""
    now = _now(now)
    now_ts = now.timestamp()
    status_fresh = is_fresh(getattr(v, "timestamp_status", None), now)
    info_fresh = is_fresh(getattr(v, "timestamp_info", None), now)
    drive_at = (briefing or {}).get("last")
    entered_at = later_ts(drive_at, (briefing or {}).get("armed_at"), (briefing or {}).get("gathered_at"))
    last_start = last_success(events, "start")
    last_stop = last_success(events, "stop")
    last_lock = last_success(events, "lock")
    last_unlock = last_success(events, "unlock")

    ignition_on = None
    ignition_src = None
    locked = None
    lock_src = None
    notes = []  # older facts, spoken only if we cannot state current values

    if status_fresh:
        if v.ignition_on is not None:
            ignition_on = v.ignition_on
            ignition_src = "the truck's report %s" % speak_time(v.timestamp_status, now)
        known = _doors(v)
        if known:
            locked = all(known)
            lock_src = "the truck's report %s" % speak_time(v.timestamp_status, now)
    else:
        start_at = last_start["at"] if last_start else None
        stop_at = last_stop["at"] if last_stop else None
        if start_at and (not stop_at or start_at > stop_at):
            if entered_at and entered_at > start_at:
                if now_ts - entered_at <= DRIVE_RECENT_S:
                    ignition_on = True
                    ignition_src = "you were driving %s" % speak_time(entered_at, now)
                else:
                    notes.append("You were driving %s." % speak_time(entered_at, now))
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
            if now_ts - entered_at <= DRIVE_RECENT_S:
                ignition_on = True
                ignition_src = "you were driving %s" % speak_time(entered_at, now)
            else:
                notes.append("You were driving %s." % speak_time(entered_at, now))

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


def status_line(v, inferred=None, now=None):
    """What a status read sounds like. Stale values are never spoken as current."""
    now = _now(now)
    inferred = inferred or infer_state(v, [], load_briefing_times(), now)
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


def status_fields(v, inferred=None, now=None):
    """Structured fields for the briefing. Stale or superseded readings are omitted."""
    now = _now(now)
    inferred = inferred or infer_state(v, [], load_briefing_times(), now)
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


async def fetch_notifications(client, vin):
    try:
        raw = await client.api.get_vehicle_notifications(vin)
    except Exception:
        return []
    return parse_notifications(raw)


async def command_verdict(client, vin, cid, action, tries=4, gap=2):
    """True/False from every result Uconnect posted for this command, or None if none yet.
    A success anywhere wins; a start refused because the ignition is on counts as running."""
    seen = None
    for i in range(tries):
        try:
            raw = await client.api.get_vehicle_notifications(vin)
        except Exception:
            raw = {}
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
                # Where Ram's service last saw it parked. A read of the cloud, never a command
                # to the truck (this Ram refuses the live location refresh, VF, anyway).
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
                # Uconnect can post two results for one command: a remote start shows
                # START_SUCCESS and then, a second later, FAILED_IGNITION_ON for the same
                # command (the engine is already on because it just started). The newest
                # one is the failure, so the library reports a refusal for a truck that is
                # running. Any success for this command wins; a start refused only because
                # the ignition is already on means the truck is running.
                verdict = await command_verdict(client, vin, cid, action)
                if verdict is not None:
                    ok = verdict
            if ok is None:
                record_event(action, False)
                return {"ok": True, "confirmed": False, "say": "Sent. The truck hasn't confirmed yet."}
            record_event(action, ok)
            return {"ok": ok, "confirmed": ok is True, "say": done if ok else "The truck refused %s." % doing}
    except PinAuthenticationError:
        return {"ok": False, "say": "The Ram app PIN I have is wrong."}
    except AuthenticationError:
        return {"ok": False, "say": "The Ram account sign-in failed."}
    except UconnectError as e:
        return {"ok": False, "say": "The Ram service didn't answer.", "error": type(e).__name__}


def _dummy(**kw):
    now = kw.pop("now", datetime.datetime(2026, 11, 11, 20, 15, tzinfo=datetime.timezone.utc))
    # 20:15 UTC is 2:15 PM CT; tests pass an explicit now in CT when they care.
    base = dict(
        ignition_on=False,
        door_driver_locked=False,
        door_passenger_locked=False,
        door_rear_left_locked=False,
        door_rear_right_locked=False,
        distance_to_empty=465,
        distance_to_empty_unit="km",
        range_gas=None,
        range_gas_unit=None,
        wheel_front_left_pressure=33.3,
        wheel_front_left_pressure_unit="psi",
        wheel_front_right_pressure=33.3,
        wheel_front_right_pressure_unit="psi",
        wheel_rear_left_pressure=32.2,
        wheel_rear_left_pressure_unit="psi",
        wheel_rear_right_pressure=32.2,
        wheel_rear_right_pressure_unit="psi",
        timestamp_status=now - datetime.timedelta(hours=47),
        timestamp_info=now - datetime.timedelta(hours=1.6),
    )
    base.update(kw)
    return type("V", (), base)(), now


def _ev(action, at, ok=True, source="uconnect"):
    return {"action": action, "ok": ok, "at": _aware(at).timestamp(), "source": source}


def selftest():
    # Tonight's real shape: stale Uconnect, lock+start at 6:17 PM, info at 6:25, driving at 7:07, now 8:15.
    now = datetime.datetime(2026, 11, 11, 20, 15, tzinfo=CT)
    lock_at = datetime.datetime(2026, 11, 11, 18, 17, 17, tzinfo=CT)
    start_at = datetime.datetime(2026, 11, 11, 18, 17, 10, tzinfo=CT)
    info_at = datetime.datetime(2026, 11, 11, 18, 25, 31, tzinfo=CT)
    drive_at = datetime.datetime(2026, 11, 11, 19, 6, 59, tzinfo=CT)
    v, _ = _dummy(now=now, timestamp_status=now - datetime.timedelta(hours=47), timestamp_info=info_at)
    events = [_ev("start", start_at), _ev("lock", lock_at)]
    briefing = {"last": drive_at.timestamp(), "gathered_at": drive_at.timestamp() - 2, "armed_at": None}
    inferred = infer_state(v, events, briefing, now)
    say = status_line(v, inferred, now)
    fields = status_fields(v, inferred, now)
    assert inferred["ignition_on"] is None and inferred["locked"] is None, inferred
    assert "couldn't get a current reading" in say.lower(), say
    assert "7:06 PM" in say and "6:17 PM" in say, say
    assert "before you got in" in say or "before you started driving" in say, say
    assert "About 290 miles of range, from a report at 6:25 PM, before you started driving." in say, say
    assert "The truck is " not in say, say
    assert fields["ignition_on"] is None and fields["locked"] is None, fields
    assert fields["range_miles"] is None and fields["fresh_info"] is False, fields

    # Fresh Uconnect report is used as current, with its source.
    fresh = now - datetime.timedelta(minutes=20)
    v, _ = _dummy(now=now, ignition_on=True,
                  door_driver_locked=True, door_passenger_locked=True,
                  door_rear_left_locked=True, door_rear_right_locked=True,
                  timestamp_status=fresh, timestamp_info=fresh)
    inferred = infer_state(v, [], {}, now)
    say = status_line(v, inferred, now)
    assert say.startswith("The truck is running and locked."), say
    assert "truck's report" in say and "7:55 PM" in say, say
    assert infer_state(v, [], {}, now)["ignition_on"] is True

    # Recent confirmed remote start, no later drive: running, from that start.
    start = now - datetime.timedelta(minutes=5)
    v, _ = _dummy(now=now, timestamp_status=now - datetime.timedelta(hours=47),
                  timestamp_info=now - datetime.timedelta(minutes=5))
    inferred = infer_state(v, [_ev("start", start)], {}, now)
    say = status_line(v, inferred, now)
    assert inferred["ignition_on"] is True and "remote start" in (inferred["ignition_source"] or ""), inferred
    assert "The truck is running." in say and "remote start" in say, say

    # Remote start 20 minutes ago, no drive: do not call it running.
    start = now - datetime.timedelta(minutes=20)
    inferred = infer_state(v, [_ev("start", start)], {}, now)
    say = status_line(v, inferred, now)
    assert inferred["ignition_on"] is None, inferred
    assert "15 minutes" in say and "couldn't get a current reading" in say.lower(), say

    # Recent confirmed lock, no later entry: locked, from that lock.
    lock = now - datetime.timedelta(minutes=4)
    inferred = infer_state(v, [_ev("lock", lock)], {}, now)
    say = status_line(v, inferred, now)
    assert inferred["locked"] is True, inferred
    assert "The truck is" in say and "locked" in say and "remote lock" in say, say

    # Recent drive without a later command: running, from driving.
    drive = now - datetime.timedelta(minutes=2)
    inferred = infer_state(v, [], {"last": drive.timestamp()}, now)
    say = status_line(v, inferred, now)
    assert inferred["ignition_on"] is True, inferred
    assert "The truck is running." in say and "you were driving" in say, say

    # Notifications parser
    raw = {"notifications": {"items": [
        {"eventName": "RDL", "timestamp": int(lock_at.timestamp() * 1000),
         "notification": {"data": {"status": "SUCCESS"}}},
        {"eventName": "VHSG", "timestamp": int(lock_at.timestamp() * 1000),
         "notification": {"data": {"notificationId": "S68_VI_TIRE_STATUS_VERY_LOW"}}},
        {"eventName": "REOFF", "timestamp": int(start_at.timestamp() * 1000),
         "notification": {"data": {"status": "FAIL"}}},
    ]}}
    parsed = parse_notifications(raw)
    assert [p["action"] for p in parsed] == ["lock", "stop"]
    assert parsed[0]["ok"] is True and parsed[1]["ok"] is False

    print("ok")
    return 0


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "--selftest":
        return selftest()
    if action not in ACTIONS and action not in ("status", "where"):
        print(json.dumps({"ok": False, "say": "I don't know that truck command."}))
        return 2
    if not configured():
        wrap(sys.argv[1:])
        print(json.dumps({"ok": False, "say": "The truck isn't connected yet."}))
        return 1
    try:
        out = asyncio.run(run(action))
    except Exception as e:  # anything else still has to come back as a sentence
        out = {"ok": False, "say": "Something went wrong reaching the truck.", "error": type(e).__name__}
    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
