"""What the drive briefing is made from, read live: the weather, the Mac's calendar and mail, the leads due and the truck."""
import datetime
import json
import re
import subprocess
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from constants.briefings.BriefingConfig import OWNER, TOWN
from constants.cars.CarConfig import HOME
from services.files.CarFileService import log, read_json
from services.trucks.TruckCommandService import ask_truck

LEADS = HOME / "pipeline" / "leads.json"
MAC = "trenton-mini"
MAIL_HOURS = 36
WEATHER_URL = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
               "&current=temperature_2m,weather_code&daily=temperature_2m_max,"
               "temperature_2m_min,weather_code,precipitation_probability_max"
               "&temperature_unit=fahrenheit&timezone=America/Chicago&forecast_days=1"
               % (TOWN["lat"], TOWN["lon"]))
# Calendars worth saying out loud. Holidays and Siri suggestions stay off the list.
CALENDARS = ["Home", "Work", "Scheduled Reminders", "Birthdays", *(OWNER.get("calendars") or [])]
PARTNER = re.compile(r"\b(%s)\b" % "|".join(map(re.escape, OWNER.get("partners") or ["owner"])), re.I)


def _get(url, timeout=5):
    req = urllib.request.Request(url, headers={"User-Agent": "sunday-phone/briefing"})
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
