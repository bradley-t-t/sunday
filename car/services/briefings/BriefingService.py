#!/usr/bin/env python3
"""The short spoken briefing for when the owner gets in the truck, built with no model: weather for
Springfield, today's remaining calendar events on the Mac, pipeline follow-ups due or overdue, a new
email from a lead or a partner, and the truck only when a tire is low or range is short.

CarPlay often connects while the owner is still walking up after a remote start, so that only arms the
briefing (/car/briefing/arm). Driving Focus, set to detect motion, asks /car/briefing, and it is
spoken only while that arm is fresh (ARM_WINDOW_S), at most once per DEBOUNCE_S. Uconnect's
status lags and can't tell a remote start from a driver pressing Start, so the truck's ignition
plays no part.

    services/briefings/BriefingService.py [--force]     print what the briefing would say now
"""
import datetime
import json
import re
import struct
import subprocess
import sys
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from utils.cars.CarUtility import BRIEFING_FILE, HOME, ask_truck, log, read_json, write_json

DEBOUNCE_FILE = BRIEFING_FILE
LEADS = HOME / "pipeline" / "leads.json"
MAC = "trenton-mac"

DEBOUNCE_S = 30 * 60
ARM_WINDOW_S = 20 * 60
TOWN = (29.7355, -94.9774)
RANGE_LOW_MILES = 50
MAIL_HOURS = 36
WEATHER_URL = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
               "&current=temperature_2m,weather_code&daily=temperature_2m_max,"
               "temperature_2m_min,weather_code,precipitation_probability_max"
               "&temperature_unit=fahrenheit&timezone=America/Chicago&forecast_days=1"
               % TOWN)

# Calendars worth saying out loud. Holidays and Siri suggestions stay off the list.
CALENDARS = ["Home", "Work", "Work Schedule", "Scheduled Reminders", "Birthdays"]
PARTNER = re.compile(r"\b(owner)\b", re.I)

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
RAIN = set(range(51, 68)) | set(range(80, 83))
SNOW = set(range(71, 78)) | {85, 86}
STORM = {95, 96, 99}


