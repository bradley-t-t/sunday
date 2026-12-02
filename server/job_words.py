"""What the job list is built on: its settings, how jobs are said aloud, and the small pieces
the runner and its sessions share. jobs.py imports this; it imports nothing from jobs.py."""

import asyncio
import logging
import os
import re
import signal
import time

from spoken import ONES, TENS, cap
from util import HAIKU_DATED, SONNET, VOICE_PORT_DEFAULT, env_float, env_int, env_str, machine_env

log = logging.getLogger("jobs")
PORT = env_int("VOICE_PORT", VOICE_PORT_DEFAULT)

JOB_MODEL = env_str("VOICE_JOB_MODEL", SONNET)
JOB_HOURS = env_float("VOICE_JOB_HOURS", 4)          # a Pi or headless job is stopped after this
MAC_HOURS = env_float("VOICE_JOB_MAC_HOURS", 4)      # how long the desk's answer is waited on
# A Mac job whose Mac doesn't answer (asleep, off the network) waits for it and starts the
# moment it does, trying every MAC_RETRY_S for MAC_WAIT_HOURS.
MAC_WAIT_HOURS = env_float("VOICE_JOB_MAC_WAIT_HOURS", 12)
MAC_RETRY_S = env_float("VOICE_JOB_MAC_RETRY_S", 60)
MAC_WAITING = "waiting for your Mac to answer"
RECENT = 2 * 3600          # finished jobs status() and describe() still mention
REUSE_AFTER = 24 * 3600    # a job's id is free to be used again this long after it ended
TURN_REFRESH = 300         # how often a running job's turn file is made fresh again
CHANGE_GRACE = 30.0        # after a result, how long a change not yet taken in is waited for
# A job cut off partway (the server restarted under it, its session died, or it was lost) is
# picked back up where it stopped, on its own Claude session, as many times as this before it
# is said to have failed.
RESUMES = env_int("VOICE_JOB_RESUMES", 3)
RESUME_DELAY = env_float("VOICE_JOB_RESUME_DELAY", 20)   # before a session that died is tried again
LIMIT_RETRY_S = env_float("VOICE_JOB_LIMIT_RETRY_S", 1800)  # a job the usage limit stopped is tried again this often
LIMIT_HOURS = env_float("VOICE_JOB_LIMIT_HOURS", 12)      # ... for this long after it was asked
LIMIT_WAITING = "waiting for the usage limit to reset"
ACTIVE = ("queued", "running")
FINAL = ("done", "failed", "stopped")
# A job's last words that say it isn't finished: it ended its turn on a wait of its own ("I'm
# waiting for the autodeploy to put the change live", "I'll check it once the deploy is done"),
# not on something left for him to decide, like a release that waits on his word. Nothing comes
# back to a session once it ends, so that wait would never be followed up; the session is told
# to finish instead, up to NUDGES times.
UNFINISHED = re.compile(r"\bI(?:'m| am) (?:still )?waiting (?:for|on|until)\b"
                        r"|\bI'?ll (?:check|confirm|verify|report|let you know|tell you|follow up)\b[^.]{0,80}?"
                        r"\b(?:once|when|after|as soon as)\b", re.I)
NUDGES = 2
# Every job's end is checked against what he asked before it is said: a quick model reads his
# words and the job's own report, and when the report shows part of it undone (saved but not
# released, fixed in one place of several, not checked), the same session is told what is left,
# up to CHECKS times.
JUDGE_MODEL = env_str("VOICE_JOB_JUDGE_MODEL", HAIKU_DATED)
CHECKS = 2
JUDGE_PROMPT = """You check whether a background job finished everything he asked, going by the job's own final report.

What he asked: {asked}

The job as it was written: {task}

The job's final report: {result}

Say done=false only when the report itself shows part of what he asked is not done: a step it says it did not
do or could not do; a change it says is saved but not released or not live, when he wanted it fixed, live,
shipped or on his phone; a fix in one place when he asked for it everywhere; something still running or
waiting that it has not checked. Something only he can do (unlock his phone, try it in his truck, sign in,
pay, change a setting on his phone) does not count against it when the report says so plainly. A question
the report answers is done. Judge against what he asked, not every detail of the job as written, and only by
what the report says: a detail it doesn't mention is not a gap. Reply with only this JSON: {{"done": true or false, "missing": "<what is left, in
one plain sentence; empty when done>"}}"""
# Claude Code's answer to --resume of a session it has no record of.
NO_SESSION = re.compile(r"no conversation found|session[^.]{0,60}not found|could not (?:find|load) (?:the )?session",
                        re.I)
