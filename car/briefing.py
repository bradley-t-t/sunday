#!/usr/bin/env python3
"""A short spoken briefing for when he gets in the truck.

The Sunday Briefing shortcut (sunday-voice, tools/phone_shortcut.py --briefing)
asks GET /car/briefing with the phone key and plays the WAV. The words are built
here from live sources, with no model and no xAI key: weather for Springfield,
today's remaining calendar events on the Mac, pipeline follow-ups that are due
or overdue, a notable truck reading (low tire or short range), and a new email
only when it looks like a real person, not a newsletter.

CarPlay often connects while he is still walking up, after a remote start, so
that is not when this speaks. The Sunday Briefing Arm shortcut asks
GET /car/briefing/arm when CarPlay connects (no sound). The Sunday Briefing
shortcut asks /car/briefing when Driving Focus turns on, which should be set
to detect motion, and this only speaks if a CarPlay arm is still fresh. That
way a passenger ride does not get a briefing, and he is actually in the truck
and moving before it talks. Debounced to once per 30 minutes. Uconnect's
status lags by minutes to hours and does not distinguish a remote start from
a driver pressing Start, so this does not wait on the truck's ignition.
"""
import datetime
import json
import os
import re
import struct
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("SUNDAY_CAR_STATE", str(HERE / "state")))
DEBOUNCE_FILE = Path(os.environ.get("SUNDAY_BRIEFING_STATE", str(STATE / "briefing.json")))
LEADS = Path(os.environ.get("SUNDAY_LEADS", str(HOME / "pipeline" / "leads.json")))
MAC = os.environ.get("PIPELINE_MAC", "trenton-mac")
TRUCK = [os.environ.get("SUNDAY_TRUCK_PY", str(HERE / "truck.py"))]
if not Path(TRUCK[0]).is_file():
    TRUCK = ["python3", str(HERE / "truck.py")]
else:
    TRUCK = ["python3", TRUCK[0]]

DEBOUNCE_S = int(os.environ.get("SUNDAY_BRIEFING_DEBOUNCE_S", str(30 * 60)))
ARM_WINDOW_S = int(os.environ.get("SUNDAY_BRIEFING_ARM_S", str(20 * 60)))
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
SKIP_MAIL_LOCAL = re.compile(
    r"^(no-?reply|do-?not-?reply|noreply|notifications?|notify|newsletter|news|mailer-daemon|"
    r"postmaster|dmarc|alerts?|automated?|marketing|hello|info|offers?|support|billing|"
    r"receipts?|updates?|team|hi)(\+.*)?$", re.I)
SKIP_MAIL_DOMAIN = re.compile(
    r"(^|\.)(chess\.com|loox\.io|facebookmail\.com|linkedin\.com|googlegroups\.com|"
    r"email\.[a-z0-9-]+\.com|mail\.|[a-z0-9-]+marketing[a-z0-9-]*\.)", re.I)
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


def _ssh(argv, timeout, inp=None):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", MAC] + argv,
                          input=inp, capture_output=True, text=True, timeout=timeout)


