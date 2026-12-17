#!/usr/bin/env python3
"""The Mac's share of Sunday's live picture (server/services/pictures/LivePictureService.py), pushed to the Pi every minute by a
LaunchAgent as DATA/live-mac.json:

  calendar  the next day and a half of events, and at least to the end of tomorrow, read from
            the Calendar store iCloud syncs into (Calendar.sqlitedb), whose occurrence cache
            already has repeating events laid out. Suggested events ("Found in Mail") and
            declined or cancelled ones are left out. Nothing launches Calendar.
  mail      unread mail in Apple Mail's inboxes (its Envelope Index): how many, and the newest
            five by sender and subject. The new Outlook's store is a closed format, so its mail
            is left out and the push says so ("not_read").
  presence  the app in front (lsappinfo), how long since he last typed or pointed, whether the
            screen is locked, and whether the Mac is on the home network (null when the profile
            names no home). The idle time and home come from popup/services/presences/MacPresenceService.py, which the
            Mac ear uses too.

Both stores need Full Disk Access, which the python a LaunchAgent starts doesn't have; this
Mac's own ssh server does. So when this process can't open them it reads them through the Pi and
back (ssh sunday "ssh trenton-mac MacLive.py read"). Access is tested on the privacy database's
own file, which never puts up a prompt. A run that is itself over ssh already has the access and
reads them here, so the Pi can collect the whole picture in one call when the Mac can't push it.

The hop's first leg is the Tailscale SOCKS proxy, and it is slow as well as lossy: three to
twenty-five seconds a time, with a drop every few minutes. So a push sends the calendar and mail
the run before it read, and reads again once it has landed, for the run after. Both legs out of
this Mac share one ssh connection to the Pi (to_pi), because what drops them is the proxy's dial
rather than the route, and a connection made before a burst of those carries right through it. Presence is read
here in a second and is always this minute's; calendar and mail are a minute behind, which is
nothing against the ten minutes LivePictureService.py says either as current for. A minute whose
read failed keeps what it last read rather than pushing a picture with neither section in it. Each
section keeps the "at" it was read at, which is what tells the reader how old it is, and the
sections kept are named under "carried". A reading over ten minutes old is not kept: by then
LivePictureService.py would not say it as current anyway, and a store that really can't be read
belongs in "errors" under its own name, where the routine watchdog on the Pi reports it.

The push writes <path>.tmp on the Pi and moves it over <path>, so the Pi never reads half a file.
When the Pi can't be reached the run ends quietly; LivePictureService.py stops trusting a push ten minutes old.

    MacLive.py [push] [--dest PATH]    collect and push (what the LaunchAgent runs)
    MacLive.py print                   collect and print the JSON; push nothing
    MacLive.py read                    calendar and mail only, read here, as JSON
    MacLive.py install [--dest PATH]   write ~/Library/LaunchAgents/com.sunday.live.plist, load it
    MacLive.py uninstall               unload it and remove the plist
    MacLive.py status                  whether it is loaded, and how its last run went

--dest is the file on the Pi, relative to its home unless absolute; the default is
voice-assistant/data/live-mac.json. This runs on the python that ships with macOS (3.9), so
it keeps to the standard library and to what that python can parse.
"""
import glob
import json
import os
import plistlib
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent.parent / "popup"))
from services.presences import MacPresenceService as mac_presence  # noqa: E402

