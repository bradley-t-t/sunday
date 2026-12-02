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
    facts.py voice            whether work on the voice server is finished and live: the Mac's
                              checkout against what this Pi runs

DAY is today (the default), yesterday, a weekday name (the last one before today) or
YYYY-MM-DD, as Houston's day. The outreach probes read the database with the service-role
key, which with-credential.py puts in this process's environment and nowhere else; `voice`
needs no key.
"""

import hashlib
import importlib.util
import os
import subprocess
import sys
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
try:
    import mtoa_config  # the owner's names and hosts; see mtoa_config.py
except ImportError:  # run with -I (see main), which leaves this directory off sys.path
    _spec = importlib.util.spec_from_file_location("mtoa_config", str(HERE / "mtoa_config.py"))
    mtoa_config = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(mtoa_config)

HOUSTON = ZoneInfo("America/Chicago")
ROUTINE = Path(os.environ.get("VOICE_PREVIEWS_ROUTINE", Path.home() / "work" / "previews" / "scripts" / "routine.py"))
WITH = Path.home() / "bin" / "with-credential.py"
KEY = "supabase-service-role-sunday=SUPABASE_SERVICE_ROLE_KEY"

MAP = mtoa_config.render("""Where each kind of information lives. Read it there, now, before saying it.
  preview letters and texted previews sent, any day   ~/voice-assistant/facts.py previews [DAY]
  outreach texts sent, any day                        ~/voice-assistant/facts.py texts [DAY]
  prospects due a preview site                        ~/voice-assistant/facts.py waiting
  whether outreach mail is sending                    ~/voice-assistant/facts.py mailbox
  whether {assistant}'s own fixes are finished and live    ~/voice-assistant/facts.py voice
  {his} mail, calendar, Teams, SharePoint, GitHub,
    Figma, Vercel, Stripe                             ~/voice-assistant/relay.py ask desk "<the question>"
  a website: up, what it says, which release          the site itself: curl -sL <address>
  code, commits, pull requests, releases              git and gh in the project, on the Mac: ssh {desk_ssh}
  this Pi: services, timers, disk, logs               systemctl, journalctl, df, here
  {his} Mac: apps, files, what is running             ssh {desk_ssh}
  {his} Windows PC: apps, files, what is running      ssh {pc_ssh}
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


def sent_on(d) -> str:
    """The filter for what was sent on one of Houston's days."""
    start, end = bounds(d)
    return urllib.parse.quote(f"(sent_at.gte.{start},sent_at.lt.{end})", safe="(),.:")


def previews(word: str = ""):
    r, d = routine(), day(word)
    when = sent_on(d)
    letters = count(r, "preview_sites", f"channel=eq.email&and={when}")
    texted = count(r, "preview_sites", f"channel=eq.text&and={when}")
    print(f"{letters} preview letters went out by email {said_day(d)}, and {texted} previews by text "
          f"(Houston's day; read from the database at {now()}).")


def texts(word: str = ""):
    r, d = routine(), day(word)
    when = sent_on(d)
    n = count(r, "outreach_texts", f"direction=eq.outbound&and={when}")
    print(f"{n} outreach texts went out {said_day(d)} (Houston's day; read from the database at {now()}).")


def waiting():
    n = len(routine().due())
    print(f"{n} prospects are due a preview site now (read from the database at {now()}).")


def moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def when_said(value: str) -> str:
    t = moment(value).astimezone(HOUSTON)
    return f"{said_day(t.date())} at {t.strftime('%-I:%M %p')}"


def mailbox():
    r = routine()
    s = (r.rest("GET", "outreach_settings?select=sending_enabled,mailbox_rests_until,mailbox_rest_reason,"
                       "ramp_halted_at,ramp_halted_reason&limit=1") or [{}])[0]
    last = r.rest("GET", "preview_sites?select=sent_at&channel=eq.email&sent_at=not.is.null"
                         "&order=sent_at.desc&limit=1") or []
    out = ["Outreach sending is " + ("on" if s.get("sending_enabled") else "off") + "."]
    rests = s.get("mailbox_rests_until")
    if rests and moment(rests) > datetime.now(timezone.utc):
        out.append(f"The mailbox is resting until {when_said(rests)}"
                   + (f", because {s['mailbox_rest_reason'].rstrip('. ')}." if s.get("mailbox_rest_reason") else "."))
    if s.get("ramp_halted_at"):
        out.append(f"The ramp was halted {when_said(s['ramp_halted_at'])}"
                   + (f", because {s['ramp_halted_reason'].rstrip('. ')}." if s.get("ramp_halted_reason") else "."))
    out.append(f"The last preview letter went out {when_said(last[0]['sent_at'])}." if last
               else "No preview letter has gone out yet.")
    print(" ".join(out) + f" (Read from the database at {now()}.)")


