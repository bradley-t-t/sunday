#!/usr/bin/env python3
"""Answers that need no model: the time, the date, a sum, a conversion, the weather, a timer.

A model's first word takes seconds to arrive, and some questions have exactly one right
answer that the Pi can work out in well under a millisecond: the clock says what time it
is, the calendar says how many days are left until Thanksgiving, arithmetic and the legal
size of a cup say how many tablespoons are in a quarter of one, and live.json (written by
live.py) holds the weather outside. answer() takes what he said and gives back the line to
speak, or None, which leaves the question to the model.

It is conservative on purpose. A wrong instant answer is worse than a slow right one, so
the whole utterance has to be one of these questions, said one of the ways listed below,
with nothing left over: "what time is the meeting", "what's the weather in Paris" and
"add two plus two to my notes" all come back None. The weather is answered only for home,
and only from a reading taken in the last twenty minutes.

Every line is written in words, the way spoken.py would leave it ("It's eight forty-four.",
"About twenty-two point three six."), so the voice reads it exactly as written and the
popup shows what was said. A timer comes back with the seconds and the line to say when it
rings; scheduling it, ringing it and cancelling it belong to the caller.

    python3 instant.py selftest            # the cases below, against a fixed clock and weather
    python3 instant.py say "Sunday, what time is it?"
"""
import json
import logging
import math
import os
import re
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HERE = Path(__file__).resolve().parent
try:
    import spoken
except ImportError:  # imported from another directory
    import importlib.util
    _spec = importlib.util.spec_from_file_location("spoken", str(HERE / "spoken.py"))
    spoken = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(spoken)

log = logging.getLogger("voice")

HOME = ZoneInfo("America/Chicago")
# What he calls home when he names it, beside the town live.json reads the weather for: the
# forecast is the Springfield one, and he asks for "the weather in Houston".
HOME_PLACES = ("houston",)
# A weather reading older than this may no longer be what it is like outside.
FRESH_S = 20 * 60
TIMER_MAX_S = 24 * 3600
# Anything longer than this is not one of these questions; it is not worth parsing.
MAX_CHARS = 160

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = spoken.MONTHS


def _data_dir(data_dir) -> Path:
    return Path(data_dir) if data_dir else Path(os.environ.get("VOICE_DATA", HERE / "data"))


# --- what he said, cleaned -------------------------------------------------------------

# The name and the noises in front of a question, in any order: "Hey Sunday,", "Sunday.",
# "Okay so Sunday", "Sunday Sunday,".
_OPENING = re.compile(r"^(?:(?:hey|hi|hello|okay|ok|yo|so|um+|uh+|er|alright|all right|and|well|sunday|someday|"
                      r"sundae)\b[\s,.!?:]*)+", re.I)
# A polite wrapper around the question itself. What it wraps is still matched whole.
_POLITE = re.compile(r"^(?:(?:can|could|would|will) you(?: please)?(?: tell me| let me know)?|please|do you know|"
                     r"tell me|let me know|i want to know|i would like to know|i'd like to know|quick question|"
                     r"real quick|quickly)\b[\s,]*", re.I)
# The name after a comma at the end ("What time is it, Sunday?"), and the courtesies. The name
# needs the comma: "how many days until Sunday" asks about the day.
_CLOSING = re.compile(r"(?:,\s*(?:sunday|someday|sundae)|[\s,]+(?:please|thanks|thank you|real quick|for me))"
                      r"\s*[.?!]*\s*$", re.I)
_CONTRACTIONS = [
    (r"\bwhat's\b|\bwhats\b", "what is"), (r"\bwhat're\b", "what are"), (r"\bit's\b|\bits\b", "it is"),
    (r"\bhow's\b|\bhows\b", "how is"), (r"\bwhen's\b|\bwhens\b", "when is"), (r"\bthere's\b|\btheres\b", "there is"),
    (r"\bwhat'll\b", "what will"), (r"\bit'll\b", "it will"), (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"),
    (r"\bi'd\b", "i would"), (r"'s\b", "s"), (r"(?<=s)'(?=\s|$)", ""), (r"'", ""),
]
_CONTRACTIONS = [(re.compile(a), b) for a, b in _CONTRACTIONS]


def clean(heard: str) -> str:
    """What he said, as one lowercase sentence of plain words, or "" when it is not one sentence."""
    s = (heard or "").replace("’", "'").replace("‘", "'").replace("—", " ").replace("–", "-")
    s = " ".join(s.split())
    if not s or len(s) > MAX_CHARS:
        return ""
    s = re.sub(r"\b([ap])\.\s?m\.", r"\1m", s, flags=re.I)
    s = re.sub(r"\bst\.\s*(?=patrick)", "saint ", s, flags=re.I)
    s = re.sub(r"\b(fl|oz|lbs?|tsp|tbsp|tbs|qt|gal|ft|yds?|cm|mm|km|kgs?|ml|mg|hrs?|mins?|secs?)\.(?=\s|$)", r"\1", s,
               flags=re.I)
    prev = None
    while prev != s:
        prev = s
        s = _CLOSING.sub("", _POLITE.sub("", _OPENING.sub("", s))).strip()
    s = re.sub(r"[.?!]+$", "", s).strip()
    # A stop left between words means he said two things, and two things are the model's.
    if re.search(r"[?!;]|(?<!\d)\.|\.(?!\d)|(?<!\d):|:(?!\d)", s):
        return ""
    s = s.lower()
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)
    s = s.replace(",", " ")
    s = re.sub(r"°\s*([fc])\b", r" degrees \1", s).replace("°", " degrees ")
    s = re.sub(r"(?<=[a-z])-(?=[a-z])|(?<=\d)-(?=[a-z])|(?<=[a-z])-(?=\d)", " ", s)
    s = s.replace("-", " - ")
    for pattern, said in _CONTRACTIONS:
        s = pattern.sub(said, s)
    return " ".join(s.split())


# --- numbers, heard and said ------------------------------------------------------------

_SMALL = {w: i for i, w in enumerate(spoken.ONES)}
_TENS = {w: 10 * i for i, w in enumerate(spoken.TENS) if w != "_"}
_SCALES = {"thousand": 10 ** 3, "million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12}
_DIGIT = {"zero": 0, "oh": 0, "o": 0, **{spoken.ONES[i]: i for i in range(1, 10)}}
_FIGURE = re.compile(r"^\d+(?:\.\d+)?$")
# first .. thirty-first, as words ("twenty fifth") and as figures ("25th").
_ORDINALS = {spoken.ordinal(n).replace("-", " "): n for n in range(1, 32)}
_ORDINALS.update({f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}": n
                  for n in range(1, 32)})


def _number(toks: list, i: int):
    """A number said or written starting at toks[i] ("a hundred and twenty", "three point one four",
    "1.5 million", "250"): (value as a Fraction, the index after it), or None."""
    n = len(toks)
    total, group = Fraction(0), Fraction(0)
    last, said, cap = None, False, None
    while i < n:
        t = toks[i]
        if _FIGURE.match(t):
            if last is not None:
                break
            group, last, said = Fraction(t), ("decimal" if "." in t else "figure"), True
        elif t in ("a", "an") and last is None and i + 1 < n and (toks[i + 1] == "hundred" or toks[i + 1] in _SCALES):
            group, last = Fraction(1), "a"
        elif t in _SMALL:
            v = _SMALL[t]
            if last in (None, "hundred", "scale", "and"):
                group += v
            elif last == "tens" and 0 < v < 10:
                group += v
            else:
                break
            last, said = ("unit" if v < 10 else "teen"), True
            if v == 0 and last == "unit" and group == 0 and total == 0:
                last = "zero"
        elif t in _TENS:
            if last not in (None, "hundred", "scale", "and"):
                break
            group, last, said = group + _TENS[t], "tens", True
        elif t == "hundred":
            if last not in ("unit", "teen", "tens", "a", "figure") or not 0 < group < 100 or group.denominator != 1:
                break
            group, last, said = group * 100, "hundred", True
        elif t in _SCALES:
            scale = _SCALES[t]
            if last not in ("unit", "teen", "tens", "a", "figure", "decimal", "hundred", "point") or group <= 0:
                break
            if cap is not None and scale >= cap:
                break
            total, group, last, cap, said = total + group * scale, Fraction(0), "scale", scale, True
        elif t == "and":
            if last not in ("hundred", "scale") or i + 1 >= n or not (toks[i + 1] in _SMALL or toks[i + 1] in _TENS):
                break
            last = "and"
        elif t == "point":
            if last not in ("unit", "teen", "tens", "hundred", "figure", "zero") or i + 1 >= n:
                break
            j, digits = i + 1, ""
            while j < n and toks[j] in _DIGIT:
                digits += str(_DIGIT[toks[j]])
                j += 1
            if not digits and j < n and toks[j].isdigit():
                digits, j = toks[j], j + 1
            if not digits:
                break
            group += Fraction(int(digits), 10 ** len(digits))
            last, i = "point", j
            continue
        else:
            break
        i += 1
    if not said or last in ("a", "and"):
        return None
    return total + group, i


def _rounded(x, places: int | None = None, sig: int | None = None):
    """(digits, exact): x rounded half up to `places` decimals, or to `sig` significant figures
    without ever rounding away a whole digit, written as a decimal with its trailing zeros dropped."""
    q = Fraction(x) if isinstance(x, float) else x
    if sig is not None:
        places = 0 if q == 0 else max(0, sig - 1 - math.floor(math.log10(abs(float(q)))))
    scale = 10 ** places
    r = math.floor(abs(q) * scale + Fraction(1, 2))
    exact = Fraction(r, scale) == abs(q)
    digits = str(r).rjust(places + 1, "0")
    whole, frac = (digits[:-places], digits[-places:].rstrip("0")) if places else (digits, "")
    sign = "-" if q < 0 and r else ""
    return sign + whole + ("." + frac if frac else ""), exact


def _said(digits: str) -> str:
    """A decimal in words: -22.36 -> negative twenty-two point three six."""
    sign = "negative " if digits.startswith("-") else ""
    whole, _, frac = digits.lstrip("-").partition(".")
    out = spoken.words(int(whole))
    return sign + out + (" point " + " ".join(spoken.ONES[int(d)] for d in frac) if frac else "")


def _whole(x) -> str:
    """A reading, to the nearest whole number, in digits."""
    return _rounded(Fraction(x).limit_denominator(1000), 0)[0]


def _whole_said(x) -> str:
    """A reading, to the nearest whole number, in words."""
    return _said(_whole(x))


def _clock(h: int, m: int, ampm: bool = False) -> str:
    """A time the way it is said: eight forty-four, seven oh five, ten o'clock, noon, midnight."""
    if m == 0 and h in (0, 12):
        return "midnight" if h == 0 else "noon"
    said = spoken.words(h % 12 or 12)
    if m == 0:
        said += "" if ampm else " o'clock"
    else:
        said += (" oh " if m < 10 else " ") + spoken.words(m)
    if ampm:
        said += " p.m." if h >= 12 else " a.m."
    return said