LABEL = "com.sunday.live"
PLIST = HOME / "Library" / "LaunchAgents" / (LABEL + ".plist")
LOG = HOME / "Library" / "Logs" / "sunday-live.log"
LAST = HOME / "Library" / "Caches" / (LABEL + ".json")
# Calendar and mail as they were last read, so a minute whose read failed can push what it had
# rather than a picture with neither section in it.
STORES = HOME / "Library" / "Caches" / (LABEL + ".stores.json")
# How old a kept reading may be and still be worth pushing. LivePictureService.py stops saying
# either section as current at ten minutes (its STALE), so a reading past that buys the reader
# nothing, and the failure becomes the honest thing to send.
CARRY = 10 * 60
DEFAULT_DEST = "voice-assistant/data/live-mac.json"
EVERY = 60
# A push that lands takes a second or two. These bound two asks and the read after them to well
# under EVERY, so a run never overruns into the minute the next one is due.
PUSH_TRIES, PUSH_TIMEOUT = 2, 12
APPLE_EPOCH = 978307200          # Core Data's 2001-01-01, which both stores count from
CAL_DB = HOME / "Library" / "Group Containers" / "group.com.apple.calendar" / "Calendar.sqlitedb"
ACCOUNTS_DB = HOME / "Library" / "Accounts" / "Accounts4.sqlite"
TCC_DB = HOME / "Library" / "Application Support" / "com.apple.TCC" / "TCC.db"
OUTLOOK = Path("/Applications/Microsoft Outlook.app")
# Calendars that hold guesses rather than the owner's plans, and the reminders' own list.
SKIP_CALENDARS = {"Found in Mail", "Found in Natural Language", "DEFAULT_TASK_CALENDAR_NAME"}
CANCELED, DECLINED = 3, 3        # EKEventStatusCanceled, EKParticipantStatusDeclined
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=5",
       "-o", "ServerAliveCountMax=2"]
# Both asks to the Pi leave this Mac through tailscaled's SOCKS proxy, and the proxy, not the
# route, is what loses them: its dial fails with "socks5: client connection failed: context
# deadline exceeded" in bursts two and three minutes long, while the Pi's own ssh into this Mac
# completes right through them. A dial costs five to twenty seconds when it works at all, and a
# fresh one every minute is a fresh chance to be inside a burst, so the asks share one connection
# that outlives the run: a reused one lands in well under a second. The path is short on purpose -
# a control socket has to fit in sun_path, and TMPDIR on macOS leaves no room for one.
MUX = "/tmp/.sunday-live-%d" % os.getuid()
MUX_PERSIST = 10 * 60
# ssh keeps the first value it is given for an option, so these stand in front of SSH's own and
# replace its keepalives. Five seconds twice is right for an ask that must not hang; it is far too
# short for a connection meant to outlive the run, because ten seconds of the proxy's ordinary
# jitter then kills the master and the next run pays for a dial again. A run stays bounded by
# PUSH_TIMEOUT whatever the master does, and hang_up() clears one that has stopped carrying.
TO_PI = ["-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3",
         "-o", "ControlMaster=auto", "-o", "ControlPath=" + MUX,
         "-o", "ControlPersist=%d" % MUX_PERSIST]
# The python every Mac has at the same path, for the hop's far end.
SYSTEM_PYTHON = "/usr/bin/python3"
PROFILE = mac_presence.PROFILE
PI = os.environ.get("SUNDAY_LIVE_PI") or (PROFILE.get("host") or {}).get("ssh") or "sunday"
DESK = os.environ.get("SUNDAY_LIVE_DESK") or (PROFILE.get("desk") or {}).get("ssh") or "trenton-mac"


def _iso(t) -> str:
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


def _ro(path):
    """A read-only connection that still sees what the app has in its write-ahead log."""
    return sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=2)


def _run(argv, timeout=3) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def front_app():
    asn = _run(["/usr/bin/lsappinfo", "front"]).strip()
    if not asn:
        return None
    m = re.search(r'"LSDisplayName"="(.*)"', _run(["/usr/bin/lsappinfo", "info", "-only", "name", asn]))
    return m.group(1) if m else None


def screen_locked():
    try:
        root = plistlib.loads(subprocess.run(["/usr/sbin/ioreg", "-n", "Root", "-d1", "-a"],
                                             capture_output=True, timeout=3).stdout)
    except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException):
        return None
    users = root.get("IOConsoleUsers") or [] if isinstance(root, dict) else []
    return any(bool(u.get("CGSSessionScreenIsLocked")) for u in users if isinstance(u, dict))


