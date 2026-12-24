"""The live picture's numbers and times: reading them safely, saying a moment aloud, and how old a section may
be and still be said as current."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")

# Past this a section is not said as current. The truck has no limit: it is always said with
# the time it last reported, because "it last reported at six" is still worth saying. The watch is
# said the same way, with the time it last synced.
STALE = {"weather": 20 * 60, "calendar": 10 * 60, "mail": 10 * 60, "presence": 5 * 60,
         "sites": 15 * 60, "uptime": 5 * 60}


def _num(v):
    """A number, or None for anything that isn't one (a bool is not a number here)."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v):
    n = _num(v)
    return None if n is None else int(round(n))


def _local(t) -> datetime:
    return datetime.fromtimestamp(float(t), CT)


def _clock(t) -> str:
    return _local(t).strftime("%-I:%M %p")


def _iso(t) -> str:
    return _local(t).isoformat(timespec="seconds")


def _epoch(iso):
    """An ISO 8601 time (with an offset, or Z) as epoch seconds, or None."""
    if not isinstance(iso, str) or not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CT)
    return dt.timestamp()


def _when(t, now) -> str:
    """A past or coming moment the way it is said aloud: "6:25 PM", "6:25 PM yesterday", "Tue 6:25 PM"."""
    d, today = _local(t).date(), _local(now).date()
    clock = _clock(t)
    if d == today:
        return clock
    if d == today - timedelta(days=1):
        return clock + " yesterday"
    if d == today + timedelta(days=1):
        return clock + " tomorrow"
    if abs((d - today).days) < 7:
        return _local(t).strftime("%a ") + clock
    return _local(t).strftime("%b %-d ") + clock


def _fresh(section, kind, now) -> bool:
    """The section exists and was true recently enough to say as current. A clock a little ahead
    (the Mac's against the Pi's) still counts."""
    at = _num((section or {}).get("at")) if isinstance(section, dict) else None
    return at is not None and -120 <= now - at <= STALE[kind]


def _cut(s, n) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"
