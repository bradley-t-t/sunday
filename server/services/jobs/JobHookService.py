"""PreToolUse hook: refuses real work in a voice turn and running-copy edits in a job (see JobService.py).
Runs on every tool call, so keep its imports to the standard library and the four small utilities."""

import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

from constants.servers.ServerConstants import TURN_FRESH
from utils.files.FileUtility import read_json
from utils.environments.EnvironmentUtility import env_float
from utils.jobs.ShellWorkUtility import _SCRATCH, _plain, _segments, _unwrap, classify, only_jobs

HERE = Path(__file__).resolve().parents[2]  # the top of server/
JOBS_FILE = HERE / "services" / "jobs" / "JobService.py"
DATA = Path(os.environ.get("VOICE_DATA", HERE / "data"))
TURN_BUDGET = env_float("VOICE_TURN_BUDGET", 0)    # seconds a spoken turn may look things up; 0 is no limit


def _home_path(p: Path) -> str:
    try:
        return "~/" + str(p.relative_to(Path.home()))
    except ValueError:
        return str(p)


JOBS = _home_path(JOBS_FILE)     # how the deny reasons name JobService.py

_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def _roots(call: dict) -> list:
    roots = list(_SCRATCH)
    for extra in (call.get("scratchpad_dir"), os.environ.get("VOICE_SCRATCH"), str(DATA / "scratch")):
        if extra:
            roots.append(str(extra).rstrip("/"))
    return roots


def _deny_work(what: str) -> str:
    if what == "RelayService.py new":
        return (f"Stopped before it ran: new work on his Mac now goes through the job list. Run `{JOBS} start "
                f"--where mac --folder <the same folder> \"<the same task>\"` instead, then answer in one "
                f"sentence naming what started.")
    return (f"Stopped before it ran: {what} is real work, and this is a spoken turn that has to answer in "
            f"seconds. Don't do it here or another way. Start it as a job instead: `{JOBS} start --where pi "
            f"--folder <folder> \"<the task in his words, plus what you found>\"` (--where mac for work on his "
            f"Mac), then answer in one sentence naming what started.")


def _deny_budget(age: float, budget: float) -> str:
    return (f"Stopped before it ran: this turn has been going {age:.0f} seconds, past its {budget:.0f}-second "
            f"budget, so no more lookups now. Answer him from what you already have. If the rest needs more "
            f"work, start it as a job with `{JOBS} start --where pi|mac --folder <folder> \"<the task>\"` and say "
            f"in one sentence what started.")


# What a release overwrites (the running copies) and resets (the autodeploy's checkout). A job's
# change there is lost at the next deploy. Data, models, logs and virtualenvs inside are fine.
LIVE_DIRS = ("voice-assistant", "sunday-phone", "voice-src")
LIVE_FREE = ("data", "models", "venv", "state", "logs", "__pycache__", "speaker", "fixtures-tmp")
_GIT_CHANGES = {"checkout", "switch", "restore", "reset", "apply", "am", "commit", "stash", "merge", "pull",
                "rebase", "cherry-pick", "revert", "clean", "rm", "mv"}
_FILE_WRITERS = {"cp", "mv", "install", "rsync", "ln", "rm", "truncate", "tee", "touch", "unlink", "shred"}
_CODE_WRITE = re.compile(r"\bopen\([^)]*['\"][wa]b?\+?['\"]|\.write_text\(|\.write_bytes\(|\bwritelines\(|"
                         r"\bfs\.writeFile|\bshutil\.(?:copy|move)|\bos\.(?:replace|rename|remove)\(")


def _home(p: str, home: str) -> str:
    return home + p[1:] if p == "~" or p.startswith("~/") else p


def _live_path(path: str, cwd: str, home: str) -> str:
    """The path if a release overwrites it, else ""."""
    p = (path or "").strip().strip("'\"")
    if not p or p == "-" or "`" in p:
        return ""
    p = re.sub(r"^\$\{?HOME\}?", home, p)
    if "$" in p:
        return ""
    p = _home(p, home)
    if not os.path.isabs(p):
        p = os.path.join(cwd or home, p)
    p = os.path.normpath(p)
    for d in LIVE_DIRS:
        root = os.path.join(home, d)
        if p == root or p.startswith(root + "/"):
            rest = p[len(root) + 1:].split("/")
            if rest and rest[0] in LIVE_FREE or p.endswith(".log"):
                return ""
            return p
    return ""


def _deny_live(path: str) -> str:
    return (f"Stopped before it ran: {path} is the running copy on this Pi (or the autodeploy's checkout of main), "
            f"and the next release overwrites it, so a change made there is lost. Make the change in a clone of the "
            f"project's repository instead (for Sunday: `git clone https://github.com/bradley-t-t/sunday "
            f"~/work/<branch> && cd ~/work/<branch> && git checkout -b <branch> origin/main`), land it through one squash pull request into main as /home/sunday/ship/SHIP.md says, "
            f"then wait in the foreground for the Pi's autodeploy to put it live (~/routine-logs/voice-autodeploy.log "
            f"says 'deployed <sha>') and check it there.")


