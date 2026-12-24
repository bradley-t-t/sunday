"""live.json's sections as the lines the voice model reads, tighter or roomier by the caps given."""

from datetime import date, datetime, timedelta

from services.watches import GarminService as garmin
from utils.pictures.LivePictureUtility import CT, _clock, _cut, _epoch, _fresh, _local, _num, _when

CAPS = [
    {"events": 5, "mail": 3, "sites": 3, "title": 60, "extras": True},
    {"events": 3, "mail": 2, "sites": 2, "title": 45, "extras": True},
    {"events": 2, "mail": 1, "sites": 1, "title": 32, "extras": False},
]


def _clock_on(day_iso, clock):
    """"5:24 PM" on a given day as epoch seconds, or None."""
    try:
        d = date.fromisoformat(day_iso)
        t = datetime.strptime(clock, "%I:%M %p").time()
        return datetime.combine(d, t, CT).timestamp()
    except (TypeError, ValueError):
        return None


def _weather_lines(w, now, caps) -> list:
    n = w.get("now") or {}
    lines = []
    if n.get("temp_f") is not None:
        head = "Weather in %s now: %d°F" % (w.get("place") or "town", n["temp_f"])
        if n.get("feels_f") is not None and abs(n["feels_f"] - n["temp_f"]) >= 3:
            head += " (feels like %d)" % n["feels_f"]
        head += "".join([", " + n["desc"] if n.get("desc") else "",
                         ", wind %d mph" % n["wind_mph"] if n.get("wind_mph") is not None else "",
                         ", humidity %d%%" % n["humidity"] if n.get("humidity") is not None else ""]) + "."
        lines.append(head)
    # Read just after midnight, the forecast's "today" is already yesterday.
    today, tomorrow, day_iso = w.get("today"), w.get("tomorrow"), w.get("date")
    sunrise_t = w.get("sunrise_tomorrow")
    if day_iso and _local(now).date().isoformat() != day_iso:
        today, tomorrow = tomorrow, None
        day_iso = _local(now).date().isoformat()
        sunrise, sunset, sunrise_t = w.get("sunrise_tomorrow"), w.get("sunset_tomorrow"), None
    else:
        sunrise, sunset = w.get("sunrise"), w.get("sunset")

    def day(name, d):
        if not isinstance(d, dict) or d.get("high_f") is None:
            return ""
        s = "%s: high %d, low %s" % (name, d["high_f"], d.get("low_f"))
        if d.get("rain_chance") is not None:
            s += ", %d%% chance of rain" % d["rain_chance"]
        return s + (", " + d["desc"] if d.get("desc") else "") + "."

    days = " ".join(x for x in (day("Today", today), day("Tomorrow", tomorrow)) if x)
    if days:
        lines.append(days)
    if caps["extras"]:
        rise, sets = _clock_on(day_iso, sunrise), _clock_on(day_iso, sunset)
        if rise and now < rise:
            sun = "Sunrise %s, sunset %s." % (sunrise, sunset)
        elif sets and now < sets:
            sun = "Sunset %s" % sunset + ("; sunrise tomorrow %s." % sunrise_t if sunrise_t else ".")
        elif sets:
            sun = "The sun set at %s" % sunset + ("; it rises tomorrow at %s." % sunrise_t if sunrise_t else ".")
        else:
            sun = ""
        hours = [h for h in w.get("hours") or [] if isinstance(h, dict) and _num(h.get("at")) is not None
                 and _num(h["at"]) >= now - 3600 and h.get("rain_chance") is not None]
        if hours:
            peak = max(hours, key=lambda h: h["rain_chance"])
            if peak["rain_chance"] >= 30:
                rain = "Rain chance peaks at %d%% around %s." % (peak["rain_chance"], _when(peak["at"], now))
            else:
                rain = "Rain unlikely in the next 24 hours."
        else:
            rain = ""
        if sun or rain:
            lines.append(" ".join(x for x in (sun, rain) if x))
    return lines


