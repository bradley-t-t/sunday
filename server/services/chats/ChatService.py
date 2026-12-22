#!/usr/bin/env python3
"""Every Claude chat on the Pi, Mac and PC as one list (the `chats` event), built by running
ChatScanService.py on each machine. Times are in ms. Usage: ChatService.py [scan]."""

import asyncio
import json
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
    """Rescans every host each `every` seconds. A silent host keeps its last list for `hold` seconds,
    so a slow ssh never makes the list blink."""

    def __init__(self, hosts: list, jobs=None, on_change=None, log=None, every: float = 8.0, hold: float = 45.0):
        self.hosts = [h for h in hosts if h.get("ssh")]
        self.jobs = jobs or (lambda: [])
        self.on_change = on_change
        self.log = log
        self.every, self.hold = every, hold
        self.seen = {}          # host key -> (rows, when)
        self.rows: list = []
        self._quiet = set()     # hosts whose silence is already logged

    async def scan(self, host: dict | None) -> list:
        """SCAN run here or on a host: the chats it found there."""
        if host is None:
            cmd = [sys.executable, "-"]
        else:
            cmd = ssh_argv(host["ssh"], host.get("python") or "python3", "-", **SSH)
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
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from constants.profiles import OwnerConfig as owner_config
    c = Chats(hosts_from_config(owner_config))
    print(json.dumps(asyncio.run(c.refresh()), indent=2))