CAL_TEMPLATE = '''
set startOfDay to (current date)
set hours of startOfDay to 0
set minutes of startOfDay to 0
set seconds of startOfDay to 0
set untilWhen to startOfDay + (@DAYS@ * days)
set res to ""
set names to {%s}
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
CAL_SCRIPT = CAL_TEMPLATE.replace("@DAYS@", "1").replace("%s", ", ".join('"%s"' % c for c in CALENDARS))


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
    script = CAL_SCRIPT if days == 1 else CAL_SCRIPT.replace("(1 * days)", "(%d * days)" % days)
    r = _ssh(["osascript", "-"], timeout=10, inp=script)
    if r.returncode != 0:
        return []
    out = []
    for line in (r.stdout or "").splitlines():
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
    try:
        doc = json.loads(LEADS.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for lead in doc.get("leads") or []:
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
    p = subprocess.run(TRUCK + ["status"], capture_output=True, text=True, timeout=12)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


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


def _mail_is_noise(name, email):
    local, _, domain = email.partition("@")
    if not domain or SKIP_MAIL_LOCAL.match(local) or SKIP_MAIL_DOMAIN.search(domain):
        return True
    if local.startswith("noreply") or local.endswith("noreply"):
        return True
    return False


def important_mail(leads=None):
    r = _ssh(["osascript", "-"], timeout=10, inp=MAIL_SCRIPT)
    if r.returncode != 0:
        return []
    lead_emails, lead_words = set(), []
    for lead in leads or []:
        lead_emails.update(lead.get("emails") or [])
        lead_words.extend(w.lower() for w in ([lead.get("name")] + (lead.get("keys") or [])) if w)
    out = []
    for line in (r.stdout or "").splitlines():
        p = line.split("\t")
        if len(p) < 2:
            continue
        name, email = _parse_sender(p[0])
        subject = (p[1] if len(p) > 1 else "").strip()
        if not email:
            continue
        blob = (name + " " + email + " " + subject).lower()
        from_lead = email in lead_emails or any(w and w.lower() in blob for w in lead_words if w and len(w) >= 4)
        from_partner = bool(PARTNER.search(name) or PARTNER.search(email))
        if from_lead or from_partner or not _mail_is_noise(name, email):
            if _mail_is_noise(name, email) and not from_lead and not from_partner:
                continue
            out.append({"name": name or email, "email": email, "subject": subject,
                        "important": from_lead or from_partner})
    # Only people we know (a lead or a partner). Newsletters stay quiet.
    return [m for m in out if m["important"]][:2]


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
    """Events still worth saying: in progress (started in the last 2 hours) or later today."""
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
    try:
        data = json.loads(DEBOUNCE_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_state(payload):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = str(DEBOUNCE_FILE) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(payload, f)
        f.write("\n")
    os.replace(tmp, str(DEBOUNCE_FILE))


def last_briefing():
    try:
        return float(_load_state().get("last") or 0)
    except (TypeError, ValueError):
        return 0.0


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
    try:
        at = float(_load_state().get("armed_at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    return at > 0 and (now - at) < ARM_WINDOW_S


def arm_briefing(now=None):
    """CarPlay just connected: remember that, and gather the words so play is quick."""
    now = now or datetime.datetime.now()
    said = ""
    try:
        said = compose(now=now, **gather(now))
    except Exception:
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
    jobs = {
        "weather_data": (weather, 6),
        "events": (calendar_events, 10),
        "leads": (lambda: due_leads(now.date()), 3),
        "truck": (truck_snapshot, 12),
    }
    with ThreadPoolExecutor(max_workers=4) as pool:
        fut = {pool.submit(fn): (name, limit) for name, (fn, limit) in jobs.items()}
        try:
            for f in as_completed(fut, timeout=14):
                name, _ = fut[f]
                try:
                    got[name] = f.result()
                except Exception:
                    got[name] = None if name in ("weather_data", "truck") else []
        except TimeoutError:
            pass
    # Mail uses the lead list to recognise people, so it runs after, still bounded.
    try:
        got["mail"] = important_mail(got.get("leads") or [])
    except Exception:
        got["mail"] = []
    return got


def silent_wav(ms=200, rate=24000):
    """A short silent WAV so the shortcut has something to play when we skip."""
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
    try:
        gathered_at = float(st.get("gathered_at") or 0)
    except (TypeError, ValueError):
        gathered_at = 0.0
    cached = (st.get("said") or "").strip()
    if cached and gathered_at and (time.time() - gathered_at) < ARM_WINDOW_S:
        return {"said": cached, "skipped": ""}
    parts = gather(now)
    said = compose(now=now, **parts)
    return {"said": said, "skipped": ""}


def selftest(verbose=True):
    fails = 0

    def check(what, got, want):
        nonlocal fails
        if got != want:
            print("FAIL %s\n  got  %r\n  want %r" % (what, got, want))
            fails += 1

    now = datetime.datetime(2026, 11, 11, 17, 20)
    morning = datetime.datetime(2026, 11, 11, 8, 10)
    w = {"temp": 70.3, "code": 3, "high": 71.8, "low": 57.4, "daily_code": 63, "pop": 90}
    check("evening weather with rain likely",
          weather_sentence(w, now),
          "It's 70 and cloudy in Springfield, with rain likely. Overnight, a low of 57.")
    check("morning weather names the high",
          weather_sentence(w, morning),
          "It's 70 and cloudy in Springfield, with rain likely. The high is 72.")
    check("raining now does not also say likely",
          weather_sentence({"temp": 64, "code": 61, "high": 66, "low": 55, "daily_code": 61, "pop": 80}, morning),
          "It's 64 and raining in Springfield. The high is 66.")

    ev_due = [{"calendar": "Work", "title": "Follow up with Cody South",
               "start": datetime.datetime(2026, 11, 11, 9, 0), "allday": False}]
    ev_lunch = ev_due + [{"calendar": "Home", "title": "Lunch with Alex",
                          "start": datetime.datetime(2026, 11, 11, 12, 30), "allday": False}]
    check("a 9am event is not 'next' at 5pm",
          events_sentence(_in_progress_or_next(ev_due, now), now), "")
    check("later events are next up",
          events_sentence(_in_progress_or_next(
              [{"calendar": "Home", "title": "Gym",
                "start": datetime.datetime(2026, 11, 11, 18, 0), "allday": False}], now), now),
          "Next up, Gym at 6 this evening.")
    midday = datetime.datetime(2026, 11, 11, 11, 0)
    check("two later events",
          events_sentence(_in_progress_or_next(ev_lunch + [
              {"calendar": "Home", "title": "Gym",
               "start": datetime.datetime(2026, 11, 11, 18, 0), "allday": False}], midday), midday),
          "Next up, Lunch with Alex at 12:30 this afternoon, then Gym at 6 this evening.")

    leads = [
        {"name": "Jim Zuriga", "due": datetime.date(2026, 11, 9), "emails": [], "keys": ["Jim Zuriga"]},
        {"name": "Cody South", "due": datetime.date(2026, 11, 11), "emails": [], "keys": ["Cody South"]},
    ]
    check("due and overdue leads",
          leads_sentence(leads, now.date()),
          "Jim Zuriga's follow-up is two days overdue, and Cody South's is due today.")
    # Cody's event is past, so the lead is still mentioned.
    check("past follow-up event still reported as a due lead",
          compose(now=now, weather_data=w, events=ev_due, leads=leads, mail=[], truck=None),
          "It's 70 and cloudy in Springfield, with rain likely. Overnight, a low of 57. "
          "Jim Zuriga's follow-up is two days overdue, and Cody South's is due today.")

    check("upcoming event is not repeated as a lead",
          compose(now=morning, weather_data={"temp": 58, "code": 0, "high": 72, "low": 55, "daily_code": 0, "pop": 5},
                  events=ev_due, leads=[leads[1]], mail=[], truck=None),
          "It's 58 and clear in Springfield. The high is 72. Next up, Follow up with Cody South at 9 this morning.")

    check("marketing mail is not spoken",
          mail_sentence([{"name": "Chess.com", "email": "hello@chess.com", "subject": "Play", "important": False}]),
          "")
    check("a known person's email is spoken",
          mail_sentence([{"name": "Alex Jordan", "email": "alex@example.com", "subject": "Invoice", "important": True}]),
          "There's a new email from Alex Jordan.")

    check("healthy truck is silent",
          truck_sentence({"ok": True, "range_miles": 400, "low_tires": []}), "")
    check("low tire is notable",
          truck_sentence({"ok": True, "range_miles": 400, "low_tires": ["front left"]}),
          "The front left tire is low.")
    check("short range is notable",
          truck_sentence({"ok": True, "range_miles": 40, "low_tires": []}),
          "There's about 40 miles of range left.")
    check("low tire and short range",
          truck_sentence({"ok": True, "range_miles": 40, "low_tires": ["front left"]}),
          "The front left tire is low, and there's about 40 miles of range left.")

    wav = silent_wav()
    check("silent wav is a wave file", wav[:4] == b"RIFF" and wav[8:12] == b"WAVE", True)
    check("nothing at all still has a sentence", compose(now=now), "Nothing special to report.")

    # Debounce and arm: a play without CarPlay arm stays quiet; force bypasses
    # both; a briefing just spoken is not repeated for 30 minutes.
    here = Path("/tmp/sunday-briefing-selftest.json")
    global DEBOUNCE_FILE, truck_snapshot
    saved, DEBOUNCE_FILE = DEBOUNCE_FILE, here
    # Never ask Uconnect from a self-test: a forced briefing gathers live sources.
    saved_truck, truck_snapshot = truck_snapshot, (lambda: None)
    try:
        if here.exists():
            here.unlink()
        check("first run is not debounced", debounced(force=False), False)
        check("a play with no arm is skipped", build_briefing(force=False)["skipped"], "not-armed")
        check("force bypasses a missing arm", build_briefing(force=True)["skipped"] in ("", "debounce"), True)
        _save_state({"armed_at": time.time(), "said": "It's 70 in Springfield.", "gathered_at": time.time()})
        got = build_briefing(force=False)
        check("an armed play uses the prepared words", (got["skipped"], got["said"]),
              ("", "It's 70 in Springfield."))
        _save_state({"armed_at": time.time() - ARM_WINDOW_S - 10, "said": "old", "gathered_at": time.time()})
        check("a stale arm is skipped", build_briefing(force=False)["skipped"], "not-armed")
        _save_state({"armed_at": time.time(), "said": "It's 70 in Springfield.", "gathered_at": time.time()})
        mark_briefing(time.time())
        check("a briefing just now is debounced", debounced(force=False), True)
        check("after a play, the arm is consumed", is_armed(force=False), False)
        check("force bypasses debounce", debounced(force=True), False)
    finally:
        truck_snapshot = saved_truck
        DEBOUNCE_FILE = saved
        if here.exists():
            here.unlink()

    if verbose:
        print("all clear" if not fails else "%d failure(s)" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["--selftest"]:
        sys.exit(selftest())
    print(build_briefing(force="--force" in sys.argv).get("said", ""))
