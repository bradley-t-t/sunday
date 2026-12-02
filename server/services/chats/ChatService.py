#!/usr/bin/env python3
"""Every Claude chat running on the owner's machines, as one list.

A chat is a Claude Code session the owner is having: one in the Claude app's Code tab or one in a
terminal, on the Pi, the Mac or the PC. A chat open in the app but between turns, with no process
of its own, still counts while it is not archived and was active in the last day. Each running
session leaves a record in ~/.claude/sessions (its process id, its name, and whether it is busy
or idle); SCAN (the text of ChatScanService.py, read in at import) reads those on one machine, keeps
the ones whose process is alive and that a person is driving (not the `claude -p` runs Sunday and
its checks start), and works out from the end of each transcript and the Claude app's own record
whether the chat is waiting on the owner.
The Pi runs SCAN here and, over ssh, on the Mac (desk.ssh) and the PC (pc.ssh); the voice server
merges the three with the background jobs it is running into one list, sends it to every popup
and serves it at /chats.

Each chat: {"id", "title", "status", "since", "at", "created", "summary", "project", "link",
"turns", "asked", "said", "on"}. status is "waiting" (it asked the owner something and is stopped until
the owner answers), "working", "error" (its last turn failed), "idle" (its turn is done) or, in the
history, "closed" (archived, or a terminal session that ended). since is when it went into that
status, at its last activity and created its start, all in ms. summary is the app's own line on
where it stands, project the folder it works in, link the claude:// address that opens it in the
Claude app, turns how many turns it has had, and asked and said the last thing the owner asked and the
last thing said back. on is the machine it is on ("core", "desk" or "pc"): never shown, only
used to know whether a link opens where the popup runs.

The history (/chats/history) is every conversation of the last month that is not live: the app's
sessions, archived or not, and terminal sessions, read on demand and cached.

    ChatService.py            print the list once, as the voice server would build it
    ChatService.py history    print the history, as /chats/history serves it
    ChatService.py scan       print SCAN's view of this machine alone
"""

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from utils.commands.CommandUtility import ssh_argv

# Runs on each machine as plain Python 3 with no dependencies, the Mac and the PC over ssh with
# the script on stdin. It prints one JSON list.
SCAN = (Path(__file__).resolve().parent / "ChatScanService.py").read_text(encoding="utf-8")

ORDER = {"waiting": 0, "working": 1, "error": 2, "idle": 3}
SSH = {"connect_timeout": 6, "alive": 15,
       "options": ("ControlMaster=auto", "ControlPath=/tmp/sunday-chats-%C", "ControlPersist=600")}


def ordered(rows: list) -> list:
    """Waiting on the owner first, then working, then failed, then done; newest first in each."""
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
        self._past = None       # (rows, when) of the last history read
        self._quiet = set()     # hosts whose silence is already logged

    @staticmethod
    def role(host: dict | None) -> str:
        """Which of the owner's machines a row came from, kept out of sight: "core" (here), "desk" or
        "pc". The popups only use it to know whether a chat can be opened where they run."""
        return "core" if host is None else host.get("role") or "desk"

    async def conversation(self, sid: str, on: str) -> list:
        """Every message of one conversation, read off the machine it is on."""
        if not re.fullmatch(r"[0-9A-Za-z-]{8,64}", sid or ""):
            return []
        host = None if on == "core" else next((h for h in self.hosts if self.role(h) == on), False)
        if host is False:
            return []
        out = await self.run(host, f"MODE = 'log'\nSID = {sid!r}\n" + SCAN, 60)
        return [m for m in out if isinstance(m, dict) and m.get("text")]

    async def run(self, host: dict | None, script: str, timeout: float):
        """SCAN (or a variant) run here or on a host, and the JSON it printed last."""
        if host is None:
            cmd = [sys.executable, "-"]
        else:
            cmd = ssh_argv(host["ssh"], host.get("python") or "python3", "-", **SSH)
        proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(script.encode()), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise
        return json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])

    async def scan(self, host: dict | None, mode: str = "live") -> list:
        script = SCAN if mode == "live" else f"MODE = {mode!r}\n" + SCAN
        rows = await self.run(host, script, 20 if mode == "live" else 90)
        on = self.role(host)
        return [{**r, "on": on} for r in rows if isinstance(r, dict) and r.get("id")]

    async def refresh(self) -> list:
        keys = [None, *self.hosts]
        got = await asyncio.gather(*(self.scan(h) for h in keys), return_exceptions=True)
        now = time.time()
        for h, rows in zip(keys, got):
            key = "here" if h is None else h["ssh"]
            if isinstance(rows, Exception):
                if self.log and key not in self._quiet:
                    self.log.info("chats: %s did not answer (%s)", key, type(rows).__name__)
                    self._quiet.add(key)
                continue
            self._quiet.discard(key)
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
            self._quiet.discard("the jobs")
        except Exception:
            if self.log and "the jobs" not in self._quiet:
                self.log.exception("chats: the jobs could not be listed")
            self._quiet.add("the jobs")
        merged = ordered(merged)
        if merged != self.rows:
            self.rows = merged
            if self.on_change:
                self.on_change(merged)
        return merged

    async def history(self, fresh: float = 60.0) -> list:
        """Every conversation of the last month on every machine that is not in the live list,
        newest first: the app's archived sessions, the open ones gone quiet, and terminal ones.
        Read on demand and kept for `fresh` seconds."""
        if self._past and time.time() - self._past[1] < fresh:
            return self._past[0]
        keys = [None, *self.hosts]
        got = await asyncio.gather(*(self.scan(h, "history") for h in keys), return_exceptions=True)
        ids = {r["id"] for r in self.rows}
        rows = []
        for h, part in zip(keys, got):
            if isinstance(part, Exception):
                if self.log:
                    self.log.info("chats: %s gave no history (%s)", "here" if h is None else h["ssh"], type(part).__name__)
                continue
            for r in part:
                if r["id"] not in ids:
                    ids.add(r["id"])
                    rows.append(r)
        rows.sort(key=lambda r: -(r.get("at") or 0))
        self._past = (rows[:400], time.time())
        return self._past[0]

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
        out.append({"ssh": config.get("desk.ssh", ""), "python": config.get("desk.python", "") or "python3", "role": "desk"})
    if config.get("pc.ssh", ""):
        out.append({"ssh": config.get("pc.ssh", ""), "python": config.get("pc.python", "") or "python", "role": "pc"})
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["scan"]:
        exec(compile(SCAN, "scan", "exec"))
        sys.exit(0)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from constants.profiles import MTOAConfig as mtoa_config
    c = Chats(hosts_from_config(mtoa_config))
    if sys.argv[1:] == ["history"]:
        rows = asyncio.run(c.history())
    else:
        rows = asyncio.run(c.refresh())
    print(json.dumps(rows, indent=2))