def _calendar_line(cal, now, caps) -> str:
    today = _local(now).date()
    tomorrow = today + timedelta(days=1)
    todays, tomorrows = [], []
    for e in cal.get("events") or []:
        start, end = _epoch(e.get("start")), _epoch(e.get("end"))
        if start is None:
            continue
        end = end if end is not None and end >= start else start
        title = _cut(e.get("title") or "(no title)", caps["title"])
        where = e.get("calendar") or ""
        tag = " (%s)" % where if where and where != "Work" else ""
        if caps["extras"] and e.get("location"):
            tag += " at " + _cut(e["location"], 30)
        if e.get("all_day"):
            # An all-day event covers its first day through the day its end falls just before.
            first, last = _local(start).date(), _local(max(start, end - 1)).date()
            if first <= today <= last:
                todays.append((start, "all day: " + title + tag))
            if first <= tomorrow <= last:
                tomorrows.append((start, "all day: " + title + tag))
            continue
        if end <= now:
            continue
        if _local(start).date() <= today:
            if start <= now:
                todays.append((start, "now until %s: %s%s" % (_clock(end), title, tag)))
            else:
                todays.append((start, "%s %s%s" % (_clock(start), title, tag)))
        elif _local(start).date() == tomorrow:
            tomorrows.append((start, "%s %s%s" % (_clock(start), title, tag)))

    def listed(items, none):
        if not items:
            return none
        items = [s for _, s in sorted(items, key=lambda x: x[0])]
        shown = items[:caps["events"]]
        more = len(items) - len(shown)
        return "; ".join(shown) + (" (and %d more)" % more if more else "")

    return "Calendar, rest of today: %s. Tomorrow (%s): %s." % (
        listed(todays, "nothing"), _local(now + 86400).strftime("%A"), listed(tomorrows, "nothing"))


def _mail_line(mail, now, caps) -> str:
    where = ", ".join(mail.get("accounts") or []) or "Apple Mail"
    scope = "%s inbox" % where
    if mail.get("not_read"):
        scope += "; %s mail not included" % " or ".join(mail["not_read"])
    s = "Mail (%s): %d unread" % (scope, mail.get("unread", 0))
    recent = [m for m in mail.get("recent") or [] if isinstance(m, dict)][:caps["mail"]]
    if recent:
        bits = []
        for m in recent:
            at = _epoch(m.get("at"))
            bits.append("%s, \"%s\"%s" % (_cut(m.get("from") or "someone", 30), _cut(m.get("subject") or "", caps["title"]),
                                          " (%s)" % _when(at, now) if at else ""))
        s += "; newest: " + "; ".join(bits)
    return s + "."


def _truck_line(t, now) -> str:
    bits = []
    at = _num(t.get("at"))
    head = "Truck: last reported %s" % _when(at, now) if at else "Truck: no report time known"
    state = []
    if t.get("running") is not None:
        state.append("running" if t["running"] else "off")
    if t.get("locked") is not None:
        state.append("locked" if t["locked"] else "unlocked")
    if state:
        bits.append(" and ".join(state) + " now")
    else:
        bits.append("whether it's locked or running isn't known now")
    if t.get("range_mi") is not None:
        r_at = _num(t.get("range_at"))
        bits.append("about %d miles of range%s" % (t["range_mi"], " as of %s" % _when(r_at, now) if r_at else ""))
    if t.get("fuel_pct") is not None:
        bits.append("%d%% fuel" % t["fuel_pct"])
    cmd = t.get("last_command")
    if isinstance(cmd, dict) and cmd.get("action") and _num(cmd.get("at")):
        bits.append("last confirmed remote %s %s" % (cmd["action"], _when(cmd["at"], now)))
    return head + "; " + "; ".join(bits) + "."