def presence(now) -> dict:
    locked = screen_locked()
    named = mac_presence.HOME_SSID or mac_presence.HOME_GATEWAYS
    return {"at": now, "idle_s": mac_presence.idle_seconds(), "front_app": None if locked else front_app(),
            "locked": locked, "home": mac_presence.at_home() if named else None}


CAL_SQL = """
SELECT o.event_id, o.occurrence_date, o.occurrence_end_date, i.start_date, i.end_date,
       i.summary, i.all_day, c.title, COALESCE(l.title, ''), COALESCE(i.status, 0),
       COALESCE((SELECT p.status FROM Participant p WHERE p.ROWID = i.self_attendee_id), 0)
FROM OccurrenceCache o
JOIN CalendarItem i ON i.ROWID = o.event_id
JOIN Calendar c ON c.ROWID = o.calendar_id
LEFT JOIN Location l ON l.ROWID = i.location_id
WHERE o.occurrence_date < ? AND COALESCE(o.occurrence_end_date, o.occurrence_date) > ?
  AND i.entity_type = 2 AND COALESCE(i.hidden, 0) = 0
"""


def calendar(now) -> dict:
    """The events that haven't ended yet and start within the next 36 hours, or by the end of
    tomorrow if that is later, so "tomorrow" is always whole."""
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    until = max(now + 36 * 3600, (midnight + timedelta(days=2)).timestamp())
    con = _ro(CAL_DB)
    try:
        rows = con.execute(CAL_SQL, (until - APPLE_EPOCH, now - APPLE_EPOCH)).fetchall()
    finally:
        con.close()
    seen, events = set(), []
    for (eid, occ, occ_end, start0, end0, title, all_day, cal, where, status, mine) in rows:
        # A multi-day event has a cache row for each day it covers; it is one event.
        if (eid, occ) in seen or cal in SKIP_CALENDARS or status == CANCELED or mine == DECLINED:
            continue
        seen.add((eid, occ))
        start = occ + APPLE_EPOCH
        end = (occ_end + APPLE_EPOCH) if occ_end is not None else start + max(0, (end0 or 0) - (start0 or 0))
        events.append({"title": (title or "").strip() or "(no title)", "start": _iso(start), "end": _iso(end),
                       "all_day": bool(all_day), "calendar": cal or "", "location": " ".join((where or "").split())[:80]})
    events.sort(key=lambda e: (e["start"], not e["all_day"]))
    return {"at": now, "events": events[:60]}


def _mail_db():
    """The newest version of Apple Mail's envelope index (~/Library/Mail/V<n>)."""
    found = glob.glob(str(HOME / "Library" / "Mail" / "V*" / "MailData" / "Envelope Index"))
    found.sort(key=lambda p: int(re.search(r"/V(\d+)/", p).group(1)) if re.search(r"/V(\d+)/", p) else 0)
    if not found:
        raise FileNotFoundError("no Apple Mail envelope index")
    return found[-1]


def _account_names(uuids) -> list:
    """What each mail account is called (an iCloud account's IMAP part is named for iCloud)."""
    if not uuids:
        return []
    try:
        con = _ro(ACCOUNTS_DB)
        try:
            q = ("SELECT COALESCE(p.ZACCOUNTDESCRIPTION, a.ZACCOUNTDESCRIPTION, a.ZUSERNAME) FROM ZACCOUNT a "
                 "LEFT JOIN ZACCOUNT p ON a.ZPARENTACCOUNT = p.Z_PK WHERE a.ZIDENTIFIER IN (%s)"
                 % ",".join("?" * len(uuids)))
            return sorted({r[0] for r in con.execute(q, list(uuids)).fetchall() if r[0]})
        finally:
            con.close()
    except sqlite3.Error:
        return []


