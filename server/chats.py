#!/usr/bin/env python3
"""Every Claude chat running on his machines, as one list.

A chat is a Claude Code session he is having: one in the Claude app's Code tab or one in a
terminal, on the Pi, the Mac or the PC. A chat open in the app but between turns, with no process
of its own, still counts while it is not archived and was active in the last day. Each running
session leaves a record in
~/.claude/sessions (its process id, its name, and whether it is busy or idle); SCAN below reads
those on one machine, keeps the ones whose process is alive and that a person is driving (not
the `claude -p` runs Sunday and its checks start), and works out from the end of each transcript
and the Claude app's own record whether the chat is waiting on him. The Pi runs SCAN here and,
over ssh, on the Mac (desk.ssh) and the PC (pc.ssh); the voice server merges the three with the
background jobs it is running into one list, sends it to every popup and serves it at /chats.

Each chat: {"id", "title", "status", "since", "at"}. status is "waiting" (it asked him something
and is stopped until he answers), "working", "error" (its last turn failed) or "idle" (its turn
is done). since is when it went into that status and at its last activity, both in ms. Which
machine a chat is on is left out on purpose: the list is one list.

    chats.py            print the list once, as the voice server would build it
    chats.py scan       print SCAN's view of this machine alone
"""

import asyncio
import json
import os
import subprocess
import sys
import time

