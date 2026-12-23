#!/usr/bin/env python3
"""Full-text index of what was said in every Claude Code chat here and on the Macs: a record of words,
never a source for what is true now. Usage: sync | search "q" | recent | read <session> | desk."""

import argparse
import calendar
import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # when imported from another directory
from constants.profiles import OwnerConfig as owner_config  # noqa: E402  the owner's names and hosts; see OwnerConfig.py
from constants.servers.ServerConstants import VOICE_PORT_DEFAULT  # noqa: E402
from utils.commands.CommandUtility import ssh_argv  # noqa: E402
from utils.environments.EnvironmentUtility import env_int  # noqa: E402

DB = Path(os.environ.get("TRANSCRIPTS_DB", Path(__file__).resolve().parents[2] / "data" / "transcripts.sqlite3"))
# "mac" is the always-on Mac, "macbook" the owner's laptop when that is another machine.
MACS = [("mac", owner_config.get("desk.ssh", "")), ("macbook", owner_config.get("macbook.ssh", ""))]
# The always-on Mac unread this long is raised, not taken for sleep; a shorter gap is a passing blip.
DESK_SILENCE = env_int("TRANSCRIPTS_DESK_SILENCE", 30 * 60)
PORT = env_int("VOICE_PORT", VOICE_PORT_DEFAULT)   # the voice server that tells the popups of the work

# Live Chat visitors' words are a stranger's, kept by Live Chat only 72 hours, so the index never
# holds them: their folders are not read, and visitor chats already indexed drop on every sync.
LIVE_CHAT_CONFIG = Path.home() / "live-agent" / "config.json"


def visitor_dirs() -> list:
    dirs = {str(Path.home() / "live-agent" / "scratch")}
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        dirs.add(json.loads(LIVE_CHAT_CONFIG.read_text())["scratch_dir"])
    return sorted(d.rstrip("/") for d in dirs if d)


def drop_visitors(c: sqlite3.Connection, dirs: list) -> int:
    """Remove every visitor chat from the index and return how many there were."""
    where = " or ".join("cwd = ? or cwd like ?" for _ in dirs)
    args = [a for d in dirs for a in (d, d + "/%")]
    ids = [r[0] for r in c.execute(f"select id from sessions where {where}", args)]
    for sid in ids:
        c.execute("delete from messages where session = ?", (sid,))
        c.execute("delete from sessions where id = ?", (sid,))
    c.commit()
    return len(ids)

EXTRACT = r'''
import json, os, re, sys, time
from pathlib import Path
since = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
skip = sys.argv[2:]     # project folders of Live Chat's visitor sessions, never read
root = Path.home() / ".claude" / "projects"
noise = re.compile(r"<(system-reminder|command-[a-z-]+|local-command-[a-z]+|task-notification)>.*?</\1>", re.S)

def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            out.append(b.get("text", ""))
    return "\n".join(out)

for f in root.glob("*/*.jsonl"):
    if any(k in f.parent.name for k in skip):
        continue
    try:
        mtime = f.stat().st_mtime
    except OSError:
        continue
    if mtime <= since:
        continue
    title = custom = cwd = None
    msgs = []
    try:
        for line in open(f, errors="replace"):
            if '"type":"user"' not in line and '"type":"assistant"' not in line and 'itle"' not in line:
                continue
            try:
                m = json.loads(line)
            except ValueError:
                continue
            t = m.get("type")
            if t == "ai-title":
                title = m.get("aiTitle") or title
            elif t == "custom-title":
                custom = m.get("customTitle") or custom
            elif t in ("user", "assistant"):
                if m.get("isSidechain") or m.get("isMeta") or m.get("toolUseResult") is not None:
                    continue
                cwd = m.get("cwd") or cwd
                text = noise.sub("", text_of((m.get("message") or {}).get("content"))).strip()
                if not text or text.startswith("[Request interrupted"):
                    continue
                msgs.append([m.get("timestamp", ""), t, text[:6000]])
    except OSError:
        continue
    if msgs:
        print(json.dumps({"session": f.stem, "title": custom or title or "", "cwd": cwd or "",
                          "mtime": mtime, "messages": msgs}))
'''