def _day_said(d: date, today: date) -> str:
    """Thursday, November twelfth; with the year when it is not this one."""
    out = f"{WEEKDAYS[d.weekday()]}, {MONTHS[d.month - 1]} {spoken.ordinal(d.day)}"
    return out + (", " + spoken.year(d.year) if d.year != today.year else "")


# --- the clock ------------------------------------------------------------------------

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


# --- the calendar ---------------------------------------------------------------------

_TODAY = r"(?: (?:today|right now|now|currently|this morning|this afternoon|this evening|tonight))?"
_ASK_DATE = [
    (re.compile(r"^(?:what (?:day|date) is it|what is the date|what is todays date|what is today|what day is today|"
                r"what date is today|what is the day today|what day and date is it|what is the day and date|"
                r"what day it is|what the date is|what todays date is|todays date|the date|what is the day|"
                r"what date it is)" + _TODAY + "$"), "date"),
    (re.compile(r"^(?:what day of the week is it|what day of the week is today|what is the day of the week|"
                r"what weekday is it|what day of the week it is|what weekday is today)" + _TODAY + "$"), "weekday"),
    (re.compile(r"^(?:what month is it|what month is this|what is the month|what month are we in)"
                r"(?: right now| now)?$"), "month"),
    (re.compile(r"^(?:what year is it|what year is this|what is the year|what year are we in)(?: right now| now)?$"),
     "year"),
    (re.compile(r"^(?:what is tomorrow|what day is tomorrow|what is tomorrows date|what is the date tomorrow|"
                r"what date is tomorrow|what will tomorrow be|tomorrow is what day|what day is it tomorrow|"
                r"what day will it be tomorrow|what date is it tomorrow|what will the date be tomorrow)$"), "tomorrow"),
    (re.compile(r"^(?:what was yesterday|what day was yesterday|what was yesterdays date|"
                r"what was the date yesterday|what date was yesterday)$"), "yesterday"),
]


