"""The weather at home, answered from live.json: the part of InstantAnswerService.py that does."""
import json
import math
import re
from datetime import datetime, timedelta

from utils.instant_answers.instantAnswerHelpers import HOME, _clock, _data_dir, _whole, _whole_said, spoken

# What he calls home when he names it, beside the town live.json reads the weather for: the
# forecast is the Springfield one, and he asks for "the weather in Houston".
HOME_PLACES = ("houston",)
# A weather reading older than this may no longer be what it is like outside.
FRESH_S = 20 * 60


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


def _raining(nowish: dict, when: str | None) -> dict | None:
    """Is it raining."""
    if when not in (None, "now") or not _desc(nowish.get("desc")):
        return None
    desc = _desc(nowish["desc"])
    if _RAINY.search(desc):
        return {"say": f"Yes, there's {desc} right now.", "kind": "weather"}
    sky = _conditions(desc)
    return {"say": f"No, it's {desc} right now." if sky.startswith(" and ") else f"No, there's {desc} right now.",
            "kind": "weather"}


def _rain_chance(ask: str, when: str | None, weather: dict, nowish: dict, days: dict, now: float) -> dict | None:
    """Will it rain, and how likely it is."""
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


def _day_weather(ask: str, when: str, days: dict) -> dict | None:
    """The whole of today or tomorrow."""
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


def _weather_now(ask: str, when: str | None, nowish: dict, days: dict, local: datetime) -> dict | None:
    """The weather or the temperature now."""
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
        return _raining(nowish, when)
    if ask in ("rain", "rain_chance"):
        return _rain_chance(ask, when, weather, nowish, days, now)
    if when in ("today", "tomorrow") and (forecast or ask == "weather" or when == "tomorrow"):
        return _day_weather(ask, when, days)
    return _weather_now(ask, when, nowish, days, local)
