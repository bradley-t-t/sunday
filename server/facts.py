#!/usr/bin/env python3
"""Where each kind of information lives, and a live read of it.

Sunday says no fact it didn't read at its source in the same turn. This is the map: each
kind of information names the system that holds it, and the ones with a probe here are read
straight from that system now. Nothing here comes from a transcript, a note or an earlier
answer, and the transcripts never decide where to look.

    facts.py                  the map
    facts.py previews [DAY]   preview letters and texted previews sent on a day
    facts.py texts [DAY]      outreach texts sent on a day
    facts.py waiting          prospects due a preview site now
    facts.py mailbox          whether outreach mail is sending now, and the last letter out

DAY is today (the default), yesterday, a weekday name (the last one before today) or
YYYY-MM-DD, as Houston's day. The outreach probes read the database with the service-role
key, which with-credential.py puts in this process's environment and nowhere else.
"""

import importlib.util
import os
import sys
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
try:
    import mtoa_config  # the owner's names and hosts; see mtoa_config.py
except ImportError:  # run from another directory
    _spec = importlib.util.spec_from_file_location("mtoa_config", str(HERE / "mtoa_config.py"))
    mtoa_config = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(mtoa_config)

HOUSTON = ZoneInfo("America/Chicago")
ROUTINE = Path(os.environ.get("VOICE_PREVIEWS_ROUTINE", Path.home() / "work" / "previews" / "scripts" / "routine.py"))
WITH = Path.home() / ".claude" / "tools" / "with-credential.py"
KEY = "supabase-service-role-sunday=SUPABASE_SERVICE_ROLE_KEY"

MAP = mtoa_config.render("""Where each kind of information lives. Read it there, now, before saying it.
  preview letters and texted previews sent, any day   ~/voice-assistant/facts.py previews [DAY]
  outreach texts sent, any day                        ~/voice-assistant/facts.py texts [DAY]
  prospects due a preview site                        ~/voice-assistant/facts.py waiting
  whether outreach mail is sending                    ~/voice-assistant/facts.py mailbox
  {his} mail, calendar, Teams, SharePoint, GitHub,
    Figma, Vercel, Stripe                             ~/voice-assistant/relay.py ask desk "<the question>"
  a website: up, what it says, which release          the site itself: curl -sL <address>
  code, commits, pull requests, releases              git and gh in the project, on the Mac: ssh {desk_ssh}
  this Pi: services, timers, disk, logs               systemctl, journalctl, df, here
  {his} Mac: apps, files, what is running             ssh {desk_ssh}
  anything else true now                              the web
  what was said in a conversation                     transcripts.py: a record of words, never a source
""")


def routine():
    """The preview routine's own database helpers, so a probe asks the same tables the same way."""
    spec = importlib.util.spec_from_file_location("routine", str(ROUTINE))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def day(word: str = "") -> date:
    today = datetime.now(HOUSTON).date()
    word = (word or "today").strip().lower()
    if word == "today":
        return today
    if word == "yesterday":
        return today - timedelta(days=1)
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    word = word.removeprefix("last ").strip()
    if word in names:
        back = (today.weekday() - names.index(word)) % 7 or 7
        return today - timedelta(days=back)
    return date.fromisoformat(word)


def bounds(d: date) -> tuple:
    """That Houston day as the two UTC instants PostgREST is asked between."""
    start = datetime(d.year, d.month, d.day, tzinfo=HOUSTON)
    end = start + timedelta(days=1)
    z = lambda t: t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return z(start), z(end)


def said_day(d: date) -> str:
    today = datetime.now(HOUSTON).date()
    if d == today:
        return "today"
    if d == today - timedelta(days=1):
        return "yesterday"
    return d.strftime("%A %B ") + str(d.day) + ("" if d.year == today.year else f", {d.year}")


def now() -> str:
    return datetime.now(HOUSTON).strftime("%-I:%M %p")


def count(r, table: str, where: str) -> int:
    rows = r.rest("GET", f"{table}?select=id&{where}") or []
    return len(rows)


def previews(word: str = ""):
    r, d = routine(), day(word)
    start, end = bounds(d)
    when = urllib.parse.quote(f"(sent_at.gte.{start},sent_at.lt.{end})", safe="(),.:")
    letters = count(r, "preview_sites", f"channel=eq.email&and={when}")
    texted = count(r, "preview_sites", f"channel=eq.text&and={when}")
    print(f"{letters} preview letters went out by email {said_day(d)}, and {texted} previews by text "
          f"(Houston's day; read from the database at {now()}).")


def texts(word: str = ""):
    r, d = routine(), day(word)
    start, end = bounds(d)
    when = urllib.parse.quote(f"(sent_at.gte.{start},sent_at.lt.{end})", safe="(),.:")
    n = count(r, "outreach_texts", f"direction=eq.outbound&and={when}")
    print(f"{n} outreach texts went out {said_day(d)} (Houston's day; read from the database at {now()}).")


def waiting():
    n = len(routine().due())
    print(f"{n} prospects are due a preview site now (read from the database at {now()}).")


def when_said(value: str) -> str:
    t = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(HOUSTON)
    return f"{said_day(t.date())} at {t.strftime('%-I:%M %p')}"


def mailbox():
    r = routine()
    s = (r.rest("GET", "outreach_settings?select=sending_enabled,mailbox_rests_until,mailbox_rest_reason,"
                       "ramp_halted_at,ramp_halted_reason&limit=1") or [{}])[0]
    last = r.rest("GET", "preview_sites?select=sent_at&channel=eq.email&sent_at=not.is.null"
                         "&order=sent_at.desc&limit=1") or []
    out = ["Outreach sending is " + ("on" if s.get("sending_enabled") else "off") + "."]
    rests = s.get("mailbox_rests_until")
    if rests and datetime.fromisoformat(rests.replace("Z", "+00:00")) > datetime.now(timezone.utc):
        out.append(f"The mailbox is resting until {when_said(rests)}"
                   + (f", because {s['mailbox_rest_reason'].rstrip('. ')}." if s.get("mailbox_rest_reason") else "."))
    if s.get("ramp_halted_at"):
        out.append(f"The ramp was halted {when_said(s['ramp_halted_at'])}"
                   + (f", because {s['ramp_halted_reason'].rstrip('. ')}." if s.get("ramp_halted_reason") else "."))
    out.append(f"The last preview letter went out {when_said(last[0]['sent_at'])}." if last
               else "No preview letter has gone out yet.")
    print(" ".join(out) + f" (Read from the database at {now()}.)")


PROBES = {"previews": previews, "texts": texts, "waiting": waiting, "mailbox": mailbox}


def main(argv):
    if not argv:
        print(MAP)
        return
    name, args = argv[0], argv[1:]
    if name not in PROBES:
        sys.exit(f"no probe called {name}: {', '.join(PROBES)}\n\n{MAP}")
    if not os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
        # The key is fetched for this one run and put in its environment; it is never printed.
        os.execv(sys.executable, [sys.executable, str(WITH), KEY, "--", sys.executable, "-I", __file__, *argv])
    PROBES[name](*([" ".join(args)] if args else []))


if __name__ == "__main__":
    main(sys.argv[1:])
