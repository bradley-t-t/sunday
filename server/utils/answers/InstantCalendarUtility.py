"""The date, a countdown and the day something falls on: the part of InstantAnswerService.py that reads the calendar."""
import re
from datetime import date, datetime, timedelta

from utils.answers.InstantAnswerUtility import HOME, MONTHS, WEEKDAYS, _ORDINALS, _day_said, spoken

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
# The days the speaker might count down to, each as the names used for it, how it is said, and its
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
    """The date a rule gives: in the year the speaker named, or the next one on or after today."""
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
            if days == 0:        # today, or a week from today: either is meant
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
