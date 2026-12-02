"""How a job's work is run: the Claude session on this Pi, and jobs on his Mac. JobService.py's
JobRunner is built on this; it imports nothing from JobService.py."""

import asyncio
import contextlib
import json
import os
import shlex
import signal
import time
from collections import deque

from services.claude_sessions.ClaudeCliService import first_json, once_argv
from services.jobs.JobHookService import JOBS_FILE
from services.jobs.jobHelpers import (CHANGE_GRACE, CHECKS, JOB_HOURS, JUDGE_MODEL, JUDGE_PROMPT, MAC_HOURS, MAC_RETRY_S, MAC_WAITING,
                       MAC_WAIT_HOURS, NO_SESSION, NUDGES, RESUME_DELAY, TURN_REFRESH, UNFINISHED, _Live, _claude_env,
                       _config, _end_group, _error_code, _read_errs, _succeeded, _token, log, render)
from utils.common.commonHelpers import ssh_argv


class JobSession:
    """The part of JobRunner that runs a job's session and reads it to its end."""

    # ------------------------------------------------------------ the Claude session

    def _pi_argv(self, rec: dict) -> list:
        argv = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--replay-user-messages", "--model", self.model, "--permission-mode", "bypassPermissions",
                "--setting-sources", "", "--settings", self.job_settings()]
        if rec.get("cut") and rec.get("session"):
            argv += ["--resume", rec["session"]]
        return argv

    def job_settings(self) -> str:
        """The settings file that puts action_gate in front of a job session's commands."""
        hook = {"type": "command", "command": f"{self.python} {self.here / 'services' / 'actions' / 'ActionGateService.py'} hook", "timeout": 150}
        # Never the running copy: JobService.py's hook refuses a change a release would overwrite.
        live = {"type": "command", "command": f"{self.python} {self.here / 'services' / 'jobs' / 'JobService.py'} hook", "timeout": 20}
        text = json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [hook]},
            {"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit", "hooks": [live]}]}})
        path = self.data / "job_settings.json"
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
        return str(path)

    def _pi_prompt(self, row) -> str:
        news = f"{self.python} {JOBS_FILE} news {row['id']} \"<one plain sentence>\""
        asked = f' He asked: "{row["asked"]}".' if row["asked"] else ""
        return render(
            f"[{time.strftime('%A, %B %-d, %-I:%M %p')}] You are {{assistant}}'s hands on this Pi, doing a job for "
            f"{{user}}, who asked for it by voice.{asked} This is job {row['id']}, and it runs in the background while "
            f"{{he}} gets on with {{his}} day. Work in {row['folder']}.\n\nThe job:\n{row['task']}\n\n"
            + (f"A first try at this job was cut off partway ({row['cut']}). Check what it already did before you "
               "redo anything, and don't undo what's done.\n\n" if row["cut"] else "") +
            "Do the whole job, then check that it really worked (run it, open it, read it back) before you say it's "
            "done. This session ends when you end your turn and nothing comes back to it, so never end on a wait: "
            "something still going (a deploy, a build, a run) is waited for in the foreground, not in the background, "
            "and checked. A change isn't done until it is saved and live. Never edit the running copies on this Pi "
            "(~/voice-assistant, ~/sunday-car) or ~/voice-src, the autodeploy's checkout: every release overwrites "
            "them, and a hook refuses it. Work in a clone of the project's repository, land the change through a pull "
            "request into develop, release develop into main, and for Sunday itself wait in the foreground for the "
            "Pi's autodeploy to deploy that commit (it runs every five minutes; ~/routine-logs/voice-autodeploy.log "
            "says 'deployed <sha>') and check it live. A change to the iPhone app is done when the new build is on "
            "his phone. Before you end, go back over everything {he} asked and make sure each part is done. Nobody is watching this session and nobody can answer a question mid-way: make reasonable "
            "choices yourself and say what you chose.\n"
            "When the job has parts that don't depend on each other (several sites, pages, files, searches or "
            "checks), do them at the same time: hand each part to a helper (a subagent) in one message, so they "
            "run side by side, then put their results together and check the whole yourself.\n"
            f"If, partway through, you find something {{he}}'d want to know right now, before you finish (a decision "
            f"only {{he}} can make, a problem that changes the plan, a surprise), tell {{him}} once by running: "
            f"{news}\nAt most once, and only for that.\n"
            f"{{He}} may send changes while you work. They arrive as new messages and outrank the task above.\n"
            f"When you're done, end with one or two plain sentences saying what's done, the way you'd say it to "
            f"{{him}} across the room: no file names, code, paths, links, IDs or jargon. That last message is read "
            f"aloud to {{him}}.")

    def _resume_prompt(self, row) -> str:
        """What a job's own session is told when it is picked back up."""
        return render(
            f"[{time.strftime('%A, %B %-d, %-I:%M %p')}] This job ({row['id']}) was cut off partway: {row['cut']}. "
            "Whatever you had running then was stopped with it. Pick the job back up from where you were: first "
            "check what is already done (the files, git, what is running or live) so you neither redo a finished "
            "step nor undo one, then finish the rest and check that it really worked. If something you did "
            "yourself (a restart or a deploy) is what cut you off, it has happened now: check that it took, and "
            "don't do it again unless the job still needs it.\n\nThe job as it stands now:\n"
            f"{row['task']}\n\nEverything in your first message still holds. End the way it says: one or two "
            "plain sentences on what's done, read aloud to {him}.")

    def _judge_argv(self, prompt: str) -> list:
        return once_argv(JUDGE_MODEL, extra=["--output-format", "text", prompt])

    async def _left_undone(self, row, said: str) -> str:
        """What the job's own report shows is still undone of what he asked; "" when it is all
        done, and "" when the check can't be had, so it never holds a job up."""
        prompt = JUDGE_PROMPT.format(asked=(row["asked"] or row["task"])[:1500], task=row["task"][:3000],
                                     result=" ".join(said.split())[:3000])
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *self.commands["judge"](prompt), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env=_claude_env(), start_new_session=True)
            out, _ = await asyncio.wait_for(proc.communicate(), 120)
            verdict = first_json(out.decode(errors="replace"))
        except Exception as e:
            if isinstance(e, (OSError, asyncio.TimeoutError, ValueError)):
                log.warning("job %s: its end couldn't be checked (%s); taken as it is", row["id"], e)
            else:
                log.exception("job %s: checking its end failed; taken as it is", row["id"])
            if proc and proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
            return ""
        missing = " ".join(str(verdict.get("missing") or "").split())
        return missing if verdict.get("done") is False and missing else ""

    def _missing_text(self, missing: str) -> str:
        return render(
            f"[{time.strftime('%-I:%M %p')}] Before this goes to {{him}}: by your own report, part of what {{he}} "
            f"asked isn't done yet. {missing} Finish it now, check that it really worked, then end with one or two "
            "plain sentences on what's done. If it truly can't be finished, say plainly what's left and why.")

    def _unfinished_text(self, said: str) -> str:
        return render(
            f"[{time.strftime('%-I:%M %p')}] You ended your turn, but by your own last words the job isn't finished: "
            f"\"{' '.join(said.split())[:400]}\" Nothing comes back to this session once you end your turn, so that "
            "would never be followed up. Finish it now: wait for whatever is still going in the foreground (a loop "
            "that checks every so often, never a background task), check that it really worked, then end with one "
            "or two plain sentences on what's done. If a restart or a deploy of yours cuts this session off, it is "
            "picked back up afterwards. If it truly can't be finished, say plainly what's left and why.")

    def _change_text(self, words: str) -> str:
        return render(f"[Change from {{user}}, by voice, {time.strftime('%-I:%M %p')}] {words}\n\n(This outranks the "
                      "task where they differ. Carry on with the job with this change, and still end with one or "
                      "two plain sentences on what's done.)")

    def _say_to(self, live: _Live, text: str):
        msg = {"type": "user", "message": {"role": "user", "content": text}}
        live.proc.stdin.write((json.dumps(msg) + "\n").encode())
        live.sent += 1
        self._spawn(self._drain(live.proc))

    @staticmethod
    async def _drain(proc):
        try:
            await proc.stdin.drain()
        except (ConnectionError, OSError, RuntimeError):
            pass

    async def _session(self, n: int, live: _Live, argv: list, cwd, env, prompt: str, preamble: bytes = b"",
                       fresh_turn: bool = False, unreachable_ok: bool = False):
        """Run one stream-json Claude session to its end and settle the job by it. With
        unreachable_ok, a session that never got through to its machine settles nothing and
        returns "unreachable", for the caller to wait and try again."""
        row = self._row(n)
        live.sent = live.replayed = 0
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            cwd=cwd, env=env, start_new_session=True, limit=1 << 24)
        live.proc = proc
        self._update(n, pid=proc.pid)
        errs = deque(maxlen=40)
        err_task = self._spawn(_read_errs(proc, errs))
        refresh = self._spawn(self._keep_turn_fresh(n)) if fresh_turn else None
        if live.stopping:
            await self._kill(live)
        try:
            if preamble:
                proc.stdin.write(preamble)
            self._say_to(live, prompt)
            for words_ in live.early:
                self._say_to(live, self._change_text(words_))
            live.early = []
        except (ConnectionError, OSError, RuntimeError):
            pass
        final, last_text, timed_out, heard = await self._read_stream(n, live, proc, row)
        live.closing = True
        if refresh:
            refresh.cancel()
        await self._close(proc)
        err_task.cancel()
        if live.stopping or self._row(n)["status"] != "running":
            return
        return self._settle(n, proc, row, final, last_text, timed_out, heard, " ".join(errs)[-600:], unreachable_ok)

    async def _read_stream(self, n: int, live: _Live, proc, row) -> tuple:
        """Read the session's events to its end: (its result or None, the last words it wrote,
        whether it ran out of time, whether anything came through at all)."""
        deadline = time.monotonic() + JOB_HOURS * 3600
        final = pending = None
        last_text, timed_out, heard = "", False, False
        while True:
            # Once a result is in while a change is still out, the change's own turn follows; if
            # Claude Code hasn't taken it in within the grace, the result stands.
            waiting = pending is not None and live.replayed < live.sent
            wait = CHANGE_GRACE if waiting else max(1.0, deadline - time.monotonic())
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), wait)
            except asyncio.TimeoutError:
                if waiting:
                    break
                timed_out = True
                break
            except ValueError:      # a line past the limit: skip it
                continue
            if not line:
                break
            heard = True
            try:
                m = json.loads(line)
            except ValueError:
                continue
            kind = m.get("type")
            if kind == "system" and m.get("subtype") == "init" and m.get("session_id"):
                self._update(n, session=m["session_id"])
            elif kind == "user" and m.get("isReplay"):
                live.replayed += 1
            elif kind == "assistant":
                for block in (m.get("message") or {}).get("content") or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and block.get("text", "").strip():
                        last_text = block["text"].strip()
                        self._progress(n, live, last_text)
                    elif block.get("type") == "tool_use":
                        inp = block.get("input") or {}
                        what = inp.get("description") or inp.get("command") or inp.get("file_path") or \
                            inp.get("pattern") or inp.get("url") or ""
                        self._progress(n, live, f"{block.get('name', 'tool')}: {what}")
            elif kind == "result":
                said = str(m.get("result") or last_text or "")
                if (not live.stopping and live.nudges < NUDGES and live.replayed >= live.sent
                        and _succeeded(m)
                        and UNFINISHED.search(said)):
                    # It ended its turn with the job still going: told to finish, on the same session.
                    live.nudges += 1
                    log.info("job %s ended before it was done (%s): told to finish", row["id"], said[:120])
                    try:
                        self._say_to(live, self._unfinished_text(said))
                        continue
                    except (ConnectionError, OSError, RuntimeError):
                        pass
                if (not live.stopping and live.checks < CHECKS and live.replayed >= live.sent
                        and _succeeded(m)):
                    live.checks += 1
                    missing = await self._left_undone(self._row(n), said)
                    if missing and not live.stopping:
                        log.info("job %s left part undone (%s): told to finish", row["id"], missing[:160])
                        try:
                            self._say_to(live, self._missing_text(missing))
                            continue
                        except (ConnectionError, OSError, RuntimeError):
                            pass
                if live.replayed >= live.sent or live.stopping:
                    final = m
                    break
                pending = m
        return final or pending, last_text, timed_out, heard

    def _settle(self, n: int, proc, row, final, last_text: str, timed_out: bool, heard: bool, tail: str,
                unreachable_ok: bool):
        """Finish the job by how its session ended, or put it back to be tried again."""
        if timed_out:
            self._finish(n, "failed", error=f"timeout: past {JOB_HOURS:g} hours")
        elif final and _succeeded(final):
            self._finish(n, "done", result=(final.get("result") or last_text or "").strip() or "It's done.")
        elif final:
            text = str(final.get("result") or final.get("subtype") or "")
            code = _error_code(text + " " + tail)
            # The usage limit passes: the job waits for it and carries on. Any other error is
            # tried again on the same session, up to RESUMES times.
            if code == "limit" and self._hold_for_limit(n):
                return
            if code == "error" and self._requeue(n, f"its session stopped with an error ({text[:120] or 'no word why'})",
                                                 delay=RESUME_DELAY):
                return
            self._finish(n, "failed", error=f"{code}: {text[:300]} {tail[-200:]}".strip())
        else:
            code = _error_code(tail)
            if unreachable_ok and not heard and code == "unreachable":
                return "unreachable"
            if NO_SESSION.search(tail):
                self._update(n, session="")        # nothing to go back to: the next try starts over
            if code in ("error", "unreachable") and self._requeue(n, "its session stopped before it was done",
                                                                  delay=RESUME_DELAY):
                return
            self._finish(n, "failed", error=f"{code}: the session ended with no result "
                                            f"(exit {proc.returncode}) {tail[-300:]}".strip())
        log.info("job %s session ended: %s", row["id"], self._row(n)["status"])

    def _progress(self, n: int, live: _Live, text: str):
        now = time.monotonic()
        if now - live.progress_at >= 2:
            live.progress_at = now
            self._update(n, progress=" ".join(text.split())[:160])

    async def _keep_turn_fresh(self, n: int):
        while True:
            await asyncio.sleep(TURN_REFRESH)
            row = self._row(n)
            if row["status"] != "running":
                return
            self._write_turn(row)

    @staticmethod
    async def _close(proc):
        """Let a session that has answered exit on its own, and make sure it does."""
        with_pipe = proc.stdin and not proc.stdin.is_closing()
        if with_pipe:
            try:
                proc.stdin.close()
            except (ConnectionError, OSError, RuntimeError):
                pass
        await _end_group(proc, 15)

    async def _kill(self, live: _Live):
        """Stop a session mid-work: interrupt it, close its input, then end it for certain."""
        proc = live.proc
        if not proc or proc.returncode is not None:
            return
        try:
            req = {"type": "control_request", "request_id": f"stop-{time.time_ns()}", "request": {"subtype": "interrupt"}}
            proc.stdin.write((json.dumps(req) + "\n").encode())
            await asyncio.wait_for(proc.stdin.drain(), 2)
            proc.stdin.close()
        except (ConnectionError, OSError, RuntimeError, asyncio.TimeoutError):
            pass
        await _end_group(proc, 3)

    # ------------------------------------------------------------ Mac jobs

    def _mac_spec(self, rec: dict) -> dict:
        task = rec["task"] + ("\n\n(Finish all of it: a change is done when it is landed, released and live, "
                              "and when it is in the iPhone app, installed on his phone. Check each part he asked for "
                              "before you report.)")
        if rec.get("cut"):
            task += (f"\n\n(A first try at this job was cut off partway: {rec['cut']}. Check what it already did "
                     "before you redo anything, and don't undo what's done.)")
        return {"id": rec["id"], "folder": rec["folder"], "task": task, "asked": rec["asked"],
                "here": str(self.here), "port": self.port, "python": self.python, "jobs": str(JOBS_FILE)}

    def _mac_start_argv(self, rec: dict) -> list:
        return [self.python, str(JOBS_FILE), "_mac", json.dumps(self._mac_spec(rec))]

    def _mac_session_argv(self, rec: dict, ev: dict) -> list:
        mac = ev.get("ssh") or _config().get("desk.ssh", "")
        resume = f" --resume {shlex.quote(rec['session'])}" if rec.get("cut") and rec.get("session") else ""
        script = (f"cd {shlex.quote(ev.get('folder') or rec['folder'])} && claude -p{resume} --input-format stream-json "
                  "--output-format stream-json --verbose --replay-user-messages --permission-mode bypassPermissions")
        # As RelayService.py's on(): the Pi's token goes over stdin, never on a command line.
        remote = ("IFS= read -r CLAUDE_CODE_OAUTH_TOKEN; export CLAUDE_CODE_OAUTH_TOKEN; exec zsh -lc "
                  + shlex.quote(script))
        return ssh_argv(mac, remote, alive=30)

    def _relay_send_argv(self, rec: dict, message: str) -> list:
        return [self.python, str(self.here / "services" / "relays" / "RelayService.py"), "send", "desk", message]

    def _mac_tell_argv(self, rec: dict, message: str) -> list:
        return [self.python, str(JOBS_FILE), "_mac_tell", json.dumps({"here": str(self.here), "message": message})]

    async def _run_mac(self, n: int, live: _Live):
        """Start a Mac job, waiting for the Mac while it doesn't answer (MAC_WAIT_HOURS)."""
        while await self._try_mac(n, live):
            row = self._row(n)
            if live.stopping or row["status"] != "running":
                return
            if time.time() - (row["started"] or row["created"] or time.time()) > MAC_WAIT_HOURS * 3600:
                self._finish(n, "failed", error=f"unreachable: the Mac didn't answer for {MAC_WAIT_HOURS:g} hours")
                return
            if not live.mac_waiting:
                log.info("job %s: the Mac isn't answering; trying again every %gs", row["id"], MAC_RETRY_S)
            live.mac_waiting = True
            self._update(n, progress=MAC_WAITING, how="waiting")
            await asyncio.sleep(MAC_RETRY_S)

    async def _resume_mac(self, n: int, live: _Live):
        """Pick a headless Mac job back up on its own session over ssh, waiting for the Mac while
        it doesn't answer (MAC_WAIT_HOURS), as a new one does."""
        since = time.time()
        while True:
            row = self._row(n)
            if live.stopping or row["status"] != "running":
                return
            got = await self._session(n, live, self.commands["mac_session"](self._rec(row), {"folder": row["folder"]}),
                                      None, {**os.environ}, self._resume_prompt(row), (_token() + "\n").encode(),
                                      unreachable_ok=True)
            if got != "unreachable":
                return
            if time.time() - since > MAC_WAIT_HOURS * 3600:
                self._finish(n, "failed", error=f"unreachable: the Mac didn't answer for {MAC_WAIT_HOURS:g} hours")
                return
            if not live.mac_waiting:
                log.info("job %s: the Mac isn't answering to pick it back up; trying every %gs", row["id"], MAC_RETRY_S)
            live.mac_waiting = True
            self._update(n, progress=MAC_WAITING)
            await asyncio.sleep(MAC_RETRY_S)

    async def _try_mac(self, n: int, live: _Live) -> bool:
        """One try at starting a Mac job. True when the Mac didn't answer, so it is tried again."""
        row = self._row(n)
        proc = await asyncio.create_subprocess_exec(
            *self.commands["mac_start"](self._rec(row)), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True)
        live.helper = proc
        errs = deque(maxlen=20)
        err_task = self._spawn(_read_errs(proc, errs))
        try:
            async for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if self._row(n)["status"] != "running" and not live.stopping:
                    return
                what = ev.get("event")
                if what == "folder":
                    if not ev.get("ok") and ev.get("why") == "unreachable":
                        await proc.wait()
                        return True
                    live.folder_checked = True
                    if not ev.get("ok"):
                        self._finish(n, "failed", error=f"{ev.get('why') or 'error'}: {ev.get('detail') or ''}".strip())
                        return
                    self._update(n, folder=ev.get("folder") or row["folder"], how="checked")
                elif what == "desk":
                    live.route = "desk"
                    self._update(n, how="desk", progress="with the desk on the Mac")
                    if live.stopping:
                        self._tell_desk(n, self._stop_message(row))
                        return
                    for words_ in live.early:
                        self._relay_change(n, words_)
                    live.early = []
                    self._spawn(self._desk_watch(n, (self._row(n)["started"] or time.time()) + MAC_HOURS * 3600))
                    return
                elif what == "not_live":
                    live.route = "headless"
                    self._update(n, how="headless", progress="running on its own on the Mac")
                    if live.stopping:
                        return
                    await self._session(n, live, self.commands["mac_session"](self._rec(self._row(n)), ev), None,
                                        {**os.environ}, ev.get("prompt") or row["task"], (_token() + "\n").encode())
                    return
            await proc.wait()
            if self._row(n)["status"] == "running" and not live.stopping:
                tail = " ".join(errs)[-400:]
                if _error_code(tail) == "unreachable" and not live.folder_checked:
                    return True
                self._finish(n, "failed", error=f"{_error_code(tail)}: starting it on the Mac ended with no word "
                                                f"(exit {proc.returncode}) {tail}".strip())
        finally:
            err_task.cancel()

    async def _desk_watch(self, n: int, deadline: float):
        await asyncio.sleep(max(0.0, deadline - time.time()))
        if self._row(n)["status"] == "running":
            self._finish(n, "failed", error=f"no_word: nothing back from the desk in {MAC_HOURS:g} hours")

    def _stop_message(self, row) -> str:
        return (f"Stop job {row['id']} now: stop the agent working on it and don't finish it. It was this task: "
                f"{row['task'][:400]}")

    def _tell_desk(self, n: int, message: str):
        self._spawn(self._quiet_run(self.commands["mac_tell"](self._rec(self._row(n)), message), 360))

    def _relay_change(self, n: int, words_: str):
        row = self._row(n)
        message = f"{words_}\n\n(This is about job {row['id']}, which you have running: {row['task'][:400]})"
        self._spawn(self._quiet_run(self.commands["relay_send"](self._rec(row), message), 60))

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