def mail(now) -> dict:
    con = _ro(_mail_db())
    try:
        boxes = con.execute("SELECT ROWID, url FROM mailboxes WHERE lower(url) LIKE '%/inbox'").fetchall()
        ids = [b[0] for b in boxes]
        marks = ",".join("?" * len(ids)) or "NULL"
        unread = con.execute("SELECT COUNT(*) FROM messages WHERE mailbox IN (%s) AND read = 0 AND deleted = 0"
                             % marks, ids).fetchone()[0]
        rows = con.execute(
            "SELECT a.address, a.comment, s.subject, m.date_received FROM messages m "
            "LEFT JOIN addresses a ON a.ROWID = m.sender LEFT JOIN subjects s ON s.ROWID = m.subject "
            "WHERE m.mailbox IN (%s) AND m.read = 0 AND m.deleted = 0 ORDER BY m.date_received DESC LIMIT 5"
            % marks, ids).fetchall()
    finally:
        con.close()
    uuids = {re.sub(r"^[a-z]+://([^/]+)/.*$", r"\1", url) for _, url in boxes}
    recent = [{"from": (name or "").strip() or (addr or "").strip() or "someone",
               "subject": " ".join((subject or "").split())[:120],
               "at": _iso(received) if received else None} for addr, name, subject, received in rows]
    out = {"at": now, "unread": int(unread), "recent": recent, "accounts": _account_names(uuids) or ["Apple Mail"]}
    if OUTLOOK.exists():
        out["not_read"] = ["Outlook"]
    return out


def can_open_stores() -> bool:
    """Full Disk Access, asked of the privacy database's own file: opening it is refused or allowed
    outright, with no prompt, where opening a calendar or mail file might put one up."""
    try:
        os.close(os.open(str(TCC_DB), os.O_RDONLY))
        return True
    except OSError:
        return False


def read_here(now) -> dict:
    """Calendar and mail read in this process, each on its own: one failing leaves the other."""
    out, errors = {}, {}
    for name, fn in (("calendar", calendar), ("mail", mail)):
        try:
            out[name] = fn(now)
        except Exception as e:  # a store that moved or changed shape costs that section only
            errors[name] = "%s: %s" % (type(e).__name__, e)
    if errors:
        out["errors"] = errors
    return out


def to_pi(*args) -> list:
    """The ssh command for an ask to the Pi: SSH's options with TO_PI's in front of them."""
    return SSH[:1] + TO_PI + SSH[1:] + [PI] + list(args)