def live_write(call: dict, home: str | None = None) -> str:
    """The running-copy path a job's tool call would change, or "": by edits, redirects, copies, moves,
    deletes, tree-changing git commands, or scripts that write there or run from inside it."""
    home = home or str(Path.home())
    tool = call.get("tool_name") or ""
    tin = call.get("tool_input") or {}
    cwd = call.get("cwd") or home
    if tool in _EDIT_TOOLS:
        return _live_path(tin.get("file_path") or tin.get("notebook_path") or "", cwd, home)
    if tool != "Bash":
        return ""
    command = tin.get("command") or ""
    for argv, writes in _segments(command):
        for w in writes:
            if hit := _live_path(w, cwd, home):
                return hit
        argv = _unwrap(argv)
        if not argv:
            continue
        base = os.path.basename(argv[0])
        args = _plain(argv[1:])
        if base == "cd":
            cwd = os.path.normpath(os.path.join(cwd, _home(args[0], home))) if args else home
            continue
        if base in _FILE_WRITERS:
            targets = args if base in ("rm", "truncate", "tee", "touch", "unlink", "shred", "mv") else args[-1:]
            for a in targets:
                if hit := _live_path(a, cwd, home):
                    return hit
        if base in ("sed", "perl") and any(a == "-i" or a.startswith("-i") or a == "--in-place" for a in argv[1:]):
            for a in args[1:]:
                if hit := _live_path(a, cwd, home):
                    return hit
        if base == "patch" and _live_path(".", cwd, home):
            return _live_path(".", cwd, home)
        if base == "git":
            where, rest = cwd, argv[1:]
            while rest and rest[0].startswith("-"):
                if rest[0] == "-C" and len(rest) > 1:
                    where = os.path.normpath(os.path.join(where, _home(rest[1], home)))
                    rest = rest[2:]
                else:
                    rest = rest[1:]
            if rest and rest[0] in _GIT_CHANGES and _live_path(os.path.join(where, "x"), where, home):
                return where
    # A script that writes files: refused when it names a running-copy path or runs inside one.
    if _CODE_WRITE.search(command):
        for m in re.finditer(r"(?:~|\$HOME|" + re.escape(home) + r")/(?:" + "|".join(LIVE_DIRS) + r")[^\s'\"]*", command):
            if hit := _live_path(m.group(0), cwd, home):
                return hit
        if hit := _live_path(os.path.join(cwd, "x"), cwd, home):
            return os.path.dirname(hit)
    return ""


def hook_decision(call: dict, thread: str = "", data: Path | None = None, now: float | None = None,
                  budget: float | None = None) -> tuple:
    """(allowed, reason) for one tool call from a voice session, or from a job session, where
    the only thing refused is a change to the running copy."""
    if thread.startswith("job-"):
        hit = live_write(call)
        return (False, _deny_live(hit)) if hit else (True, "")
    tool = call.get("tool_name") or ""
    tin = call.get("tool_input") or {}
    command = (tin.get("command") or "") if tool == "Bash" else ""
    jobs_only = tool == "Bash" and only_jobs(command)
    if tool in _EDIT_TOOLS:
        return False, _deny_work("editing a file")
    if tool == "Bash" and not jobs_only:
        what = classify(command, call.get("cwd") or str(Path.home()), _roots(call))
        if what:
            return False, _deny_work(what)
    if jobs_only or not thread:
        return True, ""
    try:
        at = float(read_json((data or DATA) / "turns" / f"{thread}.json").get("at") or 0)
    except (ValueError, TypeError):
        return True, ""
    now = time.time() if now is None else now
    budget = TURN_BUDGET if budget is None else budget
    age = now - at
    if budget and 0 < at and budget < age <= TURN_FRESH:
        return False, _deny_budget(age, budget)
    return True, ""


def _hook_failed():
    """The hook's traceback, on stderr and in DATA/jobs-hook.log: Claude Code drops a passing
    hook's stderr. The file starts over past 1 MB. Never raises."""
    import traceback
    text = traceback.format_exc()
    try:
        path = DATA / "jobs-hook.log"
        big = path.exists() and path.stat().st_size > 1_000_000
        with path.open("w" if big else "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} the jobs hook failed and let the call through\n{text}\n")
    except Exception as e:
        text += f"and could not write jobs-hook.log: {e}\n"
    try:
        sys.stderr.write(text)
    except Exception:
        pass        # nowhere left to write it


def hook() -> int:
    """The PreToolUse hook: the tool call on stdin, a JSON deny on stdout when it is refused."""
    try:
        call = json.load(sys.stdin)
        allowed, reason = hook_decision(call, os.environ.get("SUNDAY_THREAD", ""))
        if not allowed:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": reason}}))
    except Exception:
        _hook_failed()        # fail open: a broken hook must never stand between the speaker and an answer
    return 0


def voice_hook(python: str = sys.executable) -> dict:
    """The PreToolUse entry for the voice sessions' settings. It runs the hook as an import so
    JobService.py stays compiled in __pycache__ (saves about 50 ms per tool call on the Pi)."""
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); from services.jobs import JobService as jobs"
    return {"matcher": "*", "hooks": [{"type": "command", "timeout": 10,
                                       "command": f"SUNDAY_JOBS_HOOK=1 {shlex.quote(python)} -c {shlex.quote(code)}"}]}