def _nth(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last(year: int, month: int, weekday: int) -> date:
    end = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return end - timedelta(days=(end.weekday() - weekday) % 7)


def _easter(y: int) -> date:
    """Western Easter (the anonymous Gregorian computus)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(y, month, day + 1)


MON, TUE, WED, THU, FRI, SAT, SUN = range(7)
# The days he might count down to, each as the names he might use, how it is said, and its
# date in a given year. US holidays: Thanksgiving is the fourth Thursday of November.
HOLIDAYS = [
    (("christmas", "christmas day", "xmas"), "Christmas", lambda y: date(y, 12, 25)),
    (("christmas eve",), "Christmas Eve", lambda y: date(y, 12, 24)),
    (("new years eve", "new year eve"), "New Year's Eve", lambda y: date(y, 12, 31)),
    (("new years", "new years day", "new year", "the new year", "new year day"), "New Year's Day",
     lambda y: date(y, 1, 1)),
    (("thanksgiving", "thanksgiving day"), "Thanksgiving", lambda y: _nth(y, 11, THU, 4)),
    (("halloween",), "Halloween", lambda y: date(y, 10, 31)),
    (("valentines", "valentines day", "valentine day", "saint valentines day"), "Valentine's Day",
     lambda y: date(y, 2, 14)),
    (("the fourth of july", "fourth of july", "the 4th of july", "4th of july", "july fourth", "july 4th", "july 4",
      "independence day"), "the Fourth of July", lambda y: date(y, 7, 4)),
    (("easter", "easter sunday"), "Easter", _easter),
    (("mothers day",), "Mother's Day", lambda y: _nth(y, 5, SUN, 2)),
    (("fathers day",), "Father's Day", lambda y: _nth(y, 6, SUN, 3)),
    (("memorial day",), "Memorial Day", lambda y: _last(y, 5, MON)),
    (("labor day",), "Labor Day", lambda y: _nth(y, 9, MON, 1)),
    (("martin luther king day", "martin luther king jr day", "martin luther king junior day", "mlk day"),
     "Martin Luther King Day", lambda y: _nth(y, 1, MON, 3)),
    (("presidents day",), "Presidents' Day", lambda y: _nth(y, 2, MON, 3)),
    (("saint patricks day", "st patricks day", "saint patricks", "st patricks"), "Saint Patrick's Day",
     lambda y: date(y, 3, 17)),
    (("veterans day",), "Veterans Day", lambda y: date(y, 11, 11)),
    (("juneteenth",), "Juneteenth", lambda y: date(y, 6, 19)),
]
_HOLIDAY = {name: (said, rule) for names, said, rule in HOLIDAYS for name in names}
_MONTH = {m.lower(): i + 1 for i, m in enumerate(MONTHS)}
_MONTH.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
               "oct": 10, "nov": 11, "dec": 12})
_DAYNUM = dict(_ORDINALS)
_DAYNUM.update({spoken.words(n).replace("-", " "): n for n in range(1, 32)})
_DAYNUM.update({str(n): n for n in range(1, 32)})
_WEEKDAY = {d.lower(): i for i, d in enumerate(WEEKDAYS)}


def _target(what: str):
    """What a countdown or a "what day is" points at: ("holiday", said, rule), ("date", said, rule)
    for a month and day, ("weekday", said, index), or None."""
    if what in _HOLIDAY:
        said, rule = _HOLIDAY[what]
        return "holiday", said, rule
    if what in _WEEKDAY:
        return "weekday", WEEKDAYS[_WEEKDAY[what]], _WEEKDAY[what]
    w = what.split()
    month = day = None
    if len(w) >= 2 and w[0] in _MONTH:                                   # december twenty fifth
        month, rest = _MONTH[w[0]], " ".join(w[1:]).removeprefix("the ")
        day = _DAYNUM.get(rest)
    elif len(w) >= 3 and w[-1] in _MONTH and w[-2] == "of":             # the twenty fifth of december
        month, day = _MONTH[w[-1]], _DAYNUM.get(" ".join(w[:-2]).removeprefix("the "))
    if not month or not day:
        return None
    try:
        date(2028, month, day)                                             # a leap year: February 29th is a day
    except ValueError:
        return None

    def rule(y, month=month, day=day):
        return date(y, month, day)
    return "date", f"{MONTHS[month - 1]} {spoken.ordinal(day)}", rule


_COUNTDOWN = re.compile(r"^(?:how many (?:more )?days (?:is it |are there |are left |do we have |do i have |"
                        r"have we got )?(?:left )?(?:until|till|til|untill|to|before)|how long (?:is it )?"
                        r"(?:until|till|til|before)|how many days away is|how far away is|how far off is|"
                        r"how soon is) (?:it is )?(?P<what>.+?)(?: (?P<yr>this year|next year))?$")
_WHICH_WEEKDAY = [
    re.compile(r"^(?:what|which) day of the week (?:is|does|will) (?P<what>.+?)(?: (?:fall|land|be))?(?: on)?"
               r"(?: (?P<yr>this year|next year|in \d{4}))?$"),
    re.compile(r"^(?:what|which) day (?:does|will) (?P<what>.+?) (?:fall|land|be)(?: on)?"
               r"(?: (?P<yr>this year|next year|in \d{4}))?$"),
    re.compile(r"^(?:what|which) day is (?P<what>.+?) on(?: (?P<yr>this year|next year|in \d{4}))?$"),
]
_WHICH_DATE = re.compile(r"^(?:when is|what day is|what date is|what is the date of|when does) (?P<what>.+?)"
                         r"(?: (?:fall|land|come))?(?: (?P<yr>this year|next year|in \d{4}))?$")


def _when(rule, yr: str | None, today: date) -> date:
    """The date a rule gives: in the year he named, or the next one on or after today."""
    if yr == "this year":
        return rule(today.year)
    if yr == "next year":
        return rule(today.year + 1)
    if yr:
        return rule(int(yr.split()[-1]))
    d = rule(today.year)
    return d if d >= today else rule(today.year + 1)


def _year_said(d: date, today: date) -> str:
    if d.year == today.year:
        return "this year"
    if d.year == today.year + 1:
        return "next year"
    return "in " + spoken.year(d.year)


def _calendar(text: str, now: float, data_dir) -> dict | None:
    today = datetime.fromtimestamp(now, HOME).date()
    for pattern, ask in _ASK_DATE:
        if pattern.match(text):
            if ask == "date":
                return {"say": f"It's {_day_said(today, today)}.", "kind": "date"}
            if ask == "weekday":
                return {"say": f"It's {WEEKDAYS[today.weekday()]}.", "kind": "date"}
            if ask == "month":
                return {"say": f"It's {MONTHS[today.month - 1]}.", "kind": "date"}
            if ask == "year":
                return {"say": f"It's {spoken.year(today.year)}.", "kind": "date"}
            d = today + timedelta(days=1 if ask == "tomorrow" else -1)
            verb = "Tomorrow is" if ask == "tomorrow" else "Yesterday was"
            return {"say": f"{verb} {_day_said(d, today)}.", "kind": "date"}

    m = re.match(r"^is (?:it|today) (?P<wd>monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?: today)?$", text)
    if m:
        named, actual = m.group("wd"), WEEKDAYS[today.weekday()]
        return {"say": f"Yes, it's {actual}." if named == actual.lower() else f"No, it's {actual}.", "kind": "date"}

    m = _COUNTDOWN.match(text)
    if m:
        got = _target(m.group("what"))
        if not got:
            return None
        kind, said, rule = got
        if kind == "weekday":
            if m.group("yr"):
                return None
            days = (rule - today.weekday()) % 7
            if days == 0:        # today, or a week from today: he could mean either
                return None
            line = f"{said} is tomorrow." if days == 1 else f"{spoken.cap(spoken.words(days))} days until {said}."
            return {"say": line, "kind": "date"}
        d = _when(rule, m.group("yr"), today)
        days = (d - today).days
        if days < 0:
            return None
        if days <= 1:
            return {"say": spoken.cap(f"{said} is {'today' if days == 0 else 'tomorrow'}."), "kind": "date"}
        return {"say": f"{spoken.cap(spoken.words(days))} days until {said}.", "kind": "date"}

    for pattern in _WHICH_WEEKDAY:
        m = pattern.match(text)
        if m:
            got = _target(m.group("what"))
            if not got or got[0] == "weekday":
                return None
            _, said, rule = got
            d = _when(rule, m.group("yr"), today)
            verb = "was" if d < today else "is"
            return {"say": spoken.cap(f"{said} {verb} on a {WEEKDAYS[d.weekday()]} {_year_said(d, today)}."),
                    "kind": "date"}

    m = _WHICH_DATE.match(text)
    if m:
        got = _target(m.group("what"))
        if not got or got[0] == "weekday":
            return None
        kind, said, rule = got
        d = _when(rule, m.group("yr"), today)
        if kind == "date":   # "when is December twenty-fifth": the weekday is the news
            verb = "was" if d < today else "is"
            return {"say": spoken.cap(f"{said} {verb} a {WEEKDAYS[d.weekday()]} {_year_said(d, today)}."), "kind": "date"}
        if d == today:
            return {"say": spoken.cap(f"{said} is today."), "kind": "date"}
        if d == today + timedelta(days=1):
            return {"say": spoken.cap(f"{said} is tomorrow."), "kind": "date"}
        verb = "was" if d < today else "is"
        when = "" if d.year == today.year else " " + _year_said(d, today)
        return {"say": spoken.cap(f"{said}{when} {verb} {_day_said(d, d)}."), "kind": "date"}
    return None


# --- arithmetic -----------------------------------------------------------------------

# Spoken operators, longest first, each turned into one symbol the parser reads.
_OPERATORS = [
    ("raised to the power of", "^"), ("to the power of", "^"), ("raised to the", "^"), ("raised to", "^"),
    ("to the", "^"), ("the square root of", "sqrt"), ("square root of", "sqrt"), ("the square root", "sqrt"),
    ("square root", "sqrt"), ("the cube root of", "cbrt"), ("cube root of", "cbrt"), ("multiplied by", "*"),
    ("divided by", "/"), ("divide by", "/"), ("percent of", "% *"), ("% of", "% *"), ("times", "*"), ("x", "*"),
    ("over", "/"), ("plus", "+"), ("minus", "-"), ("negative", "neg"), ("squared", "sq"), ("cubed", "cu"),
    ("percent", "%"),
]
_OP_PATTERN = re.compile(r"(?<![\w])(?:" + "|".join(re.escape(a) for a, _ in _OPERATORS) + r")(?![\w])")
_OP_SAID = dict(_OPERATORS)
_ASK_MATH = re.compile(r"^(?:what is|what does|how much is|calculate|compute|solve|what do you get for|"
                       r"what would be|what is the answer to)? ?(?P<e>.+?)(?: equal| equals| come to| make)?$")


class _Bad(Exception):
    """Not arithmetic this parser can answer for certain."""


def _math_tokens(expr: str) -> list:
    expr = expr.replace("×", " * ").replace("÷", " / ").replace("%", " percent ")
    expr = " ".join(re.sub(r"(?<=\d)\s*x\s*(?=\d)", " * ", expr).split())
    expr = _OP_PATTERN.sub(lambda m: " " + _OP_SAID[m.group(0)] + " ", expr)
    expr = re.sub(r"([-+*/^()%])", r" \1 ", expr)
    return expr.split()


class _Sum:
    """Recursive descent over the symbols: + and - below * and /, below a sign and a root, below
    a power, below squared, cubed and percent. Exact with fractions wherever the answer is."""

    def __init__(self, toks):
        self.toks, self.i, self.ops = toks, 0, 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def run(self):
        # "fifteen percent of eighty plus five" is ambiguous, so a percent is only taken alone.
        if "%" in self.toks and sum(t in ("+", "-", "*", "/", "^", "sqrt", "cbrt", "sq", "cu") for t in self.toks) > 1:
            raise _Bad
        value = self.expr()
        if self.i != len(self.toks) or not self.ops:
            raise _Bad
        return value

    def expr(self):
        value = self.term()
        while self.peek() in ("+", "-"):
            op, self.ops = self.take(), self.ops + 1
            right = self.term()
            value = value + right if op == "+" else value - right
        return value

    def term(self):
        value = self.unary()
        while self.peek() in ("*", "/"):
            op, self.ops = self.take(), self.ops + 1
            right = self.unary()
            if op == "*":
                value = value * right
            else:
                if right == 0:
                    raise _Bad
                value = value / right
        return value

    def unary(self):
        t = self.peek()
        if t in ("-", "neg"):
            self.take()
            return -self.unary()
        if t in ("sqrt", "cbrt"):
            self.take()
            self.ops += 1
            value = _root(self.unary(), 2 if t == "sqrt" else 3)
            # "the square root of nine plus sixteen": of nine, or of twenty-five? Only a root that
            # ends the sum, or its brackets, is certain.
            if self.peek() not in (None, ")"):
                raise _Bad
            return value
        return self.power()

    def power(self):
        base = self.postfix()
        if self.peek() == "^":
            self.take()
            self.ops += 1
            # to the tenth (power), to the 10th power, to the twenty first
            two = " ".join(self.toks[self.i:self.i + 2]) if self.i + 2 <= len(self.toks) else None
            if two in _ORDINALS or self.peek() in _ORDINALS:
                exponent = Fraction(_ORDINALS[two] if two in _ORDINALS else _ORDINALS[self.peek()])
                self.i += 2 if two in _ORDINALS else 1
                if self.peek() == "power":
                    self.take()
            else:
                exponent = self.unary()
            return _pow(base, exponent)
        return base

    def postfix(self):
        value = self.primary()
        while self.peek() in ("sq", "cu", "%"):
            t = self.take()
            self.ops += 1
            if t == "%":
                # A percent is only ever "of" something: "fifteen percent of eighty".
                if self.peek() != "*":
                    raise _Bad
                value = value / 100
            else:
                value = _pow(value, Fraction(2 if t == "sq" else 3))
        return value

    def primary(self):
        t = self.peek()
        if t == "(":
            self.take()
            value = self.expr()
            if self.take() != ")":
                raise _Bad
            return value
        got = _number(self.toks, self.i)
        if not got:
            raise _Bad
        self.i = got[1]
        return got[0]


def _root(x, k: int):
    if isinstance(x, Fraction):
        if x < 0 and k == 2:
            raise _Bad
        num, den = abs(x.numerator), x.denominator
        rn, rd = round(num ** (1 / k)), round(den ** (1 / k))
        for a in (rn - 1, rn, rn + 1):
            for b in (rd - 1, rd, rd + 1):
                if a >= 0 and b > 0 and a ** k == num and b ** k == den:
                    return Fraction(a, b) * (-1 if x < 0 else 1)
        x = float(x)
    if x < 0:
        if k == 2:
            raise _Bad
        return -((-x) ** (1 / k))
    return x ** (1 / k)


def _pow(base, exponent):
    if isinstance(base, Fraction) and isinstance(exponent, Fraction) and exponent.denominator == 1:
        e = int(exponent)
        if base == 0 and e < 0:
            raise _Bad
        # Anything this large is not a number anyone says aloud.
        if abs(e) > 200 or (abs(base) > 1 and abs(e) * math.log10(abs(float(base))) > 15):
            raise _Bad
        return base ** e
    b, e = float(base), float(exponent)
    if b < 0 or (b == 0 and e < 0) or (b > 1 and e * math.log10(b) > 15):
        raise _Bad
    return b ** e


def _math(text: str, now: float, data_dir) -> dict | None:
    m = _ASK_MATH.match(text)
    # "1/4" on its own is a fraction he said, not a sum he asked for.
    if not m or re.fullmatch(r"\d+/\d+", text):
        return None
    try:
        value = _Sum(_math_tokens(m.group("e"))).run()
    except (_Bad, ZeroDivisionError, OverflowError, ValueError):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    size = abs(float(value))
    if size >= 1e15:
        return None
    # Whole numbers exactly; otherwise two decimals, two significant figures below one, and
    # none at all past a thousand, where the decimals are noise to the ear.
    digits, exact = _rounded(value, places=0) if size >= 1000 else _rounded(value, places=2) if size >= 1 \
        else _rounded(value, sig=2)
    if not exact and float(Fraction(digits)) == 0:
        return None
    said = _said(digits)
    return {"say": spoken.cap(said if exact else "about " + said) + ".", "kind": "math"}


# --- units ----------------------------------------------------------------------------

_TSP = Fraction("4.92892159375")        # milliliters in a US teaspoon, exactly
_INCH = Fraction("0.0254")              # meters, exactly
_OUNCE = Fraction("28.349523125")       # grams in an avoirdupois ounce, exactly
# Each unit: its dimension, its size in that dimension's base unit, and how it is said, one and many.
UNITS = {
    "teaspoon": ("volume", _TSP, "teaspoon", "teaspoons"),
    "tablespoon": ("volume", 3 * _TSP, "tablespoon", "tablespoons"),
    "fluid ounce": ("volume", 6 * _TSP, "fluid ounce", "fluid ounces"),
    "cup": ("volume", 48 * _TSP, "cup", "cups"),
    "pint": ("volume", 96 * _TSP, "pint", "pints"),
    "quart": ("volume", 192 * _TSP, "quart", "quarts"),
    "gallon": ("volume", 768 * _TSP, "gallon", "gallons"),
    "milliliter": ("volume", Fraction(1), "milliliter", "milliliters"),
    "liter": ("volume", Fraction(1000), "liter", "liters"),
    "inch": ("length", _INCH, "inch", "inches"),
    "foot": ("length", 12 * _INCH, "foot", "feet"),
    "yard": ("length", 36 * _INCH, "yard", "yards"),
    "mile": ("length", 63360 * _INCH, "mile", "miles"),
    "millimeter": ("length", Fraction(1, 1000), "millimeter", "millimeters"),
    "centimeter": ("length", Fraction(1, 100), "centimeter", "centimeters"),
    "meter": ("length", Fraction(1), "meter", "meters"),
    "kilometer": ("length", Fraction(1000), "kilometer", "kilometers"),
    "ounce": ("weight", _OUNCE, "ounce", "ounces"),
    "pound": ("weight", 16 * _OUNCE, "pound", "pounds"),
    "milligram": ("weight", Fraction(1, 1000), "milligram", "milligrams"),
    "gram": ("weight", Fraction(1), "gram", "grams"),
    "kilogram": ("weight", Fraction(1000), "kilogram", "kilograms"),
    "second": ("time", Fraction(1), "second", "seconds"),
    "minute": ("time", Fraction(60), "minute", "minutes"),
    "hour": ("time", Fraction(3600), "hour", "hours"),
    "day": ("time", Fraction(86400), "day", "days"),
    "week": ("time", Fraction(604800), "week", "weeks"),
    "fahrenheit": ("temperature", None, "degree Fahrenheit", "degrees Fahrenheit"),
    "celsius": ("temperature", None, "degree Celsius", "degrees Celsius"),
}
# How each is heard. "ounce?" is an ounce of either kind until the other unit says which, and
# "degree?" a degree on whichever scale the other unit is not.
_ALIASES = {
    "teaspoon": ["teaspoon", "teaspoons", "tsp", "tsps", "tea spoon", "tea spoons"],
    "tablespoon": ["tablespoon", "tablespoons", "tbsp", "tbsps", "tbs", "table spoon", "table spoons"],
    "fluid ounce": ["fluid ounce", "fluid ounces", "fl oz", "fluid oz"],
    "ounce?": ["ounce", "ounces", "oz"],
    "cup": ["cup", "cups"], "pint": ["pint", "pints"], "quart": ["quart", "quarts", "qt", "qts"],
    "gallon": ["gallon", "gallons", "gal"],
    "milliliter": ["milliliter", "milliliters", "millilitre", "millilitres", "ml", "mls"],
    "liter": ["liter", "liters", "litre", "litres"],
    "inch": ["inch", "inches"], "foot": ["foot", "feet", "ft"], "yard": ["yard", "yards", "yd", "yds"],
    "mile": ["mile", "miles"],
    "millimeter": ["millimeter", "millimeters", "millimetre", "millimetres", "mm"],
    "centimeter": ["centimeter", "centimeters", "centimetre", "centimetres", "cm"],
    "meter": ["meter", "meters", "metre", "metres"],
    "kilometer": ["kilometer", "kilometers", "kilometre", "kilometres", "km", "kms"],
    "pound": ["pound", "pounds", "lb", "lbs"],
    "milligram": ["milligram", "milligrams", "mg"], "gram": ["gram", "grams"],
    "kilogram": ["kilogram", "kilograms", "kilo", "kilos", "kg", "kgs"],
    "second": ["second", "seconds", "sec", "secs"], "minute": ["minute", "minutes", "min", "mins"],
    "hour": ["hour", "hours", "hr", "hrs"], "day": ["day", "days"], "week": ["week", "weeks"],
    "fahrenheit": ["fahrenheit", "degrees fahrenheit", "degree fahrenheit", "f", "degrees f", "degree f"],
    "celsius": ["celsius", "degrees celsius", "degree celsius", "centigrade", "degrees centigrade", "c", "degrees c",
                "degree c"],
    "degree?": ["degrees", "degree"],
}
_UNIT = {alias: key for key, names in _ALIASES.items() for alias in names}
_FRACTION_WORDS = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fourth": 4,
                   "fourths": 4, "fifth": 5, "fifths": 5, "sixth": 6, "sixths": 6, "eighth": 8, "eighths": 8}
_PLUS_FRACTION = {("and", "a", "half"): Fraction(1, 2), ("and", "a", "quarter"): Fraction(1, 4),
                  ("and", "three", "quarters"): Fraction(3, 4), ("and", "a", "third"): Fraction(1, 3)}


def _skip_of(toks: list, j: int) -> int:
    """Past "of a", "of an" or "of": a quarter of a cup."""
    if toks[j:j + 2] in (["of", "a"], ["of", "an"]):
        return j + 2
    return j + 1 if toks[j:j + 1] == ["of"] else j


def _amount(toks: list, i: int, signed: bool = False):
    """An amount at toks[i]: "a", "half a", "a quarter of a", "three quarters", "two and a half",
    "1/4", "2.5", "seventy". (Fraction, index after it), or None."""
    n = len(toks)
    if i >= n:
        return None
    sign = 1
    if signed and toks[i] in ("minus", "negative", "-"):
        sign, i = -1, i + 1
    if i >= n:
        return None
    t = toks[i]
    if t == "half":
        j = i + 1
        j = j + 1 if j < n and toks[j] in ("a", "an") else _skip_of(toks, j)
        return sign * Fraction(1, 2), j
    if t in ("a", "an", "one") and i + 1 < n and toks[i + 1] in ("half", "third", "quarter", "fourth", "fifth",
                                                                  "sixth", "eighth"):
        return sign * Fraction(1, _FRACTION_WORDS[toks[i + 1]]), _skip_of(toks, i + 2)
    m = re.match(r"^(\d+)/(\d+)$", t)
    if m and int(m.group(2)):
        return sign * Fraction(int(m.group(1)), int(m.group(2))), _skip_of(toks, i + 1)
    got = _number(toks, i)
    if got:
        value, j = got
        if j < n and toks[j] in _FRACTION_WORDS and value.denominator == 1 and 1 <= value < 10:
            return sign * value / _FRACTION_WORDS[toks[j]], _skip_of(toks, j + 1)
        extra = _PLUS_FRACTION.get(tuple(toks[j:j + 3]))
        if extra is not None:
            value, j = value + extra, j + 3
        return sign * value, j
    if t in ("a", "an"):
        return Fraction(sign), i + 1
    return None


def _plus_fraction(toks: list, i: int, value: Fraction):
    """A whole amount with the fraction said after its unit added ("a cup and a half"): (Fraction,
    index after it), or both as they were."""
    extra = _PLUS_FRACTION.get(tuple(toks[i:i + 3]))
    if extra is not None and value.denominator == 1:
        return value + extra, i + 3
    return value, i


def _unit_at(toks: list, i: int):
    """The unit named at toks[i], the longest name first: (key, index after it), or None."""
    for size in (3, 2, 1):
        name = " ".join(toks[i:i + size])
        if len(toks) >= i + size and name in _UNIT:
            return _UNIT[name], i + size
    return None


def _quantity(toks: list, default_one: bool = False):
    """An amount and a unit that are the whole of toks ("a quarter cup", "a cup and a half",
    "minus forty celsius"): (Fraction, unit key), or None."""
    got = _amount(toks, 0, signed=True)
    if got:
        value, j = got
    elif default_one:
        value, j = Fraction(1), 0
    else:
        return None
    unit = _unit_at(toks, j)
    if not unit:
        return None
    key, j = unit
    value, j = _plus_fraction(toks, j, value)
    if j != len(toks):
        return None
    if value < 0 and key not in ("fahrenheit", "celsius", "degree?"):
        return None
    return value, key


def _resolve(a: str, b: str):
    """Both units with the vague ones made definite by each other, or None when they can't be."""
    def dim(k):
        return {"ounce?": None, "degree?": "temperature"}.get(k, UNITS.get(k, (None,))[0])
    if a == "ounce?" and b == "ounce?" or a == "degree?" and b == "degree?":
        return None
    ounces = {"volume": "fluid ounce", "weight": "ounce"}
    other_scale = {"fahrenheit": "celsius", "celsius": "fahrenheit"}
    if a == "ounce?":
        a = ounces.get(dim(b))
    if b == "ounce?":
        b = ounces.get(dim(a))
    if a == "degree?":
        a = other_scale.get(b)
    if b == "degree?":
        b = other_scale.get(a)
    if not a or not b or a == b or UNITS[a][0] != UNITS[b][0]:
        return None
    return a, b


def _converted(value: Fraction, a: str, b: str):
    if a == "fahrenheit":
        return (value - 32) * Fraction(5, 9)
    if a == "celsius":
        return value * Fraction(9, 5) + 32
    return value * UNITS[a][1] / UNITS[b][1]


def _measure(value: Fraction, key: str, about: bool = True) -> str:
    """An amount of a unit, said: about eight point zero five kilometers, sixteen cups."""
    if UNITS[key][0] == "temperature":
        digits, exact = _rounded(value, places=1)
    elif abs(value) >= 1000:
        digits, exact = _rounded(value, places=0)
    else:
        digits, exact = _rounded(value, sig=3)
    if not exact and float(Fraction(digits)) == 0:
        return ""
    one = exact and Fraction(digits) == 1
    said = _said(digits) + " " + (UNITS[key][2] if one else UNITS[key][3])
    return said if exact or not about else "about " + said


_HOW_MANY_LINK = {"in", "per", "to", "make", "makes", "equal", "equals", "into"}


def _convert(text: str, now: float, data_dir) -> dict | None:
    toks = text.split()
    # how many tablespoons (are there) in a quarter cup / how many cups is a gallon
    if toks[:2] == ["how", "many"]:
        unit = _unit_at(toks, 2)
        if not unit:
            return None
        j, linked = unit[1], False
        if toks[j:j + 1] in (["are"], ["is"]):
            j, linked = j + 1, True
            if toks[j:j + 1] == ["there"]:
                j += 1
        if toks[j:j + 2] in (["go", "into"], ["go", "in"], ["fit", "in"], ["fit", "into"], ["make", "up"]):
            j, linked = j + 2, True
        elif toks[j:j + 1] and toks[j] in _HOW_MANY_LINK:
            j, linked = j + 1, True
        got = _quantity(toks[j:], default_one=True) if linked else None
        pair = got and _resolve(got[1], unit[0])
        if not pair:
            return None
        said = _measure(_converted(got[0], *pair), pair[1])
        return {"say": spoken.cap(said) + ".", "kind": "convert"} if said else None

    # convert seventy degrees fahrenheit to celsius / what is 5 miles in kilometers / 5 miles is how many feet
    lead = re.match(r"^(?:convert|change|what is|how much is|what are|how many is)\s+", text)
    body = text[lead.end():] if lead else text
    toks = body.split()
    for k in range(1, len(toks) - 1):
        link, rest = None, None
        if toks[k] in ("to", "into", "in", "as"):
            link, rest = toks[k], toks[k + 1:]
            if toks[k] == "in" and rest[:1] == ["to"]:
                rest = rest[1:]
        elif toks[k] in ("is", "equals", "equal", "makes") and toks[k + 1:k + 3] == ["how", "many"]:
            link, rest = toks[k], toks[k + 3:]
        if not link or not rest:
            continue
        have = _quantity(toks[:k])
        want = _unit_at(rest, 0)
        if not have or not want or want[1] != len(rest):
            continue
        value, a = have
        pair = _resolve(a, want[0])
        if not pair:
            return None
        said = _measure(_converted(value, *pair), pair[1])
        if not said:
            return None
        if value.denominator == 1:
            return {"say": spoken.cap(_measure(value, pair[0], about=False)) + " is " + said + ".", "kind": "convert"}
        return {"say": spoken.cap(said) + ".", "kind": "convert"}
    return None


# --- the weather ----------------------------------------------------------------------

def _live_weather(now: float, data_dir) -> dict | None:
    """The weather section of live.json when it was read in the last FRESH_S seconds, else None."""
    try:
        with open(_data_dir(data_dir) / "live.json", encoding="utf-8") as f:
            live = json.load(f)
        weather = live.get("weather")
        at = float(weather.get("at", live.get("at")))
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        return None
    if not isinstance(weather, dict) or not -300 <= now - at <= FRESH_S:
        return None
    return weather


def _f(section, key):
    """A reading as a number, or None when it is missing or not one."""
    try:
        v = float(section[key])
        return v if math.isfinite(v) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


_W = r"(?:weather forecast|weather|forecast)"
_WEATHER_HEADS = [
    (re.compile(rf"^(?:what is|how is|what will|what does|how does) the {_W}(?: look| be| looking)?"
                r"(?P<rest>(?: .*)?)$"), "weather"),
    (re.compile(rf"^(?:what is )?(?P<day>today|tomorrow)s {_W}(?P<rest>(?: .*)?)$"), "weather"),
    (re.compile(rf"^(?:the )?{_W}(?P<rest>(?: .*)?)$"), "weather"),
    (re.compile(r"^what the weather is(?P<rest>(?: .*)?)$"), "weather"),
    (re.compile(r"^what is it like (?=out)(?P<rest>.*)$"), "weather"),
    (re.compile(r"^(?:what is the (?:current temperature|temperature|temp)|what temperature is it|"
                r"how many degrees is it|what the temperature is|what will the (?:temperature|temp) be|"
                r"how (?:hot|cold|warm|chilly) (?:is it|it is))(?P<rest>(?: .*)?)$"), "temperature"),
    (re.compile(r"^how (?:hot|cold|warm|chilly) (?:will it|is it going to|does it|is it supposed to) (?:be|get)"
                r"(?P<rest>(?: .*)?)$"), "high_low"),
    (re.compile(r"^what (?:is|are) the (?:high and the low|high and low|low and high|forecast high|high temperature|"
                r"low temperature|highs and lows|high|low)(?P<rest>(?: .*)?)$"), "high_low"),
    (re.compile(r"^(?:does it look like it is going to|is it supposed to|is it going to|is it|will it|could it|"
                r"might it) rain(?P<rest>(?: .*)?)$"), "rain"),
    (re.compile(r"^(?:is there going to be|will there be|is there any|is there|any) rain(?: in the forecast| expected)?"
                r"(?P<rest>(?: .*)?)$"), "rain"),
    (re.compile(r"^is rain (?:expected|in the forecast|forecast|likely)(?P<rest>(?: .*)?)$"), "rain"),
    (re.compile(r"^(?:do|will|should) i (?:need|bring|take|grab) (?:an|my|a) umbrella(?P<rest>(?: .*)?)$"), "rain"),
    (re.compile(r"^(?:what is|what are) the (?:chances|chance|odds) (?:of|for) rain(?P<rest>(?: .*)?)$"),
     "rain_chance"),
    (re.compile(r"^(?:what is the percent chance of rain|what is the rain chance|what is the chance of rain|"
                r"the chance of rain|chance of rain)(?P<rest>(?: .*)?)$"), "rain_chance"),
    (re.compile(r"^is it raining(?P<rest>(?: .*)?)$"), "raining"),
    (re.compile(r"^(?:what time is|when is|what time will be) (?:the )?(?P<ev>sunset|sunrise|sundown|sunup|"
                r"sun down|sun up)(?P<rest>(?: .*)?)$"), "sun"),
    (re.compile(r"^(?:what time|when) (?:does|will|is) the sun (?:going to )?(?P<ev>set|go down|rise|come up|setting|"
                r"rising|coming up|going down)(?P<rest>(?: .*)?)$"), "sun"),
]
# What may follow a weather question, and what it says about when. "future" is a question
# about later ("going to be like") that names no day.
_WEATHER_MODS = [
    (r"right now|now|currently|at the moment|at this moment", "now"),
    (r"tomorrow morning", "tomorrow morning"),
    (r"tomorrow evening|tomorrow night", "tomorrow evening"),
    (r"for the rest of the day|rest of the day|later today|for today|today|for the day", "today"),
    (r"for tomorrow|tomorrow", "tomorrow"),
    (r"tonight|this evening", "tonight"),
    (r"this morning", "this morning"),
    (r"outside|outdoors|out there|out|here|at home|at the house|around here|in town", None),
    (r"going to be like|going to look like|supposed to be like|going to be|supposed to be|going to get|be like|"
     r"get|be", "future"),
    (r"later", "later"),
    (r"looking like|look like|looking|look|like|for|it|is", None),
]
_WEATHER_MOD = re.compile("(?:" + "|".join(f"(?P<m{i}>{p})" for i, (p, _) in enumerate(_WEATHER_MODS)) + ")(?= |$)")
_RAINY = re.compile(r"rain|drizzle|shower|storm|thunder", re.I)


def _weather_when(rest: str, place: str | None):
    """(when, future) for the words after a weather question: when is None, now, today, tomorrow
    or a part of a day; None when anything there is not about here or names two times ("in Paris",
    "on Mars", "this weekend")."""
    rest = rest.strip()
    names = {n for n in (*HOME_PLACES, str(place or "").lower().strip()) if n}
    home = re.compile(r"in (?:" + "|".join(re.escape(n) for n in names) + r")(?= |$)")
    whens, future = set(), False
    while rest:
        m = home.match(rest) if home else None
        if not m:
            m = _WEATHER_MOD.match(rest)
            if not m:
                return None
            tag = _WEATHER_MODS[int(m.lastgroup[1:])][1]
            if tag == "future":
                future = True
            elif tag:
                whens.add(tag)
        rest = rest[m.end():].strip()
    if len(whens) > 1:
        return None
    return (next(iter(whens)) if whens else None), future


def _conditions(desc: str) -> str:
    """'and partly cloudy', 'with light rain': the sky, in a form that follows 'It's seventy degrees'."""
    desc = re.sub(r"\s+(?:sky|skies)$", "", _desc(desc))
    if not desc:
        return ""
    last = desc.split()[-1]
    return (" and " if last.endswith("y") or last in ("clear", "overcast", "fair") else " with ") + desc


def _desc(desc) -> str:
    return " ".join(str(desc or "").lower().split())


def _pct(chance: float) -> str:
    return spoken.words(int(_whole(chance))) + " percent"


def _rest_of_today(weather: dict, now: float):
    """The highest chance of rain in the hours left today, from the hourly forecast, or None."""
    local = datetime.fromtimestamp(now, HOME)
    end = datetime(local.year, local.month, local.day, tzinfo=HOME) + timedelta(days=1)
    chances = []
    for hour in weather.get("hours") or []:
        try:
            at = float(hour["at"])
            if now - 3600 < at < end.timestamp():
                chances.append(float(hour["rain_chance"]))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return max(chances) if chances else None


def _sun_time(text: str):
    """'5:24 PM' as (17, 24), or None."""
    m = re.match(r"^\s*(\d{1,2}):(\d\d)\s*([ap])\.?m\.?\s*$", str(text or ""), re.I)
    if not m or not 1 <= int(m.group(1)) <= 12 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2))