def hang_up():
    """Close the shared connection to the Pi, so the next ask dials one of its own.

    Called wherever an ask fails. Sharing a connection is worth a minute of pushes only while it is
    one that carries: a master left wedged on a route that went would otherwise cost every run
    after it its whole timeout, which is the one failure this sharing could add.
    """
    try:
        subprocess.run(["ssh", "-o", "ControlPath=" + MUX, "-O", "exit", PI],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def read_through_hop(now) -> dict:
    """The same read, run by this Mac's ssh server, which has Full Disk Access, by way of the Pi."""
    far = " ".join(shlex.quote(x) for x in (SYSTEM_PYTHON if Path(SYSTEM_PYTHON).exists() else sys.executable,
                                             str(HERE), "read"))
    inner = " ".join(shlex.quote(x) for x in SSH + [DESK, far])
    try:
        p = subprocess.run(to_pi(inner), capture_output=True, text=True, timeout=20)
        got = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        got, p = None, e
    if not isinstance(got, dict):
        why = getattr(p, "stderr", "") or str(p)
        # A timeout carries whatever it had read undecoded, even where the run asked for text, so
        # this is bytes exactly when the hop is slow rather than shut: the case it must describe.
        why = why.decode("utf-8", "replace") if isinstance(why, bytes) else why
        why = (why.strip().splitlines() or ["no answer"])[-1][:200]
        hang_up()
        return {"errors": {"calendar": "the hop failed: " + why, "mail": "the hop failed: " + why}}
    got["via"] = "hop"
    return got


def _kept() -> dict:
    try:
        return json.loads(STORES.read_text())
    except (OSError, ValueError):
        return {}


def _keep(stores) -> None:
    """Remember this minute's sections. A carried section is written back with the "at" it was read
    at, not this minute's, so it keeps ageing out of CARRY. A write that fails costs the next failed
    read its fallback and nothing else."""
    had = _kept()
    had.update({name: stores[name] for name in ("calendar", "mail") if isinstance(stores.get(name), dict)})
    try:
        STORES.parent.mkdir(parents=True, exist_ok=True)
        STORES.write_text(json.dumps(had))
    except OSError:
        pass


def carry(stores, now) -> None:
    """Fill a section whose read failed with the last reading of it, while that reading is still
    worth saying, and say which sections those are under "carried" rather than leaving them named
    as failed reads of stores that were never asked.

    The hop reads through the Pi and back, and its first leg is the Tailscale SOCKS proxy on this
    Mac, which drops a connection every few minutes while everything else here is fine. The push
    goes over that same proxy, so most of those minutes don't push at all and leave the Pi the good
    picture it already had. The minutes that cost something are the ones where the hop's connection
    dropped and the push's didn't: without this they replace a whole picture with one that has no
    calendar and no mail in it, which reads at the other end as both stores having failed.

    A reading older than CARRY is not carried, so a store that is genuinely unreadable still ends up
    in "errors" under its own name within ten minutes, and the watchdog on the Pi still reports it.
    """
    errors = stores.get("errors") if isinstance(stores.get("errors"), dict) else {}
    kept, carried = _kept(), {}
    for name in ("calendar", "mail"):
        was = kept.get(name) if name in errors else None
        at = was.get("at") if isinstance(was, dict) else None
        if not isinstance(at, (int, float)) or not -120 <= now - at <= CARRY:
            continue
        stores[name] = was
        carried[name] = errors.pop(name)
    if carried:
        stores["carried"] = carried
    if errors:
        stores["errors"] = errors
    else:
        stores.pop("errors", None)
    _keep(stores)


def read_stores(now) -> dict:
    """Calendar and mail, read and kept for whatever asks next.

    A run started over ssh is already running under this Mac's ssh server, which holds the access
    the hop goes out and back to borrow, so it reads the stores itself. The gate can't see that:
    it probes the privacy database, which stays shut even to a process that has the access. This
    is what lets the Pi pull the whole picture when it can't be pushed, which is the one time the
    hop cannot work either, because the hop's first leg is the leg that is down.
    """
    here = can_open_stores() or bool(os.environ.get("SSH_CONNECTION"))
    stores = read_here(now) if here else read_through_hop(now)
    stores.setdefault("via", "here")
    carry(stores, now)
    return stores


def kept_stores(now) -> dict:
    """Calendar and mail as they were last read, for a push that must not wait on the read. Empty
    when either section is missing or has aged past CARRY, which is when the read has to be made
    before the push instead."""
    kept, out = _kept(), {}
    for name in ("calendar", "mail"):
        was = kept.get(name)
        at = was.get("at") if isinstance(was, dict) else None
        if not isinstance(at, (int, float)) or not -120 <= now - at <= CARRY:
            return {}
        out[name] = was
    out["via"] = "kept"
    return out


def collect() -> dict:
    now = time.time()
    doc = {"at": now, "machine": "mac", "presence": presence(now)}
    doc.update(read_stores(now))
    return doc


def _remote_path(dest) -> str:
    dest = dest or DEFAULT_DEST
    return dest[2:] if dest.startswith("~/") else dest


def push(doc, dest=None):
    """Write the doc on the Pi whole: into <path>.tmp, then moved over <path>.

    Tried twice. The proxy's usual failure is a connection it closes at once, which costs nothing
    to ask again over, and the second ask lands; a minute that gives up on the first ask instead
    leaves the Pi a picture two minutes old. A failed ask closes the shared connection first, so
    the second one dials rather than reusing what has just shown it will not carry. Both asks
    together are bounded well inside the minute between runs, so a slow leg can never cost the
    next run its turn.
    """
    path = shlex.quote(_remote_path(dest))
    body = json.dumps(doc, separators=(",", ":"))
    why = None
    for left in range(PUSH_TRIES, 0, -1):
        try:
            p = subprocess.run(to_pi("cat > %s.tmp && mv %s.tmp %s" % (path, path, path)),
                               input=body, capture_output=True, text=True, timeout=PUSH_TIMEOUT)
        except subprocess.TimeoutExpired as e:
            why = e
        else:
            if p.returncode == 0:
                return
            why = RuntimeError((p.stderr.strip().splitlines() or ["ssh exited %d" % p.returncode])[-1][:200])
        # Whatever the ask failed on, the next one gets a connection of its own rather than this
        # one, so a second ask is a second chance and not the same wedged master over again.
        hang_up()
        if left == 1:
            raise why


def _last() -> dict:
    try:
        return json.loads(LAST.read_text())
    except (OSError, ValueError):
        return {}


def run_push(dest=None) -> int:
    """One run: push the picture, then read the stores for the run after this one. A line reaches
    the log only when the outcome changes.

    The push goes first and the read follows it. A LaunchAgent's python has no Full Disk Access, so
    the read goes through the hop, and the hop takes anything from three to twenty-five seconds over
    this Mac's Tailscale proxy. Reading first put that wait in front of every single push, which
    left the file on the Pi over a minute old most minutes with nothing failing at all. Pushing
    first costs calendar and mail a minute of age, against the ten minutes LivePictureService.py
    says either as current for, and presence is still read fresh in this process every minute.
    """
    began = time.monotonic()
    now = time.time()
    doc = {"at": now, "machine": "mac", "presence": presence(now)}
    # No reading worth pushing: the first run after a restart, or a read that has been failing for
    # CARRY. Then this minute pays for the read, so a picture never goes without the sections.
    stores = kept_stores(now) or read_stores(now)
    doc.update(stores)
    error = None
    try:
        push(doc, dest)
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        error = "couldn't push to %s: %s" % (PI, e)
    # Read for the next run, with the push already landed, so no read's time is in front of a push.
    # What it found is what the log and the state below report: a hop that has started failing is
    # said in the minute it failed, not in the minute its reading is used.
    read = read_stores(time.time()) if stores.get("via") == "kept" else stores
    store_errors = read.get("errors") or {}
    carried = read.get("carried") or {}
    state = {"at": doc["at"], "ok": error is None, "error": error, "store_errors": store_errors,
             # Names only: the hop's message differs from drop to drop, and a line a minute saying
             # the same thing happened would bury the outcomes that changed.
             "carried": sorted(carried),
             "via": stores.get("via"), "read": read.get("via"),
             "took": round(time.monotonic() - began, 2),
             "events": len((doc.get("calendar") or {}).get("events") or []),
             "unread": (doc.get("mail") or {}).get("unread"), "dest": _remote_path(dest)}
    before = _last()
    if (before.get("ok"), before.get("error"), before.get("store_errors"),
            before.get("carried")) != (state["ok"], error, store_errors, state["carried"]):
        line = "pushed via %s" % state["via"] if error is None else error
        if store_errors:
            line += " (%s)" % "; ".join("%s: %s" % kv for kv in store_errors.items())
        if carried:
            line += " (kept the %s it last read: %s)" % (
                " and ".join(sorted(carried)), sorted(carried.values())[0])
        print(time.strftime("%Y-%m-%d %H:%M:%S"), line, file=sys.stderr, flush=True)
    try:
        LAST.parent.mkdir(parents=True, exist_ok=True)
        LAST.write_text(json.dumps(state))
    except OSError:
        pass
    return 0   # quiet either way: launchd has nothing to do about a Pi that is away


def plist(dest=None) -> dict:
    args = [SYSTEM_PYTHON if Path(SYSTEM_PYTHON).exists() else sys.executable, str(HERE), "push"]
    if dest:
        args += ["--dest", dest]
    return {"Label": LABEL, "ProgramArguments": args, "StartInterval": EVERY, "RunAtLoad": True,
            "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
            "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
            # The shared connection to the Pi is the whole point of to_pi(), and it is an ssh master
            # this run leaves behind for the next one. launchd kills a job's whole process group
            # when the job exits, master and all, so without this the socket is gone by the next
            # minute and every run dials the proxy again. Nothing else outlives a run here, so
            # abandoning the group leaves exactly that one process.
            "AbandonProcessGroup": True,
            # A run is a second or two; anything near this is ssh stuck, not work.
            "ExitTimeOut": 30}


def _launchctl(*args):
    return subprocess.run(["/bin/launchctl"] + list(args), capture_output=True, text=True)


def install(dest=None) -> int:
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(plist(dest)))
    domain = "gui/%d" % os.getuid()
    _launchctl("bootout", "%s/%s" % (domain, LABEL))   # a copy already loaded is replaced
    p = _launchctl("bootstrap", domain, str(PLIST))
    if p.returncode != 0:
        print("couldn't load %s: %s" % (PLIST, p.stderr.strip()), file=sys.stderr)
        return 1
    print("installed %s: every %d s, pushing to %s:%s; log %s" % (PLIST, EVERY, PI, _remote_path(dest), LOG))
    return 0