CLAUDE_LIMIT = re.compile(r"hit your (?:[\w-]+ ){0,2}limit|usage limit (?:reached|hit|exceeded)"
                          r"|reached your (?:[\w-]+ ){0,2}(?:usage )?limit|out of (?:extra )?usage", re.I)


def _config():
    """mtoa_config, the owner's names, from beside this file."""
    import mtoa_config
    return mtoa_config


_render_logged = False      # the names failing to fill in is logged once, not on every line


def render(text: str) -> str:
    global _render_logged
    try:
        return _config().render(text)
    except Exception as e:
        # No mtoa_config at all is expected; it has the built-in names instead.
        if not isinstance(e, ImportError) and not _render_logged:
            _render_logged = True
            log.exception("could not fill the names in; using the built-in ones")
        return text.replace("{assistant}", "Sunday").replace("{user}", "him").replace("{he}", "he") \
            .replace("{him}", "him").replace("{his}", "his").replace("{He}", "He").replace("{His}", "His")


# ---------------------------------------------------------------- speaking about jobs

def words(n: int) -> str:
    n = int(n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else "-" + ONES[n % 10])
    return str(n)


def since_phrase(secs: float) -> str:
    m = max(0.0, secs) / 60
    if m < 1:
        return "just started"
    if m < 1.5:
        return "about a minute in"
    if m < 59.5:
        return f"about {words(round(m))} minutes in"
    h = m / 60
    if h < 1.25:
        return "about an hour in"
    if h < 1.75:
        return "about an hour and a half in"
    return f"about {words(round(h))} hours in"


def ago_phrase(secs: float) -> str:
    m = max(0.0, secs) / 60
    if m < 1:
        return "just now"
    if m < 1.5:
        return "about a minute ago"
    if m < 59.5:
        return f"about {words(round(m))} minutes ago"
    return "about an hour ago" if m < 90 else f"about {words(round(m / 60))} hours ago"


_DOUBLE = set(("run set get put cut stop ship plan sit hit shut drop swap chat map scan tap trim wrap zip dig log "
               "plug tag pin spin grab skip strip step chop shop quit sum admit commit submit omit refer prefer begin "
               "forget upset regret control rerun reset debug prep rip jog rub scrub snap flip slip trip pat bet let "
               "vet sip tip hug mop hop nod pad plot spot fit chip clip crop prop drag flag blog jam ban bin bug").split())


def gerund(v: str) -> str:
    if v in ("be", "see", "flee", "agree", "free", "guarantee", "ski"):
        return v + "ing"
    if v.endswith("ie"):
        return v[:-2] + "ying"
    if v in _DOUBLE:
        return v + v[-1] + "ing"
    if v.endswith("e") and not v.endswith(("ee", "ye", "oe")) and len(v) > 2:
        return v[:-1] + "ing"
    return v + "ing"


_LEAD = re.compile(r"^(?:(?:please|ok(?:ay)?|so|hey|sunday|now)[,\s]+|(?:can|could|would|will) you\s+|"
                   r"i (?:want|need|'d like) you to\s+|go ahead and\s+|start a job (?:to|that)\s+)+", re.I)
_CUT_SOON = {"when", "if", "so", "because", "since", "while", "before", "after", "until", "unless", "then", "which",
             "using", "via", "whenever", "once", "but"}
_CUT_LATER = {"for", "in", "on", "at", "with", "from", "to", "by", "into", "about", "and", "or"}
_TRAIL = {"the", "a", "an", "of", "to", "for", "on", "in", "at", "with", "and", "or", "my", "his", "its", "their",
          "our", "your", "that", "this", "here", "there", "now", "please"}