def _sun(weather: dict, ev: str, when: str | None, local: datetime) -> dict | None:
    setting = ev in ("sunset", "sundown", "sun down", "set", "go down", "setting", "going down")
    when = {"tonight": "today" if setting else "", "tomorrow evening": "tomorrow" if setting else "",
            "this morning": "" if setting else "today", "tomorrow morning": "" if setting else "tomorrow",
            "now": ""}.get(when, when)
    if when == "":
        return None
    key, word = ("sunset", "Sunset") if setting else ("sunrise", "Sunrise")
    if when != "tomorrow":
        today_at = _sun_time(weather.get(key))
        if not today_at:
            return None
        if (local.hour, local.minute) < today_at:
            return {"say": f"{word} is at {_clock(*today_at)}.", "kind": "weather"}
        if when == "today" or setting:
            return {"say": f"{word} was at {_clock(*today_at)}.", "kind": "weather"}
        # "What time is sunrise?" after this morning's: he means tomorrow's.
    then = _sun_time(weather.get(key + "_tomorrow"))
    return {"say": f"{word} tomorrow is at {_clock(*then)}.", "kind": "weather"} if then else None


def _weather(text: str, now: float, data_dir) -> dict | None:
    for pattern, ask in _WEATHER_HEADS:
        m = pattern.match(text)
        if m:
            break
    else:
        return None
    weather = _live_weather(now, data_dir)
    if not weather:
        return None
    got = _weather_when(m.group("rest"), weather.get("place"))
    if got is None:
        return None
    when, future = got
    day = m.groupdict().get("day")
    if day:
        if when not in (None, day):
            return None
        when = day
    local = datetime.fromtimestamp(now, HOME)
    nowish = weather.get("now") or {}
    days = {"today": weather.get("today") or {}, "tomorrow": weather.get("tomorrow") or {}}
    # A reading taken just before midnight holds yesterday's "today": only the sky now is still true.
    if weather.get("date") not in (None, local.date().isoformat()):
        days, weather = {"today": {}, "tomorrow": {}}, {k: v for k, v in weather.items() if k in ("now", "place")}

    if ask == "sun":
        return _sun(weather, m.group("ev"), when, local)
    if when == "later" and ask in ("rain", "rain_chance"):
        when = "today"        # the hours left today are what the rain chance is read from
    if when not in (None, "now", "today", "tomorrow"):
        return None
    if when == "now" and (future or ask in ("rain", "rain_chance", "high_low")):
        return None
    forecast = ask in ("weather", "temperature", "high_low") and ("forecast" in text or future or ask == "high_low")
    if forecast and when is None:
        # A forecast with no day is today's until the evening, and tomorrow's after it.
        when = "today" if local.hour < 17 else "tomorrow"

    if ask == "raining":
        if when not in (None, "now") or not _desc(nowish.get("desc")):
            return None
        desc = _desc(nowish["desc"])
        if _RAINY.search(desc):
            return {"say": f"Yes, there's {desc} right now.", "kind": "weather"}
        sky = _conditions(desc)
        return {"say": f"No, it's {desc} right now." if sky.startswith(" and ") else f"No, there's {desc} right now.",
                "kind": "weather"}

    if ask in ("rain", "rain_chance"):
        which = when or "today"
        chance = _f(days[which], "rain_chance")
        if which == "today":
            if ask == "rain" and _RAINY.search(_desc(nowish.get("desc"))):
                return {"say": f"Yes, there's {_desc(nowish['desc'])} right now.", "kind": "weather"}
            later = _rest_of_today(weather, now)
            chance = later if later is not None else chance
        if chance is None:
            return None
        n = int(_whole(chance))
        pct = _pct(chance) + " chance"
        if ask == "rain_chance":
            line = f"There's a {pct} of rain {which}." if n else f"There's no rain in the forecast {which}."
        elif n >= 70:
            line = f"Probably, there's a {pct} of rain {which}."
        elif n >= 40:
            line = f"Maybe, there's a {pct} of rain {which}."
        elif n >= 15:
            line = f"Probably not, just a {pct} {which}."
        elif n > 0:
            line = f"No, only a {pct} {which}."
        else:
            line = f"No, there's no rain in the forecast {which}."
        return {"say": line, "kind": "weather"}

    if when in ("today", "tomorrow") and (forecast or ask == "weather" or when == "tomorrow"):
        part = days[when]
        high, low = _f(part, "high_f"), _f(part, "low_f")
        if high is None or low is None:
            return None
        desc = _desc(part.get("desc"))
        if ask == "weather" and desc:
            line = f"{spoken.cap(desc)} {when}, with a high of {_whole_said(high)} and a low of {_whole_said(low)}."
            chance = _f(part, "rain_chance")
            if chance is not None and chance >= 20:
                line += f" There's a {_pct(chance)} chance of rain."
        else:
            lead = "The high today is" if when == "today" else "Tomorrow's high is"
            line = f"{lead} {_whole_said(high)}, and the low is {_whole_said(low)}."
        return {"say": line, "kind": "weather"}

    # The weather or the temperature now.
    temp, feels = _f(nowish, "temp_f"), _f(nowish, "feels_f")
    if temp is None or ask == "weather" and not _desc(nowish.get("desc")):
        return None
    line = f"It's {_whole_said(temp)} degrees"
    if ask == "weather":
        line += _conditions(nowish["desc"])
    if feels is not None and abs(feels - temp) >= 5:
        line += f", but it feels like {_whole_said(feels)}"
    line += "."
    if (ask == "weather" and when is None or when == "today") and local.hour < 15:
        high = _f(days["today"], "high_f")
        if high is not None and high > temp + 1:
            line += f" The high today is {_whole_said(high)}."
    return {"say": line, "kind": "weather"}


