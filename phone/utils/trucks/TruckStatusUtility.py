"""What Uconnect's report and the recent commands say of the truck now, in fields and in words."""
import datetime

from constants.cars.CarConfig import CT, DRIVE_RECENT_S, REMOTE_START_S
from utils.clocks.ClockUtility import clock

FRESH_HOURS = 2             # a Uconnect reading older than this is not spoken as current
COMMAND_FRESH_S = 15 * 60   # a confirmed lock, unlock or stop stays current this long, unless the owner got in since
LOW_PSI = 28                # Uconnect's own low-pressure flags are set on every tire at a normal 32 psi


def miles(value, unit):
    """A distance said in miles: the NAFTA API reports kilometers even on a US truck."""
    return float(value) * (0.621371 if str(unit or "").lower() in ("km", "kilometers") else 1)


def psi(value, unit):
    return float(value) * (0.145038 if str(unit or "").lower() == "kpa" else 1)


def _now(now=None):
    return now or datetime.datetime.now(datetime.timezone.utc)


def aware(dt):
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
    stamp = aware(stamp)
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
    stamp = aware(stamp)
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
    info_at = aware(getattr(v, "timestamp_info", None))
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
