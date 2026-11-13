#!/usr/bin/env python3
"""The Mac's share of Sunday's live picture of now, pushed to the Pi every minute.

server/live.py keeps a file on the Pi fresh so Sunday can answer "what's on my calendar
tomorrow" or "any new mail" without stopping to look. Some of what it needs lives only on this
Mac, so a LaunchAgent runs this once a minute and pushes it to the Pi as DATA/live-mac.json:

  calendar  the next day and a half of events, and at least to the end of tomorrow, read from
            the Calendar store iCloud syncs into (Calendar.sqlitedb), whose occurrence cache
            already has repeating events laid out. Suggested events ("Found in Mail") and
            declined or cancelled ones are left out. Nothing launches Calendar.
  mail      unread mail in Apple Mail's inboxes (its Envelope Index): how many, and the newest
            five by sender and subject. Apple Mail holds his iCloud mail. His Microsoft 365 mail
            lives in the new Outlook, whose store (HxStore.hxd) is a closed format with no
            scripting to ask it through, so that mail is left out and the push says so.
  presence  the app in front (lsappinfo), how long since he last typed or pointed (CoreGraphics,
            asked the way the Mac ear asks), whether the screen is locked, and whether the Mac
            is on the home network (the profile's voice.home_ssid or voice.home_gateways, decided
            the way the ear decides it).

Both stores sit behind macOS privacy: only a process with Full Disk Access may open them, and
the python a LaunchAgent starts has none (EventKit gives it only write access, too). This Mac's
own ssh server does have it, so when this process can't open the stores it reads them through
the Pi and back, ssh sunday "ssh trenton-mac mac_live.py read", the way the Pi already reaches
the Mac; that costs about half a second. Should python ever be given Full Disk Access, the
stores are read here and the hop is skipped. Whether access is there is asked of the privacy
database's own file, which answers yes or no without ever putting up a prompt.

The push is ssh sunday 'cat > <path>.tmp && mv <path>.tmp <path>', so the Pi never reads half
a file. When the Pi can't be reached the run ends quietly. A Mac asleep or away simply stops
pushing, and live.py stops trusting what it sent once it is ten minutes old.

    mac_live.py [push] [--dest PATH]    collect and push (what the LaunchAgent runs)
    mac_live.py print                   collect and print the JSON; push nothing
    mac_live.py read                    calendar and mail only, read here, as JSON
    mac_live.py install [--dest PATH]   write ~/Library/LaunchAgents/com.sunday.live.plist, load it
    mac_live.py uninstall               unload it and remove the plist
    mac_live.py status                  whether it is loaded, and how its last run went

--dest is the file on the Pi, relative to its home unless absolute; the default is
voice-assistant/data/live-mac.json. This runs on the python that ships with macOS (3.9), so
it keeps to the standard library and to what that python can parse.
"""
import ctypes
import ctypes.util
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
LABEL = "com.sunday.live"
PLIST = HOME / "Library" / "LaunchAgents" / (LABEL + ".plist")
LOG = HOME / "Library" / "Logs" / "sunday-live.log"
LAST = HOME / "Library" / "Caches" / (LABEL + ".json")
DEFAULT_DEST = "voice-assistant/data/live-mac.json"
EVERY = 60
APPLE_EPOCH = 978307200          # Core Data's 2001-01-01, which both stores count from
CAL_DB = HOME / "Library" / "Group Containers" / "group.com.apple.calendar" / "Calendar.sqlitedb"
ACCOUNTS_DB = HOME / "Library" / "Accounts" / "Accounts4.sqlite"
TCC_DB = HOME / "Library" / "Application Support" / "com.apple.TCC" / "TCC.db"
OUTLOOK = Path("/Applications/Microsoft Outlook.app")
# Calendars that hold guesses rather than his plans, and the reminders' own list.
SKIP_CALENDARS = {"Found in Mail", "Found in Natural Language", "DEFAULT_TASK_CALENDAR_NAME"}
CANCELED, DECLINED = 3, 3        # EKEventStatusCanceled, EKParticipantStatusDeclined
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=5",
       "-o", "ServerAliveCountMax=2"]
# The python every Mac has at the same path, for the hop's far end.
SYSTEM_PYTHON = "/usr/bin/python3"


def _profile() -> dict:
    """The owner's profile (server/mtoa_config.py's file), read directly: this runs alone."""
    explicit = os.environ.get("MTOA_CONFIG")
    for p in ([Path(explicit)] if explicit else
              [HOME / ".claude" / "profile" / "mtoa.json", HOME / ".config" / "mtoa" / "mtoa.json"]):
        try:
            data = json.loads(p.read_text())
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            continue
    return {}


PROFILE = _profile()
PI = os.environ.get("SUNDAY_LIVE_PI") or (PROFILE.get("host") or {}).get("ssh") or "sunday"
DESK = os.environ.get("SUNDAY_LIVE_DESK") or (PROFILE.get("desk") or {}).get("ssh") or "trenton-mac"
VOICE = PROFILE.get("voice") or {}
HOME_SSID = os.environ.get("SUNDAY_HOME_SSID", VOICE.get("home_ssid") or "")
HOME_GATEWAYS = {g for g in os.environ.get("SUNDAY_HOME_GATEWAYS", ",".join(VOICE.get("home_gateways") or []))
                 .lower().split(",") if g}