# --- timers ---------------------------------------------------------------------------

_TIMER_UNITS = {"second": 1, "seconds": 1, "sec": 1, "secs": 1, "minute": 60, "minutes": 60, "min": 60, "mins": 60,
                "hour": 3600, "hours": 3600, "hr": 3600, "hrs": 3600}
_TIMER_VERB = r"(?:(?:set|start|make|create|put on|put|give me|run|get|begin|i need|i want|can i get|can i have|add)" \
              r"(?: me| up)? )?(?:a |an |the |another |one |my )?"
# Words before "timer" that describe it without naming it: "set a new timer for five minutes".
_PLAIN_TIMER = {"new", "another", "kitchen", "second", "quick", "separate", "countdown", "regular", "simple", "normal",
                "cooking"}
# A word that names a timer ("a pasta timer") is anything but these.
_NOT_LABEL = {"a", "an", "the", "my", "your", "new", "another", "quick", "short", "long", "kitchen", "is", "are",
              "was", "how", "what", "when", "where", "which", "much", "many", "time", "left", "on", "for", "of", "to",
              "in", "and", "with", "it", "this", "that", "me", "up", "set", "start", "stop", "cancel", "uh", "um",
              "count", "countdown", "down", "cooking", "simple", "regular", "normal", "half", "quarter", "like", "just",
              "real", "actually", "maybe", "please", "okay", "today", "tomorrow", "tonight", "now", "minute", "hour",
              "all", "both", "those", "these", "every", "any", "running", "current", "other", "first", "last"}