def uninstall() -> int:
    _launchctl("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
    try:
        PLIST.unlink()
    except FileNotFoundError:
        pass
    print("removed %s" % PLIST)
    return 0


def status() -> int:
    p = _launchctl("print", "gui/%d/%s" % (os.getuid(), LABEL))
    if p.returncode != 0:
        print("%s is not loaded" % LABEL)
    else:
        # The first of each: launchctl repeats "state" for the job's sub-parts.
        keep = {}
        for k, v in re.findall(r"^\s*(state|runs|last exit code|run interval) = (.+)$", p.stdout, re.M):
            keep.setdefault(k, v)
        args = re.search(r"arguments = \{(.*?)\}", p.stdout, re.S)
        print("%s is loaded: %s" % (LABEL, ", ".join("%s %s" % kv for kv in keep.items())))
        if args:
            print("runs: " + " ".join(args.group(1).split()))
    last = _last()
    if last:
        print("last run %s: %s in %.2f s via %s, %s events, %s unread, to %s%s" % (
            time.strftime("%H:%M:%S", time.localtime(last["at"])), "pushed" if last["ok"] else last.get("error"),
            last.get("took") or 0, last.get("via"), last.get("events"), last.get("unread"), last.get("dest"),
            ("; store errors: %s" % last["store_errors"]) if last.get("store_errors") else ""))
    return 0


def main(argv) -> int:
    args = list(argv)
    dest = None
    if "--dest" in args:
        i = args.index("--dest")
        if i + 1 >= len(args):
            print("--dest needs a path", file=sys.stderr)
            return 64
        dest = args[i + 1]
        del args[i:i + 2]
    verb = args[0] if args else "push"
    if verb == "push":
        return run_push(dest)
    if verb == "print":
        print(json.dumps(collect(), indent=1, ensure_ascii=False))
        return 0
    if verb == "read":
        print(json.dumps(read_here(time.time()), separators=(",", ":"), ensure_ascii=False))
        return 0
    if verb == "install":
        return install(dest)
    if verb == "uninstall":
        return uninstall()
    if verb == "status":
        return status()
    print(__doc__.strip().split("\n\n")[-2], file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