def _iso(t) -> str:
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


def _ro(path):
    """A read-only connection that still sees what the app has in its write-ahead log."""
    return sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=2)


# ---- presence ------------------------------------------------------------------------------

try:
    _cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
    _cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    _cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int, ctypes.c_uint32]
except (OSError, AttributeError, TypeError):
    _cg = None


def _run(argv, timeout=3) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def idle_seconds():
    """Seconds since the last key or pointer event: CoreGraphics, which needs no permission, else
    the HID system's own count."""
    if _cg is not None:
        try:
            return round(_cg.CGEventSourceSecondsSinceLastEventType(1, 0xFFFFFFFF), 1)
        except (OSError, ValueError):
            pass
    m = re.search(r'"HIDIdleTime" = (\d+)', _run(["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-d", "4"]))
    return round(int(m.group(1)) / 1e9, 1) if m else None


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


def at_home():
    """On the home network, decided as the Mac ear decides it: the Wi-Fi's name where macOS
    shows it, else its router's hardware address. None where the profile names no home."""
    if not HOME_SSID and not HOME_GATEWAYS:
        return None
    m = re.search(r"^\s*SSID : (.+)$", _run(["/usr/sbin/ipconfig", "getsummary", "en0"]), re.M)
    if m and m.group(1).strip() != "<redacted>" and HOME_SSID:
        return m.group(1).strip() == HOME_SSID
    gw = _run(["/usr/sbin/ipconfig", "getoption", "en0", "router"]).strip()
    if not gw:
        return False
    mac = re.search(r" at ([0-9a-f:]+) ", _run(["/usr/sbin/arp", "-n", gw]))
    if not mac:
        return False
    norm = lambda s: ":".join(p.zfill(2) for p in s.lower().split(":"))
    return norm(mac.group(1)) in {norm(g) for g in HOME_GATEWAYS}


def presence(now) -> dict:
    locked = screen_locked()
    return {"at": now, "idle_s": idle_seconds(), "front_app": None if locked else front_app(),
            "locked": locked, "home": at_home()}


# ---- the two stores ------------------------------------------------------------------------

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
    """The newest version of Apple Mail's envelope index (V10 on this macOS)."""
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


def read_through_hop(now) -> dict:
    """The same read, run by this Mac's ssh server, which has Full Disk Access, by way of the Pi."""
    far = " ".join(shlex.quote(x) for x in (SYSTEM_PYTHON if Path(SYSTEM_PYTHON).exists() else sys.executable,
                                             str(HERE), "read"))
    inner = " ".join(shlex.quote(x) for x in SSH + [DESK, far])
    try:
        p = subprocess.run(SSH + [PI, inner], capture_output=True, text=True, timeout=20)
        got = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        got, p = None, e
    if not isinstance(got, dict):
        why = getattr(p, "stderr", "") or str(p)
        why = (why.strip().splitlines() or ["no answer"])[-1][:200]
        return {"errors": {"calendar": "the hop failed: " + why, "mail": "the hop failed: " + why}}
    got["via"] = "hop"
    return got


def collect() -> dict:
    now = time.time()
    doc = {"at": now, "machine": "mac", "presence": presence(now)}
    stores = read_here(now) if can_open_stores() else read_through_hop(now)
    stores.setdefault("via", "here")
    doc.update(stores)
    return doc


# ---- push, and the LaunchAgent -------------------------------------------------------------

def _remote_path(dest) -> str:
    dest = dest or DEFAULT_DEST
    return dest[2:] if dest.startswith("~/") else dest


def push(doc, dest=None):
    """Write the doc on the Pi whole: into <path>.tmp, then moved over <path>."""
    path = shlex.quote(_remote_path(dest))
    p = subprocess.run(SSH + [PI, "cat > %s.tmp && mv %s.tmp %s" % (path, path, path)],
                       input=json.dumps(doc, separators=(",", ":")), capture_output=True, text=True, timeout=15)
    if p.returncode != 0:
        raise RuntimeError((p.stderr.strip().splitlines() or ["ssh exited %d" % p.returncode])[-1][:200])


def _last() -> dict:
    try:
        return json.loads(LAST.read_text())
    except (OSError, ValueError):
        return {}


def run_push(dest=None) -> int:
    """One run: collect, push, and note how it went. A line reaches the log only when the outcome
    changes, so a Pi that is down for a day writes two lines, not fourteen hundred."""
    began = time.monotonic()
    doc = collect()
    error = None
    try:
        push(doc, dest)
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        error = "couldn't push to %s: %s" % (PI, e)
    store_errors = doc.get("errors") or {}
    state = {"at": doc["at"], "ok": error is None, "error": error, "store_errors": store_errors,
             "via": doc.get("via"), "took": round(time.monotonic() - began, 2),
             "events": len((doc.get("calendar") or {}).get("events") or []),
             "unread": (doc.get("mail") or {}).get("unread"), "dest": _remote_path(dest)}
    before = _last()
    if (before.get("ok"), before.get("error"), before.get("store_errors")) != (state["ok"], error, store_errors):
        line = "pushed via %s" % state["via"] if error is None else error
        if store_errors:
            line += " (%s)" % "; ".join("%s: %s" % kv for kv in store_errors.items())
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