# Runs on each machine as plain Python 3 with no dependencies, the Mac and the PC over ssh with
# the script on stdin. It prints one JSON list.
SCAN = r'''
import json, os, subprocess, sys, time
from pathlib import Path
H = Path.home()
REG = H / ".claude" / "sessions"
PROJ = H / ".claude" / "projects"
import tempfile
TEMP = {tempfile.gettempdir(), "/tmp/", "/private/tmp/", "/private/var/folders/", "/var/folders/",
        os.path.join(os.environ.get("LOCALAPPDATA", "~"), "Temp")}

def alive():
    try:
        if sys.platform.startswith("linux"):
            return {int(p) for p in os.listdir("/proc") if p.isdigit()}
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            n = 4096
            while True:
                arr = (wintypes.DWORD * n)()
                got = wintypes.DWORD()
                if not ctypes.windll.kernel32.K32EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(got)):
                    return set()
                k = got.value // ctypes.sizeof(wintypes.DWORD)
                if k < n:
                    return set(arr[:k])
                n *= 2
        out = subprocess.run(["ps", "-axo", "pid="], capture_output=True, text=True, timeout=5).stdout
        return {int(x) for x in out.split() if x.isdigit()}
    except Exception:
        return set()

def app_dirs():
    if sys.platform == "darwin":
        return [H / "Library" / "Application Support" / "Claude" / "claude-code-sessions"]
    if os.name == "nt":
        out = []
        if os.environ.get("APPDATA"):
            out.append(Path(os.environ["APPDATA"]) / "Claude" / "claude-code-sessions")
        if os.environ.get("LOCALAPPDATA"):
            for p in (Path(os.environ["LOCALAPPDATA"]) / "Packages").glob("Claude_*"):
                out.append(p / "LocalCache" / "Roaming" / "Claude" / "claude-code-sessions")
        return out
    return [H / ".config" / "Claude" / "claude-code-sessions"]

def app_record(host):
    if not host:
        return {}
    for d in app_dirs():
        for f in d.glob("*/*/" + host + ".json"):
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                return {}
    return {}

def transcript(sid, size=262144):
    for f in PROJ.glob("*/" + sid + ".jsonl"):
        try:
            with open(f, "rb") as fh:
                fh.seek(0, 2)
                end = fh.tell()
                fh.seek(max(0, end - size))
                lines = fh.read().decode("utf-8", "replace").splitlines()
            return (lines[1:] if end > size else lines), f.stat().st_mtime
        except OSError:
            pass
    return [], 0.0

def read(lines):
    custom = ai = prompt = None
    pending, failed = {}, False
    for line in lines:
        if '"type"' not in line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        t = m.get("type")
        if t == "custom-title":
            custom = m.get("customTitle") or custom
        elif t == "ai-title":
            ai = m.get("aiTitle") or ai
        elif t == "last-prompt":
            prompt = m.get("lastPrompt") or prompt
        elif t in ("user", "assistant") and not m.get("isSidechain"):
            content = (m.get("message") or {}).get("content")
            blocks = content if isinstance(content, list) else []
            if t == "assistant":
                failed = bool(m.get("isApiErrorMessage"))
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        pending[b.get("id")] = b.get("name")
            else:
                failed = False
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        pending.pop(b.get("tool_use_id"), None)
    asking = any(n in ("AskUserQuestion", "ExitPlanMode") for n in pending.values())
    return custom or ai, prompt, asking, failed

def short(text, n=70):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"

out = []
seen = set()
live = alive()
try:
    names = os.listdir(REG)
except OSError:
    names = []
for name in names:
    if not name.endswith(".json") or not name[:-5].isdigit() or int(name[:-5]) not in live:
        continue
    try:
        r = json.loads((REG / name).read_text(encoding="utf-8"))
    except Exception:
        continue
    sid = r.get("sessionId")
    entry = str(r.get("entrypoint") or "")
    if not sid or entry.startswith("sdk") or r.get("kind") not in (None, "interactive"):
        continue
    # A check or helper that a hook starts inherits its session's entrypoint, and runs in a
    # scratch folder: not a chat.
    cwd = str(r.get("cwd") or "")
    if any(t and cwd.startswith(t) for t in TEMP):
        continue
    app = app_record(r.get("hostSessionId"))
    if app.get("isArchived") or (entry == "claude-desktop" and not app):
        continue
    lines, mtime = transcript(sid)
    title, prompt, asking, failed = read(lines)
    said = str(r.get("status") or "idle")
    status = "working" if said == "busy" else "idle" if said == "idle" else "waiting"
    wrap = app.get("turnWrapUp") if isinstance(app.get("turnWrapUp"), dict) else {}
    if asking or app.get("interruptedAwaitingPerson") or (status == "idle" and wrap.get("blocked")):
        status = "waiting"
    elif status == "idle" and (failed or (app.get("error") and (app.get("errorAt") or 0) >= (app.get("lastTurnEdgeAt") or 0))):
        status = "error"
    title = r.get("name") or app.get("title") or title or short(prompt) or os.path.basename(cwd.rstrip("/\\")) or "Conversation"
    since = r.get("statusUpdatedAt") or r.get("updatedAt") or r.get("startedAt") or 0
    at = max(int(r.get("updatedAt") or 0), int(app.get("lastActivityAt") or 0), int(mtime * 1000))
    out.append({"id": sid, "title": short(title, 90), "status": status, "since": int(since), "at": at or int(since)})
    seen.add(sid)

# A chat open in the Claude app that is between turns may have no process at all: the app starts
# one when he next writes. Every one not archived and active within IDLE_FOR is still his, so it
# joins the list from the app's own record, idle unless it is waiting on him or failed.
IDLE_FOR = 24 * 3600 * 1000
now_ms = int(time.time() * 1000)
for d in app_dirs():
    for f in d.glob("*/*/*.json"):
        try:
            a = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(a, dict) or not a.get("sessionId") or a.get("isArchived"):
            continue
        sid = a.get("cliSessionId") or a.get("sessionId")
        last = int(a.get("lastActivityAt") or 0)
        if sid in seen or now_ms - last > IDLE_FOR:
            continue
        seen.add(sid)
        lines, mtime = transcript(sid)
        title, prompt, asking, failed = read(lines)
        wrap = a.get("turnWrapUp") if isinstance(a.get("turnWrapUp"), dict) else {}
        if asking or a.get("interruptedAwaitingPerson") or wrap.get("blocked"):
            status = "waiting"
        elif failed or (a.get("error") and (a.get("errorAt") or 0) >= (a.get("lastTurnEdgeAt") or 0)):
            status = "error"
        else:
            status = "idle"
        title = a.get("title") or title or short(prompt) or os.path.basename(str(a.get("cwd") or "").rstrip("/\\")) or "Conversation"
        since = int(a.get("lastTurnEdgeAt") or last)
        out.append({"id": sid, "title": short(title, 90), "status": status, "since": since,
                    "at": max(last, int(mtime * 1000)) or since})
print(json.dumps(out))
'''