def blob(path: Path) -> str:
    """The file's git blob id, so it compares with the commit's tree without a checkout here."""
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def voice():
    """Whether work on the voice server is finished and live: changes on the Mac not yet
    committed are work still open, and a file here that differs from the latest commit is a
    fix not yet deployed."""
    repo = mtoa_config.get("desk.home", "").rstrip("/") + "/Development/GitHub/AI/Sunday"
    p = subprocess.run(["ssh", "-o", "ConnectTimeout=10", mtoa_config.get("desk.ssh", ""),
                        f"cd {repo} && git log -1 --format=%ct%x09%s && git ls-tree HEAD server/ && echo -- "
                        f"&& git status --short"], capture_output=True, text=True, timeout=40)
    if p.returncode or "--" not in p.stdout.split("\n"):
        sys.exit("couldn't read the voice server's checkout on the Mac: " + (p.stderr.strip() or "no answer"))
    head, rest = p.stdout.split("\n--\n", 1) if "\n--\n" in p.stdout else (p.stdout, "")
    first, *tree = head.strip().splitlines()
    at, subject = first.split("\t", 1)
    subject = subject.split(":")[0]      # the headline, before the detail a commit goes on with
    open_files = [ln[3:] for ln in rest.splitlines() if ln.strip()]
    # Only what the deploy copied (deploy-server.sh lists it in data/deployed.txt): a tool run by
    # hand and never deployed is no part of what runs.
    listed = HERE / "data" / "deployed.txt"
    names = set(listed.read_text().split()) if listed.exists() else None
    stale = []
    for ln in tree:
        meta, path = ln.split("\t", 1)
        here = HERE / Path(path).name
        if names is not None and here.name not in names:
            continue
        if meta.split()[1] == "blob" and here.is_file() and blob(here) != meta.split()[2]:
            stale.append(here.name)
    started = subprocess.run(["systemctl", "show", "voice-assistant", "-p", "ActiveEnterTimestamp", "--value"],
                             capture_output=True, text=True).stdout.strip()
    active = subprocess.run(["systemctl", "is-active", "voice-assistant"], capture_output=True, text=True).stdout.strip()
    committed = when_said(datetime.fromtimestamp(int(at), timezone.utc).isoformat())
    me = mtoa_config.render("{assistant}")
    out = [(f"Work on {me} itself is still open: {len(open_files)} file"
            f"{'s are' if len(open_files) != 1 else ' is'} changed on the Mac and not committed "
            f"({', '.join(open_files[:6])}).") if open_files
           else f"No work on {me} itself is open: nothing is changed and uncommitted on the Mac."]
    out.append(f"The latest fix to {me} is not live: this Pi runs code that differs from the latest commit in "
               f"{', '.join(stale)}." if stale
               else f"Every committed fix to {me} is live: this Pi runs the latest commit, \"{subject}\", made "
                    f"{committed}.")
    if started:
        t = datetime.strptime(" ".join(started.split()[1:3]), "%Y-%m-%d %H:%M:%S").replace(tzinfo=HOUSTON)
        out.append(f"The voice server is {active}, running since {when_said(t.isoformat())}.")
    print(" ".join(out) + f" (Read at {now()}.)")


PROBES = {"previews": previews, "texts": texts, "waiting": waiting, "mailbox": mailbox, "voice": voice}
NO_KEY = {"voice"}


def main(argv):
    if not argv:
        print(MAP)
        return
    name, args = argv[0], argv[1:]
    if name not in PROBES:
        sys.exit(f"no probe called {name}: {', '.join(PROBES)}\n\n{MAP}")
    if name not in NO_KEY and not os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
        # The key is fetched for this one run and put in its environment; it is never printed.
        # Asked once: when the vault can't give it, with-credential.py runs this without it, and
        # asking again from there would wrap it again without end.
        if os.environ.get("FACTS_VAULT_ASKED"):
            sys.exit("couldn't read the database key from the vault, so the database wasn't read")
        os.environ["FACTS_VAULT_ASKED"] = "1"
        os.execv(sys.executable, [sys.executable, str(WITH), KEY, "--", sys.executable, "-I", __file__, *argv])
    PROBES[name](*([" ".join(args)] if args else []))


if __name__ == "__main__":
    main(sys.argv[1:])