_NOT_VERB = {"the", "a", "an", "my", "his", "her", "our", "their", "your", "this", "that", "these", "those", "it",
             "its", "there", "what", "how", "why", "where", "who", "which", "all", "some", "any", "no", "job", "task"}


def label_for(task: str) -> str:
    """A few words for a job that read well after "running:", from its task: "Hide the game
    overlay when he's in a game" is "hiding the game overlay"."""
    # A sentence ends at a stop followed by a space, so "done.txt" stays whole.
    first = re.split(r"[.!?](?:\s|$)|[;:\n(]|,\s|\s[-\u2013\u2014]\s", (task or "").strip(), maxsplit=1)[0]
    first = _LEAD.sub("", first.strip())
    out = []
    for i, w in enumerate(first.split()):
        lw = w.lower().strip(",\"'")
        if (i >= 2 and lw in _CUT_SOON) or (i >= 4 and (lw in _CUT_LATER or lw.endswith("ing"))):
            break
        out.append(w.strip(",\"'"))
        if len(out) >= 7:
            break
    while len(out) > 1 and out[-1].lower() in _TRAIL:
        out.pop()
    if not out:
        return "a job"
    v = out[0]
    if v.isalpha() and v.lower() not in _NOT_VERB and not v.lower().endswith("ing") and \
            (v.islower() or v[1:].islower()):
        out[0] = gerund(v.lower())
    return " ".join(out)


def _name(r: dict) -> str:
    return (r.get("label") or "a job") + (" on your Mac" if r.get("where") == "mac" else "")


def describe_jobs(records: list, now: float | None = None) -> str:
    """One short line he can hear: "Two jobs running: hiding the game overlay, about four
    minutes in; checking the Stripe totals, just started." """
    now = time.time() if now is None else now
    running = sorted((r for r in records if r["status"] == "running"), key=lambda r: r.get("started") or now)
    queued = sorted((r for r in records if r["status"] == "queued"), key=lambda r: r.get("created") or now)
    parts = []
    if running:
        n = len(running)
        parts.append(f"{cap(words(n))} job{'s' if n != 1 else ''} running: "
                     + "; ".join(f"{_name(r)}, " + (MAC_WAITING if r.get("progress") == MAC_WAITING
                                                     else since_phrase(now - (r.get('started') or now)))
                                 for r in running) + ".")
    if queued:
        n = len(queued)
        lead = f"{cap(words(n))} more waiting: " if running else f"{cap(words(n))} job{'s' if n != 1 else ''} waiting: "
        parts.append(lead + "; ".join(_name(r) + (f", {LIMIT_WAITING}" if r.get("progress") == LIMIT_WAITING else "")
                                      for r in queued) + ".")
    if not parts:
        ended = [r for r in records if r["status"] in FINAL and r.get("ended")]
        if ended:
            last = max(ended, key=lambda r: r["ended"])
            how = {"done": "finished", "failed": "stopped short", "stopped": "was stopped"}[last["status"]]
            parts.append(f"No jobs running. The last one, {_name(last)}, {how} {ago_phrase(now - last['ended'])}.")
        else:
            parts.append("No jobs running.")
    return " ".join(parts)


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


def failure_line(label: str, error: str) -> str:
    """What is said for a job that didn't finish. The error itself stays in the job list."""
    lab = cap(label or "that job")
    code = (error or "").split(":", 1)[0]
    return {
        "restart": f"{lab} didn't finish: I was restarted while it was running.",
        "timeout": f"{lab} ran past {words(round(JOB_HOURS))} hours, so I stopped it.",
        "auth": f"{lab} couldn't run, because I couldn't sign in.",
        "limit": f"{lab} stopped partway: I've hit the usage limit.",
        "no_folder": f"{lab} couldn't start, because its folder isn't on your Mac.",
        "unreachable": f"{lab} couldn't start: your Mac didn't answer for {words(round(MAC_WAIT_HOURS))} hours.",
        "no_word": f"{lab} on your Mac never reported back, so I've stopped waiting on it.",
    }.get(code, f"{lab} stopped before it finished.")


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


class NoJob(LookupError):
    def __str__(self):
        return self.args[0] if self.args else "no such job"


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
        self.checks = 0             # times its end was checked against what he asked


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