ORDER = {"waiting": 0, "working": 1, "error": 2, "idle": 3}
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=15",
       "-o", "ControlMaster=auto", "-o", "ControlPath=/tmp/sunday-chats-%C", "-o", "ControlPersist=600"]


def ordered(rows: list) -> list:
    """Waiting on him first, then working, then failed, then done; newest first in each."""
    return sorted(rows, key=lambda c: (ORDER.get(c.get("status"), 9), -(c.get("at") or 0)))


def job_rows(jobs: list) -> list:
    """Sunday's own background jobs, which are Claude sessions too, as chats."""
    out = []
    for j in jobs or []:
        if j.get("status") not in ("running", "queued"):
            continue
        started = j.get("started") or j.get("created") or 0
        try:
            ms = int(float(started) * (1 if float(started) > 1e12 else 1000))
        except (TypeError, ValueError):
            ms = 0
        title = " ".join(str(j.get("label") or j.get("asked") or j.get("task") or "An operation").split())
        out.append({"id": f"job-{j.get('id')}", "title": title[:90], "status": "working" if j["status"] == "running" else "idle",
                    "since": ms, "at": ms})
    return out


class Chats:
    """Keeps the merged list fresh: SCAN here and on each host every `every` seconds. A host
    that stops answering keeps its last list for `hold` seconds, so a slow ssh never blinks the
    list, and then drops out of it."""

    def __init__(self, hosts: list, jobs=None, on_change=None, log=None, every: float = 8.0, hold: float = 45.0):
        self.hosts = [h for h in hosts if h.get("ssh")]
        self.jobs = jobs or (lambda: [])
        self.on_change = on_change
        self.log = log
        self.every, self.hold = every, hold
        self.seen = {}          # host key -> (rows, when)
        self.rows: list = []

    async def scan(self, host: dict | None) -> list:
        if host is None:
            cmd = [sys.executable, "-"]
        else:
            cmd = [*SSH, host["ssh"], host.get("python") or "python3", "-"]
        proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(SCAN.encode()), 20)
        except asyncio.TimeoutError:
            proc.kill()
            raise
        rows = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])
        return [r for r in rows if isinstance(r, dict) and r.get("id")]

    async def refresh(self) -> list:
        keys = [None, *self.hosts]
        got = await asyncio.gather(*(self.scan(h) for h in keys), return_exceptions=True)
        now = time.time()
        for h, rows in zip(keys, got):
            key = "here" if h is None else h["ssh"]
            if isinstance(rows, Exception):
                if self.log and key not in getattr(self, "_quiet", set()):
                    self.log.info("chats: %s did not answer (%s)", key, type(rows).__name__)
                    self._quiet = getattr(self, "_quiet", set()) | {key}
                continue
            getattr(self, "_quiet", set()).discard(key)
            self.seen[key] = (rows, now)
        merged, ids = [], set()
        for key, (rows, when) in list(self.seen.items()):
            if now - when > self.hold:
                del self.seen[key]
                continue
            for r in rows:
                if r["id"] not in ids:
                    ids.add(r["id"])
                    merged.append(r)
        try:
            merged += [r for r in job_rows(self.jobs()) if r["id"] not in ids]
        except Exception:
            pass
        merged = ordered(merged)
        if merged != self.rows:
            self.rows = merged
            if self.on_change:
                self.on_change(merged)
        return merged

    async def keep(self):
        while True:
            try:
                await self.refresh()
            except Exception:
                if self.log:
                    self.log.exception("chats: the list could not be refreshed")
            await asyncio.sleep(self.every)


def hosts_from_config(config) -> list:
    """The Mac (desk.ssh) and the PC (pc.ssh), as the profile names them."""
    out = []
    if config.get("desk.ssh", ""):
        out.append({"ssh": config.get("desk.ssh", ""), "python": config.get("desk.python", "") or "python3"})
    if config.get("pc.ssh", ""):
        out.append({"ssh": config.get("pc.ssh", ""), "python": config.get("pc.python", "") or "python"})
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["scan"]:
        exec(compile(SCAN, "scan", "exec"))
        sys.exit(0)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mtoa_config
    rows = asyncio.run(Chats(hosts_from_config(mtoa_config)).refresh())
    print(json.dumps(rows, indent=2))