def _duration(toks: list):
    """(seconds, the single unit he gave or None) for a duration that is the whole of toks:
    "five minutes", "an hour and a half", "one hour twenty minutes", "90 seconds"."""
    if not toks:
        return None
    total, i, units, last_size = Fraction(0), 0, [], None
    while i < len(toks):
        if units and toks[i] == "and":
            i += 1
        got = _amount(toks, i)
        if not got:
            return None
        value, i = got
        if i >= len(toks) or toks[i] not in _TIMER_UNITS:
            return None
        size = _TIMER_UNITS[toks[i]]
        if last_size is not None and size >= last_size:
            return None
        i += 1
        value, i = _plus_fraction(toks, i, value)
        if value <= 0:
            return None
        total += value * size
        units.append((value, size))
        last_size = size
    seconds = int(round(total))
    single = units[0] if len(units) == 1 and units[0][0].denominator == 1 else None
    return seconds, single


def _length_said(seconds: int, single) -> tuple:
    """(adjective, phrase): ("five-minute", None) for one whole unit as he gave it, or
    (None, "an hour and a half") for anything else."""
    names = {1: "second", 60: "minute", 3600: "hour"}
    if single:
        value, size = single
        return spoken.words(int(value)) + "-" + names[size], None
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h and m == 30 and not s:
        return None, "an hour and a half" if h == 1 else f"{spoken.words(h)} and a half hours"
    if m and s == 30 and not h:
        return None, "a minute and a half" if m == 1 else f"{spoken.words(m)} and a half minutes"
    given = [(v, name) for v, name in ((h, "hour"), (m, "minute"), (s, "second")) if v]
    if len(given) == 1:
        v, name = given[0]
        return spoken.words(v) + "-" + name, None
    return None, " and ".join(f"{spoken.words(v)} {name}{'' if v == 1 else 's'}" for v, name in given)


def _label(words: str) -> str | None:
    """A one- or two-word name for a timer, or None when the words are not one."""
    w = words.split()
    if not 1 <= len(w) <= 2 or any(not x.isalpha() or len(x) < 3 or x in _NOT_LABEL or x in _TIMER_UNITS
                                   or x in _SMALL or x in _TENS for x in w):
        return None
    return " ".join(w)


def _timer(text: str, now: float, data_dir) -> dict | None:
    m = re.match(rf"^{_TIMER_VERB}(?P<pre>.*?)\btimer\b(?P<post>.*)$", text)
    if not m:
        return None
    pre = m.group("pre").split()
    while pre and pre[0] in _PLAIN_TIMER:
        pre = pre[1:]
    pre = " ".join(pre)
    post = re.sub(r"^(?:on )?(?:for|of) ", "", m.group("post").strip())
    label = None
    # "... for ten minutes for the pasta": the last words name it.
    named = re.match(r"^(?P<length>.+?) for (?:the |my )?(?P<label>[a-z]+)$", post)
    if named and _label(named.group("label")) and _duration(named.group("length").split()):
        label, post = _label(named.group("label")), named.group("length")
    if pre and post:
        # "a pasta timer for ten minutes"
        if label or not _label(pre):
            return None
        label, pre = _label(pre), ""
    if post:
        length = _duration(post.split())
    elif pre:
        # "a ten minute timer", "a twelve minute pizza timer"
        words = pre.split()
        length = _duration(words)
        for cut in (1, 2):
            if not length and len(words) > cut and _label(" ".join(words[-cut:])):
                length = _duration(words[:-cut])
                label = _label(" ".join(words[-cut:])) if length else None
    else:
        return None
    if not length:
        return None
    seconds, single = length
    if not 1 <= seconds <= TIMER_MAX_S:
        return None
    adjective, phrase = _length_said(seconds, single)
    if adjective:
        named = f"{adjective} {label} timer" if label else f"{adjective} timer"
        say, line = f"{spoken.cap(named)} started.", f"Your {label + ' timer' if label else named} is done."
    else:
        say = f"{spoken.cap(label + ' timer') if label else 'Timer'} started for {phrase}."
        line = f"Your {label} timer is done." if label else f"Your timer for {phrase} is done."
    timer = {"seconds": seconds, "line": line}
    if label:
        timer["label"] = label
    return {"say": say, "kind": "timer", "timer": timer}


_CANCEL = re.compile(r"^(?P<verb>cancel|stop|end|clear|delete|remove|turn off|kill|dismiss|shut off|get rid of|"
                     r"never mind|turn|shut)"
                     r"(?: (?P<all>all(?: of)?(?: the| my)?|the|my|that|this|both(?: of)?(?: the| my)?|those|these))?"
                     r"(?: (?P<label>[a-z]+(?: [a-z]+)?))?? (?P<n>timers?)(?P<off> off)?$")


def _cancel(text: str, now: float, data_dir) -> dict | None:
    m = _CANCEL.match(text)
    if not m or m.group("verb") in ("turn", "shut") and not m.group("off"):
        return None
    label = None
    if m.group("label"):
        label = _label(m.group("label"))
        if not label:
            return None
    many = m.group("n") == "timers" or (m.group("all") or "").startswith(("all", "both"))
    said = (label + " timer" if label else "timer") + ("s" if many else "")
    out = {"say": f"{spoken.cap(said)} canceled.",
           "kind": "cancel_timer", "cancel_timers": True,
           "say_if_none": "There's no timer running." if not label else f"There's no {label} timer running."}
    if label:
        out["label"] = label
    return out


# --- the answer -----------------------------------------------------------------------

_KINDS = (_cancel, _timer, _time, _calendar, _weather, _convert, _math)


def answer(heard: str, now: float | None = None, data_dir: str | Path | None = None) -> dict | None:
    """The spoken answer to what he said when no model is needed for it, else None.

    {"say", "kind"} with kind one of time, date, math, convert, weather, timer, cancel_timer;
    a timer also carries "timer": {"seconds", "line", and "label" when he named it}, and a
    cancel "cancel_timers": True, "say_if_none", and "label" when he named one."""
    try:
        text = clean(heard)
        if not text:
            return None
        now = time.time() if now is None else float(now)
        for kind in _KINDS:
            got = kind(text, now, data_dir)
            if got:
                return got
    except Exception:  # an instant answer only saves time; anything odd goes to the model
        log.exception("instant answer failed; the model answers instead")
        return None
    return None


# --- the conversation itself ------------------------------------------------------------
#
# "What did you say?" and "Did you get my last message?" are answered from the conversation's
# own record (the turns table, history.py's rows), which holds what was said: a model asked
# them goes looking through transcripts and his accounts instead.

_REPEAT = re.compile(r"^(?:sorry |huh |what |pardon )?(?:what did you (?:just )?say|what was it you (?:just )?said|"
                     r"say that again|say it again|repeat that|repeat it|repeat that again|come again)(?: please)?$")
_GOT_MINE = re.compile(r"^(?:did|have) you (?:get|got|receive|received|see|hear|heard) (?:my|the) last "
                       r"(?:message|text|question|thing i said|one)(?: i sent)?$")
REPEAT_WITHIN = 600     # what he can mean by "what did you just say"
MINE_WITHIN = 1800


def _said_text(role: str, text: str) -> str:
    text = re.sub(r"\s*\[(?:interrupted|on the iphone)\]", "", (text or "").strip(), flags=re.I).strip()
    if role == "late":
        text = text.partition(" -> ")[2].strip()
    if not text or text.startswith("[") or text.startswith("("):
        return ""
    return text


def _clip(text: str, words: int = 40) -> str:
    parts = text.split()
    if len(parts) <= words:
        return text
    first = re.match(r"(.+?[.!?])(?:\s|$)", text)
    if first and len(first.group(1).split()) <= words:
        return first.group(1)
    return " ".join(parts[:words]).rstrip(",;:") + "."


def about_talk(heard: str, rows, now: float | None = None) -> dict | None:
    """{"say", "kind"} for a question about the conversation itself, from its rows ((when,
    role, text), oldest first, as voice_server's turns_since gives them), else None."""
    try:
        text = clean(heard)
        now = time.time() if now is None else float(now)
        rows = list(rows or [])
        if _REPEAT.match(text):
            for at, role, said in reversed(rows):
                if now - at > REPEAT_WITHIN:
                    break
                if role in ("assistant", "said", "late") and (line := _said_text(role, said)):
                    return {"kind": "repeat", "say": line}
            return {"kind": "repeat", "say": "I haven't said anything in the last ten minutes."}
        if _GOT_MINE.match(text):
            mine = [(at, t.strip()) for at, role, t in rows if role == "user" and now - at <= MINE_WITHIN and (t or "").strip()]
            if mine and clean(mine[-1][1]) == text:
                mine.pop()          # the question itself, already in the record
            if mine:
                return {"kind": "got_mine", "say": f"Yes. The last one I got from you was: {_clip(mine[-1][1])}"}
            return {"kind": "got_mine", "say": "Nothing from you has come through in the last half hour."}
    except Exception:  # only saves time; anything odd goes to the model
        log.exception("answer about the conversation failed; the model answers instead")
        return None
    return None


# --- selftest -------------------------------------------------------------------------

def _at(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=HOME).timestamp()


NOW = _at(2026, 11, 12, 20, 44)          # a Thursday evening, after sunset
MORNING = _at(2026, 11, 12, 9, 5)        # the same day, before the high and before sunset
CLOCKS = {"evening": NOW, "morning": MORNING, "six": _at(2026, 11, 12, 18, 50), "noon": _at(2026, 11, 12, 12, 0),
          "midnight": _at(2026, 11, 13, 0, 0), "seven": _at(2026, 11, 12, 7, 0), "five past": _at(2026, 11, 12, 7, 5),
          "christmas": _at(2026, 12, 25, 10, 0), "boxing day": _at(2026, 12, 26, 10, 0),
          "july": _at(2026, 7, 3, 10, 0)}