def _watch_line(w, now) -> str:
    at = _num(w.get("at"))
    if at is None:
        return "Watch: nothing synced in the last week."
    today = _local(now).date().isoformat()
    bits = [garmin.figures(w)]
    if w.get("heart_rate") and _num(w.get("heart_rate_at")):
        bits.append("heart rate %d at %s" % (w["heart_rate"], _when(w["heart_rate_at"], now)))
    night = w.get("sleep")
    if isinstance(night, dict) and night.get("date") == today:
        bits.append("last night %s" % garmin.night_line(night))
    elif w.get("date") == today:
        bits.append("no sleep recorded last night")
    day = "today" if w.get("date") == today else "on %s" % w.get("date")
    return "Watch, last synced %s; %s: %s." % (_when(at, now), day, "; ".join(b for b in bits if b))


def _sites_line(sites, up, now, caps) -> str:
    parts = []
    if sites is not None:
        items = [i for i in sites.get("items") or [] if isinstance(i, dict)]
        if not items:
            parts.append("no open site errors")
        else:
            shown = []
            for i in items[:caps["sites"]]:
                since = _epoch(i.get("since"))
                extra = ", ".join(x for x in ("since " + _when(since, now) if since else "",
                                              i.get("status") if i.get("status") in ("being fixed", "parked") else "") if x)
                shown.append("%s: %s%s" % (i.get("site"), _cut(i.get("title"), caps["title"]),
                                           " (%s)" % extra if extra else ""))
            more = len(items) - len(shown)
            parts.append("%d open site error%s: %s%s" % (len(items), "" if len(items) == 1 else "s", "; ".join(shown),
                                                       " (and %d more)" % more if more else ""))
    if up is not None:
        down = [d for d in up.get("down") or [] if isinstance(d, dict)]
        if down:
            parts.append("DOWN now: " + "; ".join("%s (since %s)" % (d.get("site"), _when(_epoch(d.get("since")) or now, now))
                                                for d in down))
        else:
            parts.append("every monitored site is up")
    return ("Sites: " + "; ".join(parts) + ".") if parts else ""


def _presence_line(p, now) -> str:
    bits = []
    where = p.get("at_computer")
    if where:
        name = {"mac": "the Mac", "pc": "the PC"}.get(str(where).lower(), str(where))
        app = " (%s in front)" % p["front_app"] if p.get("front_app") and str(where).lower() == "mac" else ""
        bits.append("at %s now%s" % (name, app))
    elif p.get("mac_idle_s") is not None:
        bits.append("not at a computer in the last 5 minutes (last at the Mac %s)" % _when(now - p["mac_idle_s"], now))
    if p.get("home") is True:
        bits.append("home")
    elif p.get("home") is False:
        bits.append("away from home")
    if p.get("playing"):
        bits.append("sound playing on " + ", ".join(p["playing"]))
    return ("Presence: " + "; ".join(bits) + ".") if bits else ""


def _render(doc, now, caps) -> str:
    at = _num(doc.get("at")) or now
    lines = ["What's true right now (read at %s):" % _local(at).strftime("%-I:%M %p, %A %B %-d")]
    w = doc.get("weather")
    if _fresh(w, "weather", now):
        lines += _weather_lines(w, now, caps)
    if _fresh(doc.get("calendar"), "calendar", now):
        lines.append(_calendar_line(doc["calendar"], now, caps))
    if _fresh(doc.get("mail"), "mail", now):
        lines.append(_mail_line(doc["mail"], now, caps))
    t = doc.get("truck")
    if isinstance(t, dict) and (t.get("at") or t.get("last_command")):
        lines.append(_truck_line(t, now))
    if isinstance(doc.get("watch"), dict):
        lines.append(_watch_line(doc["watch"], now))
    s = _sites_line(doc["sites"] if _fresh(doc.get("sites"), "sites", now) else None,
                    doc["uptime"] if _fresh(doc.get("uptime"), "uptime", now) else None, now, caps)
    if s:
        lines.append(s)
    if _fresh(doc.get("presence"), "presence", now):
        p = _presence_line(doc["presence"], now)
        if p:
            lines.append(p)
    return "\n".join(lines) if len(lines) > 1 else ""
