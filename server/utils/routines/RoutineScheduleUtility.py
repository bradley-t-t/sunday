"""When a routine runs: five crontab fields or a systemd calendar in plain words, and when crontab fields fire next."""
import re
import time

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def _field(spec, lo, hi):
    """The values one crontab field allows, as a set."""
    out = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            step = max(1, int(s))
        if part in ("*", ""):
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
            if step > 1:
                b = hi
        out.update(range(a, b + 1, step))
    if hi == 7 and 7 in out:   # day of week: 7 is Sunday too
        out.discard(7)
        out.add(0)
    return out


def next_run(fields, now=None):
    """When five crontab fields fire next, in seconds since 1970 (None past eight days)."""
    try:
        mins, hours = _field(fields[0], 0, 59), _field(fields[1], 0, 23)
        dom, mon, dow = _field(fields[2], 1, 31), _field(fields[3], 1, 12), _field(fields[4], 0, 7)
    except ValueError:
        return None
    dom_any, dow_any = fields[2] == "*", fields[4] == "*"
    t = int((now or time.time()) // 60 + 1) * 60
    end = t + 8 * 86400
    while t < end:
        lt = time.localtime(t)
        if lt.tm_mon in mon and lt.tm_hour in hours and lt.tm_min in mins:
            wd = (lt.tm_wday + 1) % 7
            if dom_any and dow_any:
                day = True
            elif dom_any:
                day = wd in dow
            elif dow_any:
                day = lt.tm_mday in dom
            else:
                day = lt.tm_mday in dom or wd in dow
            if day:
                return t
            t += ((23 - lt.tm_hour) * 60 + (60 - lt.tm_min)) * 60
            continue
        if lt.tm_hour not in hours:
            t += (60 - lt.tm_min) * 60
        else:
            t += 60
    return None


def _clock(h, m=0):
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d} {suffix}" if m else f"{h12} {suffix}"


def _and(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _days(spec):
    if spec == "*":
        return ""
    d = sorted(_field(spec, 0, 7))
    if d == [1, 2, 3, 4, 5]:
        return "Weekdays"
    if d == [0, 6]:
        return "Weekends"
    if d == [1, 2, 3, 4, 5, 6]:
        return "Monday to Saturday"
    if len(d) == 1:
        return DAYS[d[0]] + "s"
    return _and(SHORT[x] for x in d)


def say_schedule(fields):
    """Five crontab fields in a few plain words."""
    m, h, dom, mon, dow = fields
    days = _days(dow)
    try:
        mins = sorted(_field(m, 0, 59))
        hours = sorted(_field(h, 0, 23))
    except ValueError:
        return " ".join(fields)
    if dom != "*" or mon != "*":
        when = f"On day {dom}" + ("" if mon == "*" else f" of month {mon}")
        if len(mins) == 1 and len(hours) == 1:
            return f"{when} at {_clock(hours[0], mins[0])}"
        return when
    on_days = f", {days.lower() if days in ('Weekdays', 'Weekends') else days}" if days else ""
    if len(mins) > 1:
        gaps = {b - a for a, b in zip(mins, mins[1:])}
        if len(gaps) == 1 and (60 - mins[-1] + mins[0]) in gaps:
            base = f"Every {gaps.pop()} minutes"
        elif len(mins) == 2:
            base = "Twice an hour"
        else:
            base = f"{len(mins)} times an hour"
        if h == "*":
            return base + on_days
        if len(hours) > 1 and hours == list(range(hours[0], hours[-1] + 1)):
            span = f"{_clock(hours[0])} to {_clock((hours[-1] + 1) % 24)}"
            return f"{base}, {span}" + on_days
        return f"{base} at {_and(_clock(x) for x in hours)}"
    minute = mins[0]
    if h == "*":
        base = "Every hour" + (f" at :{minute:02d}" if minute else "")
        return base + on_days
    if len(hours) == 1:
        return f"{days or 'Every day'} at {_clock(hours[0], minute)}"
    if len(hours) > 1 and minute == 0 and len({b - a for a, b in zip(hours, hours[1:])}) == 1 \
            and hours[0] == 0 and 24 % (hours[1] - hours[0]) == 0:
        return f"Every {hours[1] - hours[0]} hours"
    times = _and(_clock(x, minute) for x in hours)
    return f"{days or 'Every day'} at {times}"


def _say_span(s):
    m = re.match(r"(?:(\d+)h)?\s*(?:(\d+)min)?\s*(?:(\d+)s)?", s.replace(" ", ""))
    if not m or not any(m.groups()):
        return s
    h, mi, se = (int(x or 0) for x in m.groups())
    if h and not mi:
        return "hour" if h == 1 else f"{h} hours"
    if mi and not h:
        return "minute" if mi == 1 else f"{mi} minutes"
    if se and not h and not mi:
        return f"{se} seconds"
    return s


def _say_calendar(spec):
    words = {"hourly": "Every hour", "daily": "Every day at midnight", "weekly": "Every Monday at midnight",
             "monthly": "On the first of the month"}
    if spec.lower() in words:
        return words[spec.lower()]
    m = re.match(r"^(?:\*-\*-\*\s+)?(\*|[\d,/]+|\d+\.\.\d+):(\d{2}|\*/\d+|[\d,]+)(?::\d{2})?$", spec)
    if m:
        hour, minute = m.groups()
        if hour == "*" and minute.startswith("*/"):
            return f"Every {minute[2:]} minutes"
        if hour == "*" and minute.isdigit():
            return "Every hour" + (f" at :{minute}" if minute != "00" else "")
        if ".." in hour and minute.isdigit():
            a, b = (int(x) for x in hour.split(".."))
            return f"Every hour at :{minute}, {_clock(a)} to {_clock((b + 1) % 24)}"
        if "/" in hour:
            start, step = hour.split("/")
            return f"Every {step} hours" if start in ("*", "0", "00") else f"Every {step} hours from {_clock(int(start))}"
        if hour.isdigit() and minute.isdigit():
            return f"Every day at {_clock(int(hour), int(minute))}" if minute != "00" else f"Every day at {_clock(int(hour))}"
    return spec