def _fixture(now: float, age: float = 300) -> dict:
    """A live.json as live.py writes it, read `age` seconds before `now`."""
    at = now - age
    day = datetime.fromtimestamp(now, HOME).replace(minute=0, second=0, microsecond=0)
    hours = [{"at": (day + timedelta(hours=k)).timestamp(), "temp_f": 70 - k, "rain_chance": 10 + 5 * (k % 3),
              "desc": "partly cloudy"} for k in range(0, 30)]
    return {"at": at,
            "weather": {"at": at, "place": "Houston", "date": datetime.fromtimestamp(now, HOME).date().isoformat(),
                        "now": {"temp_f": 72.4, "feels_f": 74, "desc": "Partly cloudy", "wind_mph": 8, "humidity": 60},
                        "today": {"high_f": 78, "low_f": 61, "rain_chance": 20, "desc": "partly cloudy"},
                        "tomorrow": {"high_f": 81.6, "low_f": 64, "rain_chance": 70, "desc": "thunderstorms"},
                        "sunrise": "6:52 AM", "sunset": "5:24 PM",
                        "sunrise_tomorrow": "6:53 AM", "sunset_tomorrow": "5:23 PM", "hours": hours},
            "truck": {"at": at}, "calendar": {"at": at}, "presence": {"at": at}}


# (what he said, the kind, the line said, and for a timer its seconds and ringing line).
# Each is answered at NOW unless a clock is named, against _fixture(NOW) unless the data is
# named: "stale" (read 25 minutes ago), "hot" (feels much hotter), "raining", "springfield" (the
# forecast's town is not the one he names), "yesterday" (read before midnight), "none" (no file).
CASES = [
    # the time
    ("What time is it?", "time", "It's eight forty-four."),
    ("Sunday, what time is it?", "time", "It's eight forty-four."),
    ("Sunday. What time is it?", "time", "It's eight forty-four."),
    ("Hey Sunday, what's the time?", "time", "It's eight forty-four."),
    ("Sunday Sunday, what time is it?", "time", "It's eight forty-four."),
    ("What time is it, Sunday?", "time", "It's eight forty-four."),
    ("Can you tell me what time it is?", "time", "It's eight forty-four."),
    ("Got the time?", "time", "It's eight forty-four."),
    ("Time is it?", "time", "It's eight forty-four."),
    ("What time is it right now", "time", "It's eight forty-four."),
    ("What time is it?", "time", "It's six fifty.", {"clock": "six"}),
    ("What time is it?", "time", "It's noon.", {"clock": "noon"}),
    ("What time is it?", "time", "It's midnight.", {"clock": "midnight"}),
    ("What time is it?", "time", "It's seven o'clock.", {"clock": "seven"}),
    ("What time is it?", "time", "It's seven oh five.", {"clock": "five past"}),
    ("What time is it in Tokyo?", "time", "It's eleven forty-four a.m. on Friday in Tokyo."),
    ("What time is it in London right now?", "time", "It's two forty-four a.m. on Friday in London."),
    ("What time is it in New York?", "time", "It's nine forty-four p.m. in New York."),
    ("What time is it in Houston?", "time", "It's eight forty-four in Houston."),
    ("What time is it on the West Coast?", "time", "It's six forty-four p.m. on the West Coast."),
    # the date
    ("What day is it?", "date", "It's Thursday, November twelfth."),
    ("What day is it today?", "date", "It's Thursday, November twelfth."),
    ("What's the date today?", "date", "It's Thursday, November twelfth."),
    ("What's today's date?", "date", "It's Thursday, November twelfth."),
    ("What day of the week is it today?", "date", "It's Thursday."),
    ("What year is it?", "date", "It's twenty twenty-six."),
    ("Is today Friday?", "date", "No, it's Thursday."),
    ("Is it Thursday?", "date", "Yes, it's Thursday."),
    ("What day is it tomorrow?", "date", "Tomorrow is Friday, November thirteenth."),
    ("What's tomorrow's date?", "date", "Tomorrow is Friday, November thirteenth."),
    ("What day of the week is Christmas this year?", "date", "Christmas is on a Friday this year."),
    ("What day is Christmas on next year?", "date", "Christmas is on a Saturday next year."),
    ("What day of the week is Halloween this year?", "date", "Halloween was on a Saturday this year."),
    ("How many days until Thanksgiving?", "date", "Fourteen days until Thanksgiving."),
    ("How many days until Christmas?", "date", "Forty-three days until Christmas."),
    ("How many days till New Year's?", "date", "Fifty days until New Year's Day."),
    ("How many days until July 4th?", "date", "Two hundred thirty-four days until the Fourth of July."),
    ("How many days until the Fourth of July?", "date", "The Fourth of July is tomorrow.", {"clock": "july"}),
    ("How many days until Halloween?", "date", "Three hundred fifty-three days until Halloween."),
    ("How many days until Valentine's Day?", "date", "Ninety-four days until Valentine's Day."),
    ("How many days until Christmas?", "date", "Christmas is today.", {"clock": "christmas"}),
    ("How many days until Christmas?", "date", "Three hundred sixty-four days until Christmas.",
     {"clock": "boxing day"}),
    ("When is Thanksgiving this year?", "date", "Thanksgiving is Thursday, November twenty-sixth."),
    ("When is Thanksgiving next year?", "date", "Thanksgiving next year is Thursday, November twenty-fifth."),
    ("When is Easter?", "date", "Easter next year is Sunday, March twenty-eighth."),
    ("When is Mother's Day?", "date", "Mother's Day next year is Sunday, May ninth."),
    ("How many days until December 25th?", "date", "Forty-three days until December twenty-fifth."),
    ("What day of the week is December twenty fifth?", "date", "December twenty-fifth is on a Friday this year."),
    ("How many days until Saturday?", "date", "Two days until Saturday."),
    # arithmetic
    ("What's two plus two?", "math", "Four."),
    ("Sunday, what is two plus two?", "math", "Four."),
    ("What's seventeen times three?", "math", "Fifty-one."),
    ("What's the square root of five hundred?", "math", "About twenty-two point three six."),
    ("What's fifteen percent of eighty?", "math", "Twelve."),
    ("What's 20% of 45?", "math", "Nine."),
    ("What's a hundred and twenty divided by seven?", "math", "About seventeen point one four."),
    ("What is 7 divided by 2", "math", "Three point five."),
    ("What's 2 to the 10th power?", "math", "One thousand twenty-four."),
    ("What is two to the power of ten?", "math", "One thousand twenty-four."),
    ("What's nine squared?", "math", "Eighty-one."),
    ("What's three cubed?", "math", "Twenty-seven."),
    ("What's the square root of 144?", "math", "Twelve."),
    ("What's 2 plus the square root of 9?", "math", "Five."),
    ("What is 2 to the 3rd?", "math", "Eight."),
    ("What's 1,250 times 4?", "math", "Five thousand."),
    ("What's 5 - 8?", "math", "Negative three."),
    ("What's ten minus twelve?", "math", "Negative two."),
    ("What's 2 + 3 * 4?", "math", "Fourteen."),
    ("What's one divided by three?", "math", "About zero point three three."),
    ("What is 3.5 times 2", "math", "Seven."),
    ("What is twelve multiplied by twelve?", "math", "One hundred forty-four."),
    ("What's 1000 divided by 7?", "math", "About one hundred forty-two point eight six."),
    ("What's 100000 divided by 7?", "math", "About fourteen thousand two hundred eighty-six."),
    ("What's ten over four?", "math", "Two point five."),
    # units
    ("How many ounces in a cup?", "convert", "Eight fluid ounces."),
    ("How many ounces are in a pound?", "convert", "Sixteen ounces."),
    ("How many feet in a mile?", "convert", "Five thousand two hundred eighty feet."),
    ("How many tablespoons in a quarter cup?", "convert", "Four tablespoons."),
    ("How many teaspoons are in a tablespoon?", "convert", "Three teaspoons."),
    ("How many cups in a gallon?", "convert", "Sixteen cups."),
    ("How many cups is a quart?", "convert", "Four cups."),
    ("How many tablespoons in half a cup?", "convert", "Eight tablespoons."),
    ("How many grams in a pound?", "convert", "About four hundred fifty-four grams."),
    ("How many milliliters in a cup?", "convert", "About two hundred thirty-seven milliliters."),
    ("How many centimeters in an inch?", "convert", "Two point five four centimeters."),
    ("How many seconds in a day?", "convert", "Eighty-six thousand four hundred seconds."),
    ("Convert seventy degrees Fahrenheit to Celsius.", "convert",
     "Seventy degrees Fahrenheit is about twenty-one point one degrees Celsius."),
    ("What's 100 Celsius in Fahrenheit?", "convert",
     "One hundred degrees Celsius is two hundred twelve degrees Fahrenheit."),
    ("What is 350 degrees in Celsius?", "convert",
     "Three hundred fifty degrees Fahrenheit is about one hundred seventy-six point seven degrees Celsius."),
    ("What's minus forty Celsius in Fahrenheit?", "convert",
     "Negative forty degrees Celsius is negative forty degrees Fahrenheit."),
    ("What's 32 F in C?", "convert", "Thirty-two degrees Fahrenheit is zero degrees Celsius."),
    ("Convert 5 miles to kilometers", "convert", "Five miles is about eight point zero five kilometers."),
    ("What's 10 kilograms in pounds?", "convert", "Ten kilograms is about twenty-two pounds."),
    ("How many cups is 3 pints?", "convert", "Six cups."),
    ("2 liters is how many cups?", "convert", "Two liters is about eight point four five cups."),
    # the weather
    ("What's the weather like in Houston right now?", "weather", "It's seventy-two degrees and partly cloudy."),
    ("What's the weather in Springfield?", "weather", "It's seventy-two degrees and partly cloudy.", {"data": "springfield"}),
    ("What's the weather in Houston?", "weather", "It's seventy-two degrees and partly cloudy.", {"data": "springfield"}),
    ("Is it going to rain today?", None, None, {"data": "yesterday"}),
    ("What's the temperature?", "weather", "It's seventy-two degrees.", {"data": "yesterday"}),
    ("What's the weather?", "weather", "It's seventy-two degrees and partly cloudy."),
    ("What's the weather?", "weather", "It's seventy-two degrees and partly cloudy. The high today is seventy-eight.",
     {"clock": "morning"}),
    ("What's the temperature outside?", "weather", "It's seventy-two degrees."),
    ("How hot is it outside?", "weather", "It's seventy-two degrees."),
    ("How cold is it?", "weather", "It's ninety-one degrees, but it feels like one hundred two.", {"data": "hot"}),
    ("What's the weather going to be like tomorrow?", "weather",
     "Thunderstorms tomorrow, with a high of eighty-two and a low of sixty-four. There's a seventy percent chance of "
     "rain."),
    ("What's the weather today?", "weather",
     "Partly cloudy today, with a high of seventy-eight and a low of sixty-one. There's a twenty percent chance of "
     "rain."),
    ("What's the high tomorrow?", "weather", "Tomorrow's high is eighty-two, and the low is sixty-four."),
    ("Is it going to rain today?", "weather", "Probably not, just a twenty percent chance today."),
    ("Is it going to rain tomorrow?", "weather", "Probably, there's a seventy percent chance of rain tomorrow."),
    ("Is it gonna rain today?", "weather", "Yes, there's light rain right now.", {"data": "raining"}),
    ("Is it raining?", "weather", "No, it's partly cloudy right now."),
    ("What time is sunset?", "weather", "Sunset was at five twenty-four."),
    ("What time is sunset?", "weather", "Sunset is at five twenty-four.", {"clock": "morning"}),
    ("What time is sunset tomorrow?", "weather", "Sunset tomorrow is at five twenty-three."),
    ("What time is sunrise?", "weather", "Sunrise tomorrow is at six fifty-three."),
    ("When does the sun come up tomorrow?", "weather", "Sunrise tomorrow is at six fifty-three."),
    # timers
    ("Set a timer for 5 minutes", "timer", "Five-minute timer started.",
     {"timer": (300, "Your five-minute timer is done.")}),
    ("Sunday, set a timer for five minutes.", "timer", "Five-minute timer started.",
     {"timer": (300, "Your five-minute timer is done.")}),
    ("Timer for 30 seconds", "timer", "Thirty-second timer started.",
     {"timer": (30, "Your thirty-second timer is done.")}),
    ("Set a 10 minute timer", "timer", "Ten-minute timer started.", {"timer": (600, "Your ten-minute timer is done.")}),
    ("Set a 10-minute timer.", "timer", "Ten-minute timer started.",
     {"timer": (600, "Your ten-minute timer is done.")}),
    ("Set a timer for an hour and a half", "timer", "Timer started for an hour and a half.",
     {"timer": (5400, "Your timer for an hour and a half is done.")}),
    ("Set a timer for one hour and twenty minutes", "timer", "Timer started for one hour and twenty minutes.",
     {"timer": (4800, "Your timer for one hour and twenty minutes is done.")}),
    ("Set a timer for two and a half minutes", "timer", "Timer started for two and a half minutes.",
     {"timer": (150, "Your timer for two and a half minutes is done.")}),
    ("Set a timer for half an hour", "timer", "Thirty-minute timer started.",
     {"timer": (1800, "Your thirty-minute timer is done.")}),
    ("Start a timer for 90 seconds", "timer", "Ninety-second timer started.",
     {"timer": (90, "Your ninety-second timer is done.")}),
    ("Set a pasta timer for 12 minutes", "timer", "Twelve-minute pasta timer started.",
     {"timer": (720, "Your pasta timer is done.")}),
    ("Set a timer for ten minutes for the eggs", "timer", "Ten-minute eggs timer started.",
     {"timer": (600, "Your eggs timer is done.")}),
    ("Can you set a timer for 2 hours please", "timer", "Two-hour timer started.",
     {"timer": (7200, "Your two-hour timer is done.")}),
    ("Cancel the timer", "cancel_timer", "Timer canceled."),
    ("Stop the timer.", "cancel_timer", "Timer canceled."),
    ("Cancel my timers", "cancel_timer", "Timers canceled."),
    ("Cancel all timers", "cancel_timer", "Timers canceled."),
    ("Turn off the timer", "cancel_timer", "Timer canceled."),
    ("Cancel the pasta timer", "cancel_timer", "Pasta timer canceled."),
    ("Turn the timer off", "cancel_timer", "Timer canceled."),
    ("Set a new timer for 5 minutes", "timer", "Five-minute timer started.",
     {"timer": (300, "Your five-minute timer is done.")}),

    # Near misses: each must go to the model.
    ("What time is the meeting?", None, None),
    ("What time does Target close?", None, None),
    ("What time is it in Tokyo and London?", None, None),
    ("What time is it in Georgia?", None, None),
    ("What time is it there?", None, None),
    ("What time is it in Paris, Texas?", None, None),
    ("I was just thinking about how late it is, what time is it?", None, None),
    ("So I told him what time is it supposed to start and he didn't know", None, None),
    ("What time is it? Also what's the weather?", None, None),
    ("Set up a meeting at 11 AM with Hillside on my Apple calendar", None, None),
    ("What day is my dentist appointment?", None, None),
    ("How many days until my birthday?", None, None),
    ("How many days until Thursday?", None, None),
    ("What's on my calendar today?", None, None),
    ("When is the next Astros game?", None, None),
    ("Add two plus two to my notes", None, None),
    ("What's two plus?", None, None),
    ("1/4", None, None),
    ("What's five?", None, None),
    ("What's 10 divided by 0?", None, None),
    ("What's the square root of negative four?", None, None),
    ("What's 15 percent?", None, None),
    ("What's the square root of 3 squared plus 4 squared?", None, None),
    ("What's 15 percent of 80 plus 5?", None, None),
    ("What's 20 percent tip on 45 dollars?", None, None),
    ("What is two plus two plus my age?", None, None),
    ("What's 9 to the power of 99?", None, None),
    ("How many cups of flour in a pound?", None, None),
    ("How many grams in a cup?", None, None),
    ("How many ounces in an ounce?", None, None),
    ("How many miles to Dallas?", None, None),
    ("How many people live in Houston?", None, None),
    ("Convert 5 miles to Celsius", None, None),
    ("What's the weather on Mars?", None, None),
    ("What's the weather in Paris?", None, None),
    ("What's the weather like this weekend?", None, None),
    ("What's the weather going to be like tonight?", None, None),
    ("What will the weather be like at my mom's house tomorrow?", None, None),
    ("What's the weather?", None, None, {"data": "stale"}),
    ("What's the weather?", None, None, {"data": "none"}),
    ("Is it going to rain?", None, None, {"data": "stale"}),
    ("What time is sunset in Houston tomorrow, and what will the weather be like then?", None, None),
    ("Is it going to rain in Seattle tomorrow?", None, None),
    ("How hot is the sun?", None, None),
    ("Remind me in 5 minutes", None, None),
    ("Remind me in five minutes to check the oven", None, None),
    ("Set a timer", None, None),
    ("Set a timer for 5", None, None),
    ("Set a timer for 5 PM", None, None),
    ("Set a timer for 30 hours", None, None),
    ("How much time is left on the timer?", None, None),
    ("Is the timer done?", None, None),
    ("Set an alarm for seven", None, None),
    ("Set a pizza timer", None, None),
    ("Set a timer for 5 minutes to check the oven", None, None),
    ("Cancel the five minute timer", None, None),
    ("Turn the timer", None, None),
    ("Set a timer for 5 minutes and then text Alex", None, None),
    ("Stop", None, None),
    ("Cancel my meeting", None, None),
    ("Monday, what's the weather?", None, None),
    ("Is it Friday yet?", None, None),
    ("Sunday", None, None),
    ("", None, None),
]