def db() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.executescript("""
        create table if not exists sessions (
            id text primary key, machine text, title text, cwd text,
            started text, updated text, mtime real, turns integer);
        create virtual table if not exists messages using fts5(
            session unindexed, ts unindexed, role unindexed, text, tokenize = 'porter');
        create table if not exists sync_state (machine text primary key, since real);
    """)
    return c


def ingest(c: sqlite3.Connection, machine: str, lines) -> int:
    n = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        s = json.loads(line)
        msgs = s["messages"]
        c.execute("delete from messages where session = ?", (s["session"],))
        c.executemany("insert into messages (session, ts, role, text) values (?, ?, ?, ?)",
                      [(s["session"], ts, role, text) for ts, role, text in msgs])
        c.execute("""insert into sessions (id, machine, title, cwd, started, updated, mtime, turns)
                     values (?, ?, ?, ?, ?, ?, ?, ?)
                     on conflict(id) do update set title = excluded.title, cwd = excluded.cwd,
                       updated = excluded.updated, mtime = excluded.mtime, turns = excluded.turns""",
                  (s["session"], machine, s["title"], s["cwd"], msgs[0][0], msgs[-1][0], s["mtime"], len(msgs)))
        n += 1
    return n


def sync(args):
    c = db()
    started = time.time()
    sources = [("sunday", [sys.executable, "-c", EXTRACT])]
    # A Mac that sleeps mid-read drops the link without closing it; keepalives end ssh within a minute.
    sources += [(name, ssh_argv(host, "python3", "-", alive=15)) for name, host in MACS if host]
    read, missed = [], []
    visitors = visitor_dirs()
    skip = [d.replace("/", "-") for d in visitors]     # how Claude Code names a folder's project
    for machine, cmd in sources:
        row = c.execute("select since from sync_state where machine = ?", (machine,)).fetchone()
        since = row[0] if row else 0.0
        try:
            p = subprocess.run(cmd + [str(since)] + skip, input=EXTRACT if cmd[0] == "ssh" else None,
                               capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            print(f"{machine}: unreachable (no answer in 600 seconds)")
            missed.append(machine)
            continue
        if p.returncode != 0:
            print(f"{machine}: unreachable ({p.stderr.strip()[:120]})")
            missed.append(machine)
            continue
        n = ingest(c, machine, p.stdout.splitlines())
        # A little overlap, so a file written during the read is picked up next time.
        c.execute("insert into sync_state values (?, ?) on conflict(machine) do update set since = excluded.since",
                  (machine, started - 120))
        c.commit()
        print(f"{machine}: {n} sessions updated")
        read.append(f"{machine}: {n} sessions updated")
    dropped = drop_visitors(c, visitors)
    if dropped:
        read.append(f"{dropped} visitor chats dropped from the index")
    # routine-deliver.py closes the routine's ticket only on a log it reads as ok, from this line.
    # The laptop asleep stays ok by design. This machine's own transcripts failing to read is not,
    # and neither is the always-on Mac going unread past DESK_SILENCE: it never sleeps, so its
    # silence means its chats have stopped reaching the index.
    desk_quiet = 0
    if "mac" in missed:
        row = c.execute("select since from sync_state where machine = 'mac'").fetchone()
        desk_quiet = int((started - ((row[0] + 120) if row else 0)) // 60)
    if "sunday" in missed:
        print("ROUTINE-STATUS: attention this machine's own transcripts could not be read")
    elif desk_quiet * 60 > DESK_SILENCE:
        print(f"ROUTINE-STATUS: attention the always-on Mac has not answered for {desk_quiet} minutes, "
              "so its chats are not reaching the index")
    else:
        print("ROUTINE-STATUS: ok " + "; ".join(read)
              + (f"; {', '.join(missed)} not reachable, so asleep" if missed else ""))


def ago(iso: str) -> str:
    try:
        t = time.mktime(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except ValueError:
        return iso
    d = time.time() - t
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return f"{int(d // 86400)} days ago"


# Judge, relay and test sessions: their titles echo the work they judged, but they never did it,
# so asking them for status gets an answer from the brief alone.
MACHINERY_CWDS = ("/gate-test", "/barge-test", "/voice-assistant/data")
MACHINERY_OPENERS = (
    "Call ListAgents.", "You are the second stage of a stop-check", "You check one", "Reply with JSON only",
    "Sunday is a voice assistant. Below is", "SUNDAY WAS ANSWERING:", "HIS QUESTION:", "RULES TO JUDGE:",
    "This is an announcement:", "This is an late answer:", "The assistant just said:",
    "Transcript:", "You enforce four rules", "You screen what",
    "EARLIER EXCHANGES", "HIS NEW QUESTION", "(Context only.", "(The conversation so far",
)


def opener(c: sqlite3.Connection, sid: str) -> str:
    row = c.execute("select text from messages where session = ? and role = 'user' order by rowid limit 1",
                    (sid,)).fetchone()
    return (row[0] if row else "").lstrip()


def machinery(c: sqlite3.Connection, sid: str, cwd: str) -> bool:
    """True for a session that only ever judged, relayed or tested: never a place work was done."""
    cwd = cwd or ""
    if cwd == "/tmp" or cwd.startswith("/tmp/") or any(m in cwd for m in MACHINERY_CWDS):
        return True
    first = opener(c, sid)
    if first.startswith("[") and "] " in first[:40] and not first.startswith(("[SCHEDULED", "[ROUTINE")):
        first = first.split("] ", 1)[1]     # the brain's own "[Monday 7:50 PM] ..." turns
    return first.startswith(MACHINERY_OPENERS)


# The Mac chat that takes voice work, found by the profile's desk.session id; this title is the
# fallback when the profile has none.
DESK_TITLE = "Sunday Desk"
NO_DESK = "the desk chat can't be found: set desk.session in the profile to its session id"


def by_id(c: sqlite3.Connection, sid: str):
    """(id, machine, cwd, title) of the first chat whose id starts with this, or None."""
    return c.execute("select id, machine, cwd, title from sessions where id like ?", (sid + "%",)).fetchone()


def desk_row(c: sqlite3.Connection):
    """(id, machine, cwd, title) of the desk chat, or None when it can't be found."""
    sid = owner_config.get("desk.session", "")
    if sid:
        row = by_id(c, sid)
        if row:
            return row
    return c.execute("select id, machine, cwd, title from sessions where title = ? order by rowid desc",
                     (DESK_TITLE,)).fetchone()


def desk(args):
    row = desk_row(db())
    if not row:
        sys.exit(NO_DESK)
    print(f"{row[0]}  {row[3] or '(untitled)'}  [{row[1]} {where(row[2])}]")


def when(iso: str) -> str:
    """A message's own time, said as a person would: "Thursday October 8 at 10:43 PM"."""
    try:
        t = calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))     # written in UTC
    except ValueError:
        return iso or "an unknown time"
    lt = time.localtime(t)
    return time.strftime("%A %B %-d at %-I:%M %p", lt) + ("" if lt.tm_year == time.localtime().tm_year
                                                          else time.strftime(", %Y", lt))


RECORD = ("Records of what was said in chats, each with when it was written. A record is not a source: "
          "check any fact in it at its source before saying it.")


def where(cwd: str) -> str:
    host = owner_config.get("host.home", "")
    for home in (owner_config.get("desk.home", ""), owner_config.get("macbook.home", "")):
        if home:
            cwd = cwd.replace(home.rstrip("/") + "/", "~/")
    if host:
        cwd = cwd.replace(host.rstrip("/") + "/", "sunday:~/")
    return cwd


def search(args):
    """The best-matching sessions, each by its best line with when and who. Ranked by the line's age,
    not the session's, since an open chat holds week-old lines."""
    c = db()
    q = " OR ".join(f'"{w}"' for w in args.query.replace('"', " ").split() if len(w) > 2) or '""'
    rows = c.execute("""
        with hits as (
            select session, ts, role, bm25(messages) score, snippet(messages, 3, '[', ']', ' ... ', 24) snip
            from messages where messages match ?),
        best as (
            select session, ts, role, score, snip,
                   row_number() over (partition by session order by score) n,
                   count(*) over (partition by session) hits
            from hits)
        select b.session, s.title, s.machine, s.cwd, b.ts, b.role, b.hits, b.snip
        from best b join sessions s on s.id = b.session
        where b.n = 1
        order by b.score + (julianday('now') - julianday(substr(b.ts, 1, 19))) * 0.6
        limit ?""", (q, args.limit * 6)).fetchall()
    rows = people_only(c, rows, args.limit)
    if rows:
        print(RECORD)
    for sid, title, machine, cwd, ts, role, hits, snip in rows:
        print(f"{sid}  {title or '(untitled)'}  [{machine} {where(cwd)}, {hits} matching messages]")
        print(f"    written {when(ts)} by {'him' if role == 'user' else 'the chat'}: {snip}")
    if not rows:
        print("no matching sessions")


def people_only(c, rows, limit: int) -> list:
    """The first `limit` of these rows (id first, folder fourth) that are chats and not machinery."""
    return [r for r in rows if not machinery(c, r[0], r[3])][:limit]


def recent(args):
    c = db()
    rows = c.execute("""select id, title, machine, cwd, updated, turns from sessions
                        where julianday('now') - julianday(substr(updated, 1, 19)) < ?
                        order by updated desc limit ?""", (args.days, args.limit * 8)).fetchall()
    rows = people_only(c, rows, args.limit)
    for sid, title, machine, cwd, updated, turns in rows:
        print(f"{sid}  {title or '(untitled)'}  [{machine} {where(cwd)}, {ago(updated)}, {turns} messages]")


def read(args):
    c = db()
    s = c.execute("select id, title, machine, cwd from sessions where id like ?", (args.session + "%",)).fetchone()
    if not s:
        sys.exit("no such session")
    print(RECORD)
    print(f"{s[1]}  [{s[2]} {where(s[3])}]")
    rows = c.execute("select ts, role, text from messages where session = ? order by rowid", (s[0],)).fetchall()
    for ts, role, text in rows[-args.tail:]:
        print(f"\n--- written {when(ts)} by {'him' if role == 'user' else 'the chat'}\n{text[:args.chars]}")


@contextlib.contextmanager
def working(kind: str, label: str, status: str = "Working"):
    """Tell the popups of this piece of work while it runs. Never fails the work."""
    tid = f"{kind.lower().replace(' ', '-')}-{os.getpid()}-{time.time_ns()}"

    def tell(**q):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/activity?" + urllib.parse.urlencode(q), timeout=2).read()
        except OSError:
            pass

    tell(state="start", id=tid, kind=kind, label=label, status=status, pid=os.getpid())
    try:
        yield
    finally:
        tell(state="end", id=tid)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync").set_defaults(fn=sync)
    p = sub.add_parser("search"); p.add_argument("query"); p.add_argument("--limit", type=int, default=8); p.set_defaults(fn=search)
    p = sub.add_parser("recent"); p.add_argument("--days", type=float, default=3); p.add_argument("--limit", type=int, default=25); p.set_defaults(fn=recent)
    p = sub.add_parser("read"); p.add_argument("session"); p.add_argument("--tail", type=int, default=30)
    p.add_argument("--chars", type=int, default=1500); p.set_defaults(fn=read)
    sub.add_parser("desk").set_defaults(fn=desk)
    a = ap.parse_args()
    if a.cmd in ("sync", "desk"):
        a.fn(a)      # the five-minute refresh is housekeeping, not something anyone is waiting on
        return
    label = {"search": lambda: f"Searching Chats: {a.query}", "recent": lambda: "Listing Recent Chats",
             "read": lambda: f"Reading Chat {a.session[:8]}"}[a.cmd]()
    with working("Transcripts", label, "Searching"):
        a.fn(a)


if __name__ == "__main__":
    main()
