"""The time, here and in the places it is asked about: the part of InstantAnswerService.py that tells it."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from utils.answers.InstantAnswerUtility import HOME, WEEKDAYS, _clock

_ASK_TIME = re.compile(r"^(?:what time is it|time is it|what is the time|what time it is|what time do you have|"
                       r"what time have you got|what time you got|(?:do you have|have you got|you got|got) the time|"
                       r"the time|time check|what is the current time|the current time)(?P<rest>(?: .*)?)$")
_NOW = r"(?:right now|now|currently|at the moment|exactly|here|at home)"

# Places whose time is fully known: one zone each, no part of them on another. A state or a
# country spanning several zones is left out, and so is any name two places share.
_PLACES = {
    "tokyo": "Asia/Tokyo", "japan": "Asia/Tokyo", "london": "Europe/London", "england": "Europe/London",
    "paris": "Europe/Paris", "france": "Europe/Paris", "berlin": "Europe/Berlin", "germany": "Europe/Berlin",
    "rome": "Europe/Rome", "italy": "Europe/Rome", "madrid": "Europe/Madrid", "amsterdam": "Europe/Amsterdam",
    "dublin": "Europe/Dublin", "ireland": "Europe/Dublin", "athens": "Europe/Athens", "greece": "Europe/Athens",
    "istanbul": "Europe/Istanbul", "moscow": "Europe/Moscow", "dubai": "Asia/Dubai", "india": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata", "delhi": "Asia/Kolkata", "new delhi": "Asia/Kolkata", "beijing": "Asia/Shanghai",
    "shanghai": "Asia/Shanghai", "china": "Asia/Shanghai", "hong kong": "Asia/Hong_Kong",
    "singapore": "Asia/Singapore", "seoul": "Asia/Seoul", "south korea": "Asia/Seoul", "manila": "Asia/Manila",
    "the philippines": "Asia/Manila", "bangkok": "Asia/Bangkok", "thailand": "Asia/Bangkok",
    "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne", "auckland": "Pacific/Auckland",
    "new zealand": "Pacific/Auckland", "new york": "America/New_York", "new york city": "America/New_York",
    "boston": "America/New_York", "miami": "America/New_York", "atlanta": "America/New_York",
    "philadelphia": "America/New_York", "orlando": "America/New_York", "chicago": "America/Chicago",
    "dallas": "America/Chicago", "austin": "America/Chicago", "san antonio": "America/Chicago",
    "houston": "America/Chicago", "new orleans": "America/Chicago", "nashville": "America/Chicago",
    "denver": "America/Denver", "salt lake city": "America/Denver", "phoenix": "America/Phoenix",
    "los angeles": "America/Los_Angeles", "san francisco": "America/Los_Angeles", "san diego": "America/Los_Angeles",
    "seattle": "America/Los_Angeles", "las vegas": "America/Los_Angeles", "california": "America/Los_Angeles",
    "hawaii": "Pacific/Honolulu", "honolulu": "Pacific/Honolulu", "anchorage": "America/Anchorage",
    "toronto": "America/Toronto", "montreal": "America/Toronto", "vancouver": "America/Vancouver",
    "mexico city": "America/Mexico_City", "sao paulo": "America/Sao_Paulo",
    "buenos aires": "America/Argentina/Buenos_Aires", "cairo": "Africa/Cairo", "egypt": "Africa/Cairo",
    "lagos": "Africa/Lagos", "nairobi": "Africa/Nairobi", "johannesburg": "Africa/Johannesburg",
    "tel aviv": "Asia/Jerusalem", "jerusalem": "Asia/Jerusalem", "israel": "Asia/Jerusalem",
}
# Said after the time: "in Tokyo", "on the East Coast", "Eastern time".
_ZONES_SAID = {
    "eastern time": ("America/New_York", "Eastern time"), "the east coast": ("America/New_York", "on the East Coast"),
    "east coast": ("America/New_York", "on the East Coast"), "central time": ("America/Chicago", "Central time"),
    "mountain time": ("America/Denver", "Mountain time"), "pacific time": ("America/Los_Angeles", "Pacific time"),
    "the west coast": ("America/Los_Angeles", "on the West Coast"),
    "west coast": ("America/Los_Angeles", "on the West Coast"),
}
_PLACE_SAID = {"the philippines": "the Philippines", "new york city": "New York City"}


def _place_time(place: str):
    """(zone name, how the place is said after the time) for a place named after "in", or None."""
    if place in _ZONES_SAID:
        return _ZONES_SAID[place]
    if place in _PLACES:
        return _PLACES[place], "in " + _PLACE_SAID.get(place, " ".join(w.capitalize() for w in place.split()))
    return None


def _time(text: str, now: float, data_dir) -> dict | None:
    m = _ASK_TIME.match(text)
    if not m:
        return None
    rest = re.sub(rf"^(?: {_NOW})+|(?: {_NOW})+$", "", m.group("rest")).strip()
    local = datetime.fromtimestamp(now, HOME)
    if not rest:
        return {"say": f"It's {_clock(local.hour, local.minute)}.", "kind": "time"}
    pm = re.match(r"^(?:in|on) (.+)$", rest)
    where = _place_time(pm.group(1)) if pm else None
    if not where:
        return None
    zone, said = where
    try:
        there = datetime.fromtimestamp(now, ZoneInfo(zone))
    except (ZoneInfoNotFoundError, ValueError, OSError):  # no time zone data for it on this machine: the model can look it up
        return None
    if there.utcoffset() == local.utcoffset():
        return {"say": f"It's {_clock(there.hour, there.minute)} {said}.", "kind": "time"}
    day = f" on {WEEKDAYS[there.weekday()]}" if there.date() != local.date() else ""
    return {"say": f"It's {_clock(there.hour, there.minute, ampm=True)}{day} {said}.", "kind": "time"}