def _data_for(tmp: Path, now: float, which: str | None) -> Path:
    d = tmp / f"{which or 'fresh'}-{int(now)}"
    if d.exists() or which == "none":
        return d
    d.mkdir(parents=True)
    live = _fixture(now, age=25 * 60 if which == "stale" else 300)
    if which == "hot":
        live["weather"]["now"].update(temp_f=91, feels_f=102, desc="sunny")
    if which == "raining":
        live["weather"]["now"]["desc"] = "Light rain"
    if which == "springfield":
        live["weather"]["place"] = "Springfield"
    if which == "yesterday":
        live["weather"]["date"] = (datetime.fromtimestamp(now, HOME).date() - timedelta(days=1)).isoformat()
    (d / "live.json").write_text(json.dumps(live))
    return d


def _talk_cases() -> tuple:
    """about_talk() on a made-up conversation: (failures, cases, cases it answers)."""
    now = 1_800_000_000.0
    rows = [(now - 900, "user", "What's the weather tomorrow?"), (now - 899, "assistant", "Overcast, a high of seventy-four."),
            (now - 120, "user", "Who wrote Pride and Prejudice?"), (now - 118, "assistant", "Jane Austen."),
            (now - 5, "user", "What did you just say?")]
    cases = [
        ("What did you just say?", rows, "Jane Austen."),
        ("Sorry, say that again.", rows + [(now - 3, "said", "Your timer is done.")], "Your timer is done."),
        ("Can you repeat that?", rows[:2], "I haven't said anything in the last ten minutes."),
        ("What did you say?", [(now - 60, "late", "the deploys -> Both deploys went out.")], "Both deploys went out."),
        ("What did you say?", [(now - 60, "assistant", "Six minutes. [interrupted]")], "Six minutes."),
        ("Did you get my last message?", rows[:4] + [(now - 1, "user", "Did you get my last message?")],
         "Yes. The last one I got from you was: Who wrote Pride and Prejudice?"),
        ("Did you get my last message?", [(now - 2000, "user", "Is it raining?"), (now - 1999, "assistant", "No.")],
         "Nothing from you has come through in the last half hour."),
        ("What did you say about the truck?", rows, None),
        ("What did he say?", rows, None),
        ("Did you get my last email?", rows, None),
    ]
    bad = 0
    for heard, given, want in cases:
        got = about_talk(heard, given, now=now)
        said = got and got.get("say")
        if said != want or (said and spoken.form(said) != said):
            bad += 1
            print(f"FAIL  talk {heard!r}: {said!r} != {want!r}")
    return bad, len(cases), sum(1 for c in cases if c[2])


def selftest() -> int:
    bad, times = 0, []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for case in CASES:
            heard, kind, line = case[:3]
            opts = case[3] if len(case) > 3 else {}
            now = CLOCKS[opts.get("clock", "evening")]
            data = _data_for(tmp, now, opts.get("data"))
            start = time.perf_counter()
            got = answer(heard, now=now, data_dir=data)
            times.append(time.perf_counter() - start)
            problems = []
            if kind is None:
                if got is not None:
                    problems.append(f"wanted None, got {got}")
            elif got is None:
                problems.append("got None")
            else:
                if got.get("kind") != kind:
                    problems.append(f"kind {got.get('kind')!r}, wanted {kind!r}")
                if got.get("say") != line:
                    problems.append(f"said {got.get('say')!r}\n        wanted {line!r}")
                elif spoken.form(line) != line:
                    problems.append(f"spoken.py would change it to {spoken.form(line)!r}")
                if "timer" in opts:
                    want = {"seconds": opts["timer"][0], "line": opts["timer"][1]}
                    have = {k: got.get("timer", {}).get(k) for k in want}
                    if have != want:
                        problems.append(f"timer {have}, wanted {want}")
                if kind == "cancel_timer" and got.get("cancel_timers") is not True:
                    problems.append("no cancel_timers")
            if problems:
                bad += 1
                print(f"FAIL  {heard!r}: " + "; ".join(problems))
    talk_bad, talk_total, talk_answered = _talk_cases()
    bad += talk_bad
    total = len(CASES) + talk_total
    positives = sum(1 for c in CASES if c[1]) + talk_answered
    times.sort()
    print(f"{total - bad}/{total} cases pass ({positives} answered, {total - positives} left to the model); "
          f"answer() median {times[len(times) // 2] * 1000:.3f} ms, slowest {times[-1] * 1000:.3f} ms")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    if len(sys.argv) > 2 and sys.argv[1] == "say":
        print(json.dumps(answer(" ".join(sys.argv[2:])), indent=2))
        sys.exit(0)
    print(__doc__)
