"""Jobs on the Mac: handed to the desk there, or run as a session of their own over ssh, and tried again while
the Mac doesn't answer. JobService.py's JobRunner holds the one JobMac."""

import asyncio
import json
import os
import shlex
import time
from collections import deque

from services.jobs.JobHookService import JOBS_FILE
from utils.commands.CommandUtility import ssh_argv
from constants.jobs.JobConfig import MAC_HOURS, MAC_RETRY_S, MAC_WAITING, MAC_WAIT_HOURS, log
from services.jobs.JobProcessService import _Live, _error_code, _read_errs, _token
from utils.jobs.JobPhraseUtility import _config


class JobMac:
    """Starts, watches and passes words to the jobs on the Mac. `session` runs the ones the desk doesn't take,
    `finish` settles a job, and `spawn` runs a coroutine as one of the runner's own tasks."""

    def __init__(self, store, commands: dict, spawn, session, *, finish, here, port: int, python: str):
        self.store = store
        self.commands = commands
        self.spawn = spawn
        self.session = session
        self.finish = finish
        self.here = here
        self.port = port
        self.python = python

    def _mac_spec(self, rec: dict) -> dict:
        task = rec["task"] + ("\n\n(Finish all of it: a change is done when it is landed, released and live, "
                              "and when it is in the iPhone app, installed on his phone. Check each part he asked for "
                              "before you report.)")
        if rec.get("cut"):
            task += (f"\n\n(A first try at this job was cut off partway: {rec['cut']}. Check what it already did "
                     "before you redo anything, and don't undo what's done.)")
        return {"id": rec["id"], "folder": rec["folder"], "task": task, "asked": rec["asked"],
                "here": str(self.here), "port": self.port, "python": self.python, "jobs": str(JOBS_FILE)}

    def start_argv(self, rec: dict) -> list:
        return [self.python, str(JOBS_FILE), "_mac", json.dumps(self._mac_spec(rec))]

    def session_argv(self, rec: dict, ev: dict) -> list:
        mac = ev.get("ssh") or _config().get("desk.ssh", "")
        resume = f" --resume {shlex.quote(rec['session'])}" if rec.get("cut") and rec.get("session") else ""
        script = (f"cd {shlex.quote(ev.get('folder') or rec['folder'])} && claude -p{resume} --input-format stream-json "
                  "--output-format stream-json --verbose --replay-user-messages --permission-mode bypassPermissions")
        # As RelayMachineService.py's on(): the Pi's token goes over stdin, never on a command line.
        remote = ("IFS= read -r CLAUDE_CODE_OAUTH_TOKEN; export CLAUDE_CODE_OAUTH_TOKEN; exec zsh -lc "
                  + shlex.quote(script))
        return ssh_argv(mac, remote, alive=30)

    def relay_send_argv(self, rec: dict, message: str) -> list:
        return [self.python, str(self.here / "services" / "relays" / "RelayService.py"), "send", "desk", message]

    def tell_argv(self, rec: dict, message: str) -> list:
        return [self.python, str(JOBS_FILE), "_mac_tell", json.dumps({"here": str(self.here), "message": message})]

    async def run(self, n: int, live: _Live):
        """Start a Mac job, waiting for the Mac while it doesn't answer (MAC_WAIT_HOURS)."""
        while await self._try_mac(n, live):
            row = self.store.row(n)
            if live.stopping or row["status"] != "running":
                return
            if time.time() - (row["started"] or row["created"] or time.time()) > MAC_WAIT_HOURS * 3600:
                self.finish(n, "failed", error=f"unreachable: the Mac didn't answer for {MAC_WAIT_HOURS:g} hours")
                return
            if not live.mac_waiting:
                log.info("job %s: the Mac isn't answering; trying again every %gs", row["id"], MAC_RETRY_S)
            live.mac_waiting = True
            self.store.update(n, progress=MAC_WAITING, how="waiting")
            await asyncio.sleep(MAC_RETRY_S)

    async def resume(self, n: int, live: _Live):
        """Pick a headless Mac job back up on its own session over ssh, waiting for the Mac while
        it doesn't answer (MAC_WAIT_HOURS), as a new one does."""
        since = time.time()
        while True:
            row = self.store.row(n)
            if live.stopping or row["status"] != "running":
                return
            got = await self.session.run(n, live, self.commands["mac_session"](self.store.rec(row), {"folder": row["folder"]}),
                                      None, {**os.environ}, self.session.resume_prompt(row), (_token() + "\n").encode(),
                                      unreachable_ok=True)
            if got != "unreachable":
                return
            if time.time() - since > MAC_WAIT_HOURS * 3600:
                self.finish(n, "failed", error=f"unreachable: the Mac didn't answer for {MAC_WAIT_HOURS:g} hours")
                return
            if not live.mac_waiting:
                log.info("job %s: the Mac isn't answering to pick it back up; trying every %gs", row["id"], MAC_RETRY_S)
            live.mac_waiting = True
            self.store.update(n, progress=MAC_WAITING)
            await asyncio.sleep(MAC_RETRY_S)

    async def _try_mac(self, n: int, live: _Live) -> bool:
        """One try at starting a Mac job. True when the Mac didn't answer, so it is tried again."""
        row = self.store.row(n)
        proc = await asyncio.create_subprocess_exec(
            *self.commands["mac_start"](self.store.rec(row)), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True)
        live.helper = proc
        errs = deque(maxlen=20)
        err_task = self.spawn(_read_errs(proc, errs))
        try:
            async for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if self.store.row(n)["status"] != "running" and not live.stopping:
                    return
                what = ev.get("event")
                if what == "folder":
                    if not ev.get("ok") and ev.get("why") == "unreachable":
                        await proc.wait()
                        return True
                    live.folder_checked = True
                    if not ev.get("ok"):
                        self.finish(n, "failed", error=f"{ev.get('why') or 'error'}: {ev.get('detail') or ''}".strip())
                        return
                    self.store.update(n, folder=ev.get("folder") or row["folder"], how="checked")
                elif what == "desk":
                    live.route = "desk"
                    self.store.update(n, how="desk", progress="with the desk on the Mac")
                    if live.stopping:
                        self.tell_desk(n, self.stop_message(row))
                        return
                    for words_ in live.early:
                        self.relay_change(n, words_)
                    live.early = []
                    self.spawn(self.desk_watch(n, (self.store.row(n)["started"] or time.time()) + MAC_HOURS * 3600))
                    return
                elif what == "not_live":
                    live.route = "headless"
                    self.store.update(n, how="headless", progress="running on its own on the Mac")
                    if live.stopping:
                        return
                    await self.session.run(n, live, self.commands["mac_session"](self.store.rec(self.store.row(n)), ev), None,
                                        {**os.environ}, ev.get("prompt") or row["task"], (_token() + "\n").encode())
                    return
            await proc.wait()
            if self.store.row(n)["status"] == "running" and not live.stopping:
                tail = " ".join(errs)[-400:]
                if _error_code(tail) == "unreachable" and not live.folder_checked:
                    return True
                self.finish(n, "failed", error=f"{_error_code(tail)}: starting it on the Mac ended with no word "
                                                f"(exit {proc.returncode}) {tail}".strip())
        finally:
            err_task.cancel()

    async def desk_watch(self, n: int, deadline: float):
        await asyncio.sleep(max(0.0, deadline - time.time()))
        if self.store.row(n)["status"] == "running":
            self.finish(n, "failed", error=f"no_word: nothing back from the desk in {MAC_HOURS:g} hours")

    def stop_message(self, row) -> str:
        return (f"Stop job {row['id']} now: stop the agent working on it and don't finish it. It was this task: "
                f"{row['task'][:400]}")

    def tell_desk(self, n: int, message: str):
        self.spawn(self._quiet_run(self.commands["mac_tell"](self.store.rec(self.store.row(n)), message), 360))

    def relay_change(self, n: int, words_: str):
        row = self.store.row(n)
        message = f"{words_}\n\n(This is about job {row['id']}, which you have running: {row['task'][:400]})"
        self.spawn(self._quiet_run(self.commands["relay_send"](self.store.rec(row), message), 60))

    @staticmethod
    async def _quiet_run(argv: list, timeout: float):
        try:
            p = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL,
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                     start_new_session=True)
            out, err = await asyncio.wait_for(p.communicate(), timeout)
            if p.returncode:
                log.warning("%s exited %s: %s", argv[1:3], p.returncode, (err or out).decode(errors="replace")[-300:])
        except (OSError, asyncio.TimeoutError) as e:
            log.warning("%s did not finish: %s", argv[1:3], e)