def _get(url, timeout=5):
    req = urllib.request.Request(url, headers={"User-Agent": "sunday-car/briefing"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def weather():
    data = _get(WEATHER_URL, timeout=5)
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    return {
        "temp": cur.get("temperature_2m"),
        "code": cur.get("weather_code"),
        "high": (daily.get("temperature_2m_max") or [None])[0],
        "low": (daily.get("temperature_2m_min") or [None])[0],
        "daily_code": (daily.get("weather_code") or [None])[0],
        "pop": (daily.get("precipitation_probability_max") or [None])[0],
    }


def _mac_lines(script):
    """The lines an AppleScript prints on the Mac, or None when it fails there."""
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", MAC, "osascript", "-"],
                       input=script, capture_output=True, text=True, timeout=10)
    return (r.stdout or "").splitlines() if r.returncode == 0 else None


CAL_TEMPLATE = '''
set startOfDay to (current date)
set hours of startOfDay to 0
set minutes of startOfDay to 0
set seconds of startOfDay to 0
set untilWhen to startOfDay + (@DAYS@ * days)
set res to ""
set names to {@NAMES@}
tell application "Calendar"
  repeat with cn in names
    try
      set evs to (every event of calendar (cn as text) whose start date is greater than or equal to startOfDay and start date is less than untilWhen)
      repeat with e in evs
        set res to res & (cn as text) & tab & (summary of e) & tab & (start date of e as text) & tab & (allday event of e) & linefeed
      end repeat
    end try
  end repeat
end tell
return res
'''
CAL_SCRIPT = CAL_TEMPLATE.replace("@NAMES@", ", ".join('"%s"' % c for c in CALENDARS))


def _parse_mac_date(s):
    """AppleScript's 'date as text', e.g. 'Wednesday, November 11, 2026 at 9:00:00 AM'."""
    s = (s or "").replace("\u202f", " ").replace("  ", " ").strip()
    for fmt in ("%A, %B %d, %Y at %I:%M:%S %p", "%A, %B %d, %Y at %H:%M:%S"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def calendar_events(days=1):
    """The Mac's events from the start of today for `days` days, all-day ones last."""
    lines = _mac_lines(CAL_SCRIPT.replace("@DAYS@", str(int(days))))
    if lines is None:
        return []
    out = []
    for line in lines:
        p = line.split("\t")
        if len(p) < 4:
            continue
        start = _parse_mac_date(p[2])
        if start is None:
            continue
        out.append({"calendar": p[0], "title": p[1].strip(), "start": start,
                    "allday": p[3].strip().lower() == "true"})
    out.sort(key=lambda e: (e["allday"], e["start"]))
    return out


def due_leads(today=None):
    today = today or datetime.date.today()
    out = []
    for lead in read_json(LEADS).get("leads") or []:
        nxt = (lead.get("next_followup") or {}).get("date")
        if not nxt:
            continue
        try:
            due = datetime.date.fromisoformat(nxt[:10])
        except ValueError:
            continue
        if due > today:
            continue
        keys = lead.get("keys") or {}
        out.append({"name": lead.get("name") or lead.get("company_short") or lead.get("id"),
                    "company": lead.get("company_short") or lead.get("company") or "",
                    "due": due,
                    "emails": [e.lower() for e in (lead.get("emails") or []) if e],
                    "keys": list(keys.get("names") or []) + list(keys.get("companies") or [])})
    out.sort(key=lambda l: l["due"])
    return out


def truck_snapshot():
    return ask_truck("status", 12)


MAIL_SCRIPT = r'''
set cutoff to (current date) - (%d * hours)
set out to ""
set cnt to 0
tell application "Mail"
  repeat with a in accounts
    try
      set inboxBox to mailbox "INBOX" of a
      set msgs to (messages of inboxBox whose read status is false and date received is greater than cutoff)
      repeat with m in msgs
        if cnt is greater than or equal to 20 then exit repeat
        set cnt to cnt + 1
        set out to out & (sender of m) & tab & (subject of m) & tab & (date received of m as text) & linefeed
      end repeat
    end try
  end repeat
end tell
return out
''' % MAIL_HOURS

SENDER_RE = re.compile(r'^(?:"?([^"<]+)"?\s*)?<(?P<email>[^>]+)>$|^(?P<bare>[^\s@]+@[^\s@]+)$')


def _parse_sender(s):
    m = SENDER_RE.match((s or "").strip())
    if not m:
        return "", ""
    email = (m.group("email") or m.group("bare") or "").strip().lower()
    name = (m.group(1) or "").strip().strip('"')
    if not name and email:
        name = email.split("@")[0]
    return name, email


def important_mail(leads=None):
    """Up to two unread emails from the last MAIL_HOURS sent by a lead or a partner."""
    lines = _mac_lines(MAIL_SCRIPT)
    if lines is None:
        return []
    lead_emails, lead_words = set(), []
    for lead in leads or []:
        lead_emails.update(lead.get("emails") or [])
        lead_words.extend(w.lower() for w in ([lead.get("name")] + (lead.get("keys") or [])) if w)
    out = []
    for line in lines:
        p = line.split("\t")
        if len(p) < 2:
            continue
        name, email = _parse_sender(p[0])
        subject = (p[1] if len(p) > 1 else "").strip()
        if not email:
            continue
        blob = (name + " " + email + " " + subject).lower()
        from_lead = email in lead_emails or any(w in blob for w in lead_words if len(w) >= 4)
        if from_lead or PARTNER.search(name) or PARTNER.search(email):
            out.append({"name": name or email, "email": email, "subject": subject, "important": True})
    return out[:2]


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
        line = "It's %d and %s in Springfield" % (temp, cond)
    else:
        line = "It's %d in Springfield" % temp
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


def _load_state():
    return read_json(DEBOUNCE_FILE)


def _save_state(payload):
    write_json(DEBOUNCE_FILE, payload)


def _stamp(st, key):
    """The time kept under key in the state, 0.0 when there is none."""
    try:
        return float(st.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def last_briefing():
    return _stamp(_load_state(), "last")


def mark_briefing(at=None):
    """Record a briefing that was actually spoken, and consume the arm."""
    st = _load_state()
    st["last"] = float(at if at is not None else time.time())
    st["armed_at"] = 0
    _save_state(st)


def debounced(now=None, force=False):
    if force:
        return False
    now = time.time() if now is None else now
    return now - last_briefing() < DEBOUNCE_S


def is_armed(now=None, force=False):
    if force:
        return True
    now = time.time() if now is None else now
    at = _stamp(_load_state(), "armed_at")
    return at > 0 and (now - at) < ARM_WINDOW_S


def arm_briefing(now=None):
    """CarPlay just connected: remember that, and gather the words so play is quick."""
    now = now or datetime.datetime.now()
    said = ""
    try:
        said = compose(now=now, **gather(now))
    except Exception:
        log("briefing: not gathered when armed\n%s" % traceback.format_exc())
        said = ""
    at = time.time()
    st = _load_state()
    st["armed_at"] = at
    st["said"] = said
    st["gathered_at"] = at if said else 0
    _save_state(st)
    return {"ok": True, "said": said, "skipped": "", "armed": True}


def gather(now=None):
    """Live sources in parallel. A source that fails or times out is just left out."""
    now = now or datetime.datetime.now()
    got = {"weather_data": None, "events": [], "leads": [], "mail": [], "truck": None}
    jobs = {"weather_data": weather, "events": calendar_events, "leads": lambda: due_leads(now.date()),
            "truck": truck_snapshot}
    with ThreadPoolExecutor(max_workers=4) as pool:
        fut = {pool.submit(fn): name for name, fn in jobs.items()}
        try:
            for f in as_completed(fut, timeout=14):
                name = fut[f]
                try:
                    got[name] = f.result()
                except Exception:
                    log("briefing: %s not read\n%s" % (name, traceback.format_exc()))
                    got[name] = None if name in ("weather_data", "truck") else []
        except TimeoutError:
            pass
    # Mail uses the lead list to recognise people, so it runs after, still bounded.
    try:
        got["mail"] = important_mail(got.get("leads") or [])
    except Exception:
        log("briefing: mail not read\n%s" % traceback.format_exc())
        got["mail"] = []
    return got


def silent_wav(ms=200, rate=24000):
    """A short silent WAV so the shortcut has something to play on a skip."""
    n = max(1, int(rate * ms / 1000))
    data = b"\x00\x00" * n
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(data))
    return hdr + data


def build_briefing(force=False, now=None):
    """{said, skipped} for the gateway. skipped is 'debounce', 'not-armed', or ''."""
    if debounced(force=force):
        return {"said": "", "skipped": "debounce"}
    if not is_armed(force=force):
        return {"said": "", "skipped": "not-armed"}
    now = now or datetime.datetime.now()
    st = _load_state()
    gathered_at = _stamp(st, "gathered_at")
    cached = (st.get("said") or "").strip()
    if cached and gathered_at and (time.time() - gathered_at) < ARM_WINDOW_S:
        return {"said": cached, "skipped": ""}
    parts = gather(now)
    said = compose(now=now, **parts)
    return {"said": said, "skipped": ""}


if __name__ == "__main__":
    print(build_briefing(force="--force" in sys.argv).get("said", ""))
