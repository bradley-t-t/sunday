"""The drive briefing's words, from what its sources gave."""
import datetime

from constants.briefings.BriefingConfig import TOWN

RANGE_LOW_MILES = 50

WMO = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy",
    45: "foggy", 48: "foggy",
    51: "drizzling", 53: "drizzling", 55: "drizzling",
    56: "drizzling", 57: "drizzling",
    61: "raining", 63: "raining", 65: "raining",
    66: "raining", 67: "raining",
    71: "snowing", 73: "snowing", 75: "snowing", 77: "snowing",
    80: "raining", 81: "raining", 82: "raining",
    85: "snowing", 86: "snowing",
    95: "stormy", 96: "stormy", 99: "stormy",
}
PRECIP = set(range(51, 68)) | set(range(71, 78)) | set(range(80, 87)) | {95, 96, 99}
SNOW = set(range(71, 78)) | {85, 86}
STORM = {95, 96, 99}


def _deg(value):
    if value is None:
        return None
    return int(round(float(value)))


def weather_sentence(w, now=None):
    if not w or w.get("temp") is None:
        return ""
    now = now or datetime.datetime.now()
    temp, code = _deg(w["temp"]), w.get("code")
    cond = WMO.get(code, None)
    if cond:
        line = "It's %d and %s in %s" % (temp, cond, TOWN["place"])
    else:
        line = "It's %d in %s" % (temp, TOWN["place"])
    raining_now = code in PRECIP
    likely = w.get("daily_code")
    pop = w.get("pop") or 0
    if not raining_now and (pop >= 50 or likely in PRECIP):
        if likely in STORM or (likely is None and pop >= 50):
            extra = "storms" if likely in STORM else "rain"
        elif likely in SNOW:
            extra = "snow"
        else:
            extra = "rain"
        line += ", with %s likely" % extra
    line += "."
    high, low = _deg(w.get("high")), _deg(w.get("low"))
    if now.hour < 16 and high is not None:
        line += " The high is %d." % high
    elif low is not None:
        line += " Overnight, a low of %d." % low
    return line


def _when(dt, now):
    """A time worth saying: '9 this morning', '12:30', 'noon', '6 this evening'."""
    if dt.date() != now.date():
        return dt.strftime("%A")
    minute = dt.minute
    hour24 = dt.hour
    if hour24 == 12 and minute == 0:
        return "noon"
    if hour24 == 0 and minute == 0:
        return "midnight"
    hour = (hour24 % 12) or 12
    if hour24 < 12:
        part = "this morning"
    elif hour24 < 17:
        part = "this afternoon"
    else:
        part = "this evening"
    if minute:
        return "%d:%02d %s" % (hour, minute, part)
    return "%d %s" % (hour, part)


def _in_progress_or_next(events, now):
    """The first two events still worth saying: all-day, started in the last 20 minutes, or later."""
    soon = []
    grace = now - datetime.timedelta(minutes=20)
    for e in events or []:
        if e.get("allday"):
            soon.append(e)
            continue
        start = e["start"]
        if start >= grace:
            soon.append(e)
    return soon[:2]


def events_sentence(events, now):
    if not events:
        return ""
    bits = []
    for e in events:
        title = e["title"].rstrip(".")
        if e.get("allday"):
            bits.append(title)
        elif e["start"] <= now:
            bits.append("%s now" % title)
        else:
            bits.append("%s at %s" % (title, _when(e["start"], now)))
    if len(bits) == 1:
        if events[0].get("allday"):
            return "Today, %s." % bits[0]
        if events[0]["start"] <= now:
            return "%s is on now." % events[0]["title"].rstrip(".")
        return "Next up, %s." % bits[0]
    return "Next up, %s, then %s." % (bits[0], bits[1])


def _overdue_phrase(lead, today):
    days = (today - lead["due"]).days
    name = lead["name"]
    if days <= 0:
        return "%s's follow-up is due today" % name
    if days == 1:
        return "%s's follow-up was due yesterday" % name
    words = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}
    n = words.get(days, str(days))
    return "%s's follow-up is %s days overdue" % (name, n)


def leads_sentence(leads, today):
    if not leads:
        return ""
    leads = leads[:2]
    if len(leads) == 1:
        return _overdue_phrase(leads[0], today) + "."
    a = _overdue_phrase(leads[0], today)
    b = _overdue_phrase(leads[1], today)
    # "X's follow-up is due today, and Y's is two days overdue."
    b_short = b.split("'s follow-up ", 1)
    if len(b_short) == 2:
        return "%s, and %s's %s." % (a, leads[1]["name"], b_short[1])
    return "%s, and %s." % (a, b)


def mail_sentence(mail):
    mail = [m for m in (mail or []) if m.get("important")][:2]
    if not mail:
        return ""
    def who(m):
        return m["name"].split("(")[0].strip() or m["email"]
    if len(mail) == 1:
        return "There's a new email from %s." % who(mail[0])
    return "There's a new email from %s, and one from %s." % (who(mail[0]), who(mail[1]))


def truck_notable(truck):
    if not truck or not truck.get("ok"):
        return False
    if truck.get("low_tires"):
        return True
    rng = truck.get("range_miles")
    return rng is not None and rng <= RANGE_LOW_MILES


def truck_sentence(truck):
    if not truck_notable(truck):
        return ""
    bits = []
    low = truck.get("low_tires") or []
    if low:
        bits.append("The %s tire%s low" % (" and ".join(low), "s are" if len(low) > 1 else " is"))
    rng = truck.get("range_miles")
    if rng is not None and rng <= RANGE_LOW_MILES:
        bits.append("there's about %d miles of range left" % rng)
    if not bits:
        return ""
    if len(bits) == 1:
        return bits[0][0].upper() + bits[0][1:] + "."
    return bits[0] + ", and " + bits[1] + "."


def _named_in_events(leads, events):
    titles = " ".join(e.get("title", "") for e in events or []).lower()
    leftover = []
    for lead in leads or []:
        name = (lead.get("name") or "").lower()
        if name and name in titles:
            continue
        leftover.append(lead)
    return leftover


def compose(now=None, weather_data=None, events=None, leads=None, mail=None, truck=None):
    """The spoken briefing, one or two short sentences each, under about 30 seconds."""
    now = now or datetime.datetime.now()
    today = now.date()
    parts = []
    parts.append(weather_sentence(weather_data, now))
    upcoming = _in_progress_or_next(events, now)
    parts.append(events_sentence(upcoming, now))
    # A due follow-up already named as an upcoming event does not need repeating.
    leftover = _named_in_events(leads, upcoming)
    parts.append(leads_sentence(leftover, today))
    parts.append(mail_sentence(mail))
    parts.append(truck_sentence(truck))
    text = " ".join(p for p in parts if p).strip()
    return text or "Nothing special to report."
