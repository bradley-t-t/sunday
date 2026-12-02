#!/usr/bin/env python3
"""Answers that need no model: the time, the date, a sum, a conversion, the weather, a timer.

A model's first word takes seconds to arrive, and some questions have exactly one right
answer that the Pi can work out in well under a millisecond: the clock says what time it
is, the calendar says how many days are left until Thanksgiving, arithmetic and the legal
size of a cup say how many tablespoons are in a quarter of one, and live.json (written by
live.py) holds the weather outside. answer() takes what he said and gives back the line to
speak, or None, which leaves the question to the model.

It is conservative on purpose. A wrong instant answer is worse than a slow right one, so
the whole utterance has to be one of these questions, said one of the ways listed here and in
the instant_* files, with nothing left over: "what time is the meeting", "what's the weather in
Paris" and "add two plus two to my notes" all come back None. The weather is answered only for home,
and only from a reading taken in the last twenty minutes.

Every line is written in words, the way spoken.py would leave it ("It's eight forty-four.",
"About twenty-two point three six."), so the voice reads it exactly as written and the
popup shows what was said. A timer comes back with the seconds and the line to say when it
rings; scheduling it, ringing it and cancelling it belong to the caller.

    python3 instant.py selftest            # instant_cases.py, against a fixed clock and weather
    python3 instant.py say "Sunday, what time is it?"
"""
import json
import logging
import re
import sys
import time
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:  # imported from another directory
    sys.path.append(str(HERE))
from instant_math import (  # noqa: E402, F401
    UNITS, _ALIASES, _ASK_MATH, _Bad, _FRACTION_WORDS, _HOW_MANY_LINK, _INCH, _OPERATORS, _OP_PATTERN, _OP_SAID,
    _OUNCE, _PLUS_FRACTION, _Sum, _TSP, _UNIT, _amount, _convert, _converted, _math, _math_tokens, _measure,
    _plus_fraction, _pow, _quantity, _resolve, _root, _skip_of, _unit_at)
from instant_weather import (  # noqa: E402, F401
    FRESH_S, HOME_PLACES, _RAINY, _W, _WEATHER_HEADS, _WEATHER_MOD, _WEATHER_MODS, _conditions, _day_weather,
    _desc, _f, _live_weather, _pct, _rain_chance, _raining, _rest_of_today, _sun, _sun_time, _weather,
    _weather_now, _weather_when)
from instant_cases import (  # noqa: E402, F401
    CASES, CLOCKS, MORNING, NOW, _at, _data_for, _fixture, _talk_cases, selftest)
from instant_words import (  # noqa: E402, F401
    HOME, MAX_CHARS, MONTHS, WEEKDAYS, _CLOSING, _CONTRACTIONS, _DIGIT, _FIGURE, _OPENING, _ORDINALS, _POLITE,
    _SCALES, _SMALL, _TENS, _clock, _data_dir, _day_said, _number, _rounded, _said, _whole, _whole_said, clean,
    spoken)

log = logging.getLogger("voice")

TIMER_MAX_S = 24 * 3600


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
    role, text), oldest first, as whose_voice's turns_since gives them), else None."""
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


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest(sys.modules[__name__]))
    if len(sys.argv) > 2 and sys.argv[1] == "say":
        print(json.dumps(answer(" ".join(sys.argv[2:])), indent=2))
        sys.exit(0)
    print(__doc__)
