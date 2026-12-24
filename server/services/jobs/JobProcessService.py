"""A job's running process: its login, its pipes, how it ends and what its error was."""

import asyncio
import os
import re
import signal

from constants.jobs.JobConfig import CLAUDE_LIMIT
from utils.environments.EnvironmentUtility import machine_env


def _error_code(text: str) -> str:
    t = text or ""
    if CLAUDE_LIMIT.search(t):
        return "limit"
    if re.search(r"not logged in|please log ?in|oauth|unauthori[sz]ed|\b401\b|invalid api key|authentication", t, re.I):
        return "auth"
    if re.search(r"could not resolve|connection (?:refused|timed out|closed)|connect to host|no route to host|"
                 r"host is down|operation timed out", t, re.I):
        return "unreachable"
    return "error"


def _token() -> str:
    """The Claude login: this process's, else the Pi's own, for a session started from
    somewhere it wasn't passed down to."""
    return os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or machine_env("CLAUDE_CODE_OAUTH_TOKEN")


def _claude_env(**extra) -> dict:
    """This process's environment and `extra`, with the Pi's own login when it has none."""
    env = {**os.environ, **extra}
    if not env.get("CLAUDE_CODE_OAUTH_TOKEN") and not env.get("ANTHROPIC_API_KEY"):
        token = machine_env("CLAUDE_CODE_OAUTH_TOKEN")
        if token:
            env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    return env


class _Live:
    """What only the running process knows about a job: its pipes and how far it has got."""

    def __init__(self):
        self.proc = None            # the Claude session (a Pi job, or a Mac job run headless)
        self.helper = None          # a Mac job's start-up helper
        self.sent = 0               # user messages written into the session
        self.replayed = 0           # ... and taken in by it
        self.stopping = False
        self.closing = False
        self.route = ""             # a Mac job: "desk" or "headless" once known
        self.early = []             # changes for a Mac job that came before its route was known
        self.folder_checked = False
        self.mac_waiting = False    # a Mac job whose Mac isn't answering yet (MAC_WAIT_HOURS)
        self.caller_waiting = False  # a start call is waiting on this job's first word
        self.progress_at = 0.0
        self.task = None            # the coroutine running it, so the pickup can tell a lost job
        self.nudges = 0             # times its session was told it ended before the job was done
        self.checks = 0             # times its end was checked against what the owner asked


def _signal_group(pid: int, sig):
    """Signal a process group, if it is still there to be signalled."""
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


async def _end_group(proc, first_wait: float):
    """Give proc first_wait seconds to exit, then end its process group, for certain by the last try."""
    for sig, wait in ((None, first_wait), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        if sig is not None:
            _signal_group(proc.pid, sig)
        try:
            await asyncio.wait_for(proc.wait(), wait)
            return
        except asyncio.TimeoutError:
            continue


def _succeeded(m: dict) -> bool:
    """Whether a session's result message says it ended well."""
    return not m.get("is_error") and m.get("subtype", "success") == "success"


async def _read_errs(proc, errs):
    """Put each line proc writes to stderr into errs."""
    async for line in proc.stderr:
        errs.append(line.decode(errors="replace").rstrip())
