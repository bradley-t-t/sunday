#!/usr/bin/env python3
"""Sunday's job list: long work that runs in the background while he keeps talking.

A spoken turn has to start answering within a couple of seconds, so real work - a change to
one of his sites, a fix, research, a pile of checks - is never done inside the turn. The turn
starts a job, says in one sentence what started, and is over. The job runs on its own, every
job at once from the moment it is asked for, and what it found is said as a late answer
when it lands. He can ask what is running, change a job's course, or stop it, by voice.

    jobs.py start [--where pi|mac] [--folder <path>] [--label "<a few words>"] "<task>"
    jobs.py list                              what is running, waiting and finished lately
    jobs.py resume [<id|latest>] ["<his words>"]  pick a job that failed or was stopped back up
    jobs.py pickup                            the work pickup: what ops/work-pickup.py runs every 5 minutes
    jobs.py stop <id|latest>
    jobs.py change <id|latest> "<his words>"  passed into the running work, which adapts
    jobs.py news <id> "<one sentence>"        a job's one word to him before it is done
    jobs.py done <id> ["<what it says>"]      a Mac job reporting its end (text on stdin if absent)
    jobs.py failed <id> ["<why>"]
    jobs.py hook                              the voice sessions' PreToolUse hook (below)
    jobs.py selftest                          all of it offline, with a fake Claude

The commands talk to the voice server at 127.0.0.1:$VOICE_PORT (8794), which holds the one
JobRunner, and pass SUNDAY_THREAD along so a job is tied to the question that started it.

Where the work runs
  pi   A headless Claude Code session on this Pi, in the job's folder, in stream-json mode so a
       change of course can be written into it while it works: Claude Code queues a message
       sent mid-turn and hands it to the model at the next tool boundary, inside the same turn
       (checked on 2.1.322; --replay-user-messages echoes each message as it is taken in, which
       is how the runner knows a change has been seen before it calls the job finished). It
       runs behind action_gate.py, which judges whatever it sends, pays or deletes by the
       question that started the job: that question's turn file is copied to the job's own
       (turns/job-<id>.json) when the job is asked for, and kept fresh while it runs, because a
       job an hour in is still answering that question.
  mac  relay.py's `new` path, driven piece by piece from a helper process (relay.py is never
       imported into the server: it takes over SIGTERM on import). The folder is mapped to the
       Mac's and checked, then the brief goes into the live desk chat, which runs it in a
       background agent; with the desk not open, a headless session runs it on the Mac,
       streamed back over ssh like a Pi job. Only the read-back differs from relay.py new: the
       desk posts its answer to this list (`jobs.py done <id>` over ssh, the same way it posts
       to /say today) instead of reading it aloud, and the headless run's answer comes back in
       its own stream. So a Mac job's result has one owner, this list's report, and is said once.

Everything is kept in data/jobs.sqlite3. Work cut off partway is picked back up, not dropped: a
job left running when the server stopped (a restart, a deploy, a job restarting the server to
load its own fix) carries on when it starts again, on its own Claude session (--resume), told
it was cut off and to check what is done before it goes on; so does one whose session died
with an error. Nothing is said about the pickup: he hears the job's end. A job is said to have
failed only once it has been cut off RESUMES times (3). One the usage limit stopped waits for
it to reset and carries on, tried every half hour for twelve hours from when it was asked. One
left waiting by an older server starts; one the desk on the Mac has is still the desk's, and
its answer is taken whenever it comes. Every five minutes the work pickup (ops/work-pickup.py
calling /jobs/sweep) picks up a job whose work went missing without a word, starts what is
due, and says again a job's end that never reached him. He can ask for one that failed or was
stopped to be picked back up (jobs.py resume).

What he hears goes through `report(items)`, the server's own coroutine, which says the items
as late answers. Items that come within 15 seconds of each other arrive in one call, so two
jobs finishing together are one thing to say. Each item is {"id", "asked", "task", "label",
"where", "kind": done|failed|news|stopped, "text"}; "text" is what to say (a job's own last
words, or a plain line for a failure). A job gets one piece of news at most, and none once it
has finished. A stop he asked for is answered by the turn that stopped it, so it is not
reported again unless the caller asks (tell=1).

The hook keeps spoken turns short. It runs before each tool call of the voice sessions (never
the job sessions) and refuses, with a reason the model reads, anything that is real work:
editing files, git commits, pushes, merges, rebases and new branches, opening or merging pull
requests, installing packages, deploys and releases, restarting services, `relay.py new` (now
`jobs.py start --where mac`), in-place edits, writes, moves and deletions outside /tmp and the
scratch folder, and any of those run on another machine over ssh. Once the turn is
VOICE_TURN_BUDGET seconds old (12) it refuses every tool but jobs.py. The refusal is Claude
Code's PreToolUse JSON deny (hookSpecificOutput.permissionDecision "deny" with a
permissionDecisionReason, exit 0), which holds under bypassPermissions and reaches the model
as the tool's result. The hook uses nothing but the standard library, touches no network, and
lets the call through on any error of its own. A spoken turn has no time limit unless
VOICE_TURN_BUDGET sets one (then, past it, every tool but jobs.py is refused).

The same hook stands in front of the job sessions' edits and commands for one thing only: a job
never changes the running copy on this Pi (~/voice-assistant, ~/sunday-car) or the autodeploy's
checkout (~/voice-src), because the next release overwrites both and the change is lost. Until
2026-12-01 jobs did exactly that, said the work was done, and the next deploy wiped it (the 6:25
truck start, the end of the turn time limit, the varied waiting lines). A job works in a clone
of the project, lands it, releases it and checks it live.
"""

import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOBS_FILE = Path(__file__).resolve()
DATA = Path(os.environ.get("VOICE_DATA", HERE / "data"))
PORT = int(os.environ.get("VOICE_PORT", "8794"))
# A spoken turn has no time limit (he asked for none on 2026-11-30): a limit made turns stop
# short and say "I ran out of time, ask me again" with nothing started. VOICE_TURN_BUDGET sets one.
TURN_BUDGET = float(os.environ.get("VOICE_TURN_BUDGET", "0"))
TURN_FRESH = 1800      # as action_gate: a turn file older than this answers no question still open


def _home_path(p: Path) -> str:
    try:
        return "~/" + str(p.relative_to(Path.home()))
    except ValueError:
        return str(p)


JOBS = _home_path(JOBS_FILE)     # how the deny reasons name this script


# ---------------------------------------------------------------- the voice sessions' hook

# Paths a spoken turn may write, move or delete under: scratch space only.
_SCRATCH = ("/tmp", "/private/tmp", "/var/tmp", "/dev/null", "/dev/stdout", "/dev/stderr", "/dev/fd",
            "/dev/tty", "/proc/self/fd")
_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
_WRAPPERS = {"sudo", "doas", "nohup", "exec", "time", "command", "builtin", "nice", "ionice", "env", "timeout",
             "stdbuf", "xargs", "caffeinate", "then", "do", "else", "elif", "if", "while", "until", "!", "{", "}"}
_WRAPPER_ARGS = {"sudo": {"-u", "-g", "-C", "-h", "-p", "-U"}, "nice": {"-n"}, "ionice": {"-c", "-n"},
                 "timeout": {"-s", "-k", "--signal", "--kill-after"}, "env": {"-u", "-C", "-S"},
                 "xargs": {"-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a"}, "stdbuf": {"-i", "-o", "-e"}}
_GIT_WORK = {"commit", "push", "merge", "rebase", "cherry-pick", "revert", "am", "pull"}
_GIT_GLOBAL_ARGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
_GH_WORK = {("pr", "create"), ("pr", "merge"), ("release", "create"), ("repo", "create"), ("repo", "delete"),
            ("workflow", "run")}
_PKG = {"npm", "pnpm", "yarn", "bun", "pip", "pip3", "pipx", "uv", "poetry", "apt", "apt-get", "brew", "dnf",
        "yum", "snap", "gem", "cargo"}
_PKG_WORK = {"install", "i", "ci", "add", "remove", "rm", "uninstall", "update", "upgrade", "publish", "link",
             "sync"}
_DEPLOY_NAME = re.compile(r"deploy|release|publish|bump-version", re.I)
_DEPLOY_TOOLS = {("fly", "deploy"), ("flyctl", "deploy"), ("firebase", "deploy"), ("netlify", "deploy"),
                 ("wrangler", "deploy"), ("wrangler", "publish"), ("docker", "push"), ("twine", "upload"),
                 ("make", "deploy"), ("make", "release"), ("make", "install")}
_SERVICE_WORK = {"start", "stop", "restart", "reload", "enable", "disable", "kill", "mask"}
_SSH_ARGS = set("BbcDEeFIiJLlmOoPpQRSWw")
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}


def _roots(call: dict) -> list:
    roots = list(_SCRATCH)
    for extra in (call.get("scratchpad_dir"), os.environ.get("VOICE_SCRATCH"), str(DATA / "scratch")):
        if extra:
            roots.append(str(extra).rstrip("/"))
    return roots


def _outside(path: str, cwd: str, roots: list) -> bool:
    """Whether a path a command writes lands outside scratch space. A path that can't be known
    here (a shell variable other than HOME or TMPDIR) counts as inside: the hook only refuses
    what it is sure of."""
    p = path.strip()
    if not p or p == "-":
        return False
    p = re.sub(r"^\$\{?HOME\}?", str(Path.home()), p)
    p = re.sub(r"^\$\{?TMPDIR\}?", os.environ.get("TMPDIR", "/tmp"), p)
    if "$" in p or "`" in p:
        return False
    p = os.path.expanduser(p)
    if not os.path.isabs(p):
        p = os.path.join(cwd or str(Path.home()), p)
    p = os.path.normpath(p)
    return not any(p == r or p.startswith(r.rstrip("/") + "/") for r in roots)


def _tokens(command: str) -> list:
    """The command as shell words and operators. Heredoc bodies are text, not commands, so
    they go first; newlines separate commands like semicolons."""
    text = _HEREDOC.sub(" <<heredoc ", command or "").replace("\n", " ; ")
    lex = shlex.shlex(text, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        return list(lex)
    except ValueError:      # an unbalanced quote: read it as plain words
        return text.split()


def _segments(command: str):
    """Each simple command: (argv, redirect targets written to)."""
    argv, writes, it = [], [], iter(_tokens(command))
    for tok in it:
        if tok and set(tok) <= set(";&|()"):
            if argv or writes:
                yield argv, writes
            argv, writes = [], []
        elif tok and set(tok) <= set("<>&|") and (">" in tok or "<" in tok):
            target = next(it, "")
            if ">" in tok and not (tok in (">&", "<&") and (target.isdigit() or target == "-")):
                writes.append(target)
        else:
            argv.append(tok)
    if argv or writes:
        yield argv, writes


def _unwrap(argv: list) -> list:
    """The command itself, past env assignments and wrappers like sudo, nohup and timeout."""
    while argv:
        a = argv[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", a):
            argv = argv[1:]
            continue
        base = os.path.basename(a)
        if base not in _WRAPPERS:
            break
        argv = argv[1:]
        while argv and argv[0].startswith("-") and argv[0] != "-":
            opt = argv.pop(0)
            if opt in _WRAPPER_ARGS.get(base, ()):
                argv = argv[1:]
        if base == "timeout" and argv and re.match(r"^\d", argv[0]):
            argv = argv[1:]
        if base == "nice" and argv and re.match(r"^-?\d+$", argv[0]):
            argv = argv[1:]
    return argv


def _plain(args: list) -> list:
    return [a for a in args if not a.startswith("-")]


def _remote_path(arg: str) -> str:
    """The path part of host:path (scp, rsync); a relative remote path is under that home."""
    m = re.match(r"^(?:[\w.@-]+):(.*)$", arg)
    if not m:
        return arg
    return m.group(1) if m.group(1).startswith("/") else "~/" + m.group(1)


def _work(argv: list, cwd: str, roots: list, depth: int = 0):
    """What real work one simple command does, in a few words, or None."""
    argv = _unwrap(list(argv))
    if not argv or depth > 3:
        return None
    cmd = os.path.basename(argv[0])
    args = argv[1:]
    if re.match(r"^python[\d.]*$", cmd) and args[:2] == ["-m", "pip"]:
        cmd, args = "pip", args[2:]
    elif re.match(r"^(python[\d.]*|node|bun|deno|ruby|perl|bash|sh|zsh)$", cmd) and args \
            and not args[0].startswith("-") and re.search(r"\.(py|js|mjs|ts|rb|pl|sh)$", args[0]):
        cmd, args = os.path.basename(args[0]), args[1:]      # a script run by its interpreter
    if cmd == "relay.py" and args[:1] == ["new"]:
        return "relay.py new"
    if cmd == "jobs.py":
        return None
    if _DEPLOY_NAME.search(cmd) and cmd not in ("npm", "gh") and not cmd.endswith(".md"):
        return "a deploy or release"
    if cmd == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in _GIT_GLOBAL_ARGS else 1
        sub, rest = (args[i], args[i + 1:]) if i < len(args) else ("", [])
        if sub in _GIT_WORK:
            return f"git {sub}"
        if sub == "checkout" and any(a in ("-b", "-B") for a in rest):
            return "a new git branch"
        if sub == "switch" and any(a in ("-c", "-C", "--create") for a in rest):
            return "a new git branch"
        if sub == "worktree" and rest[:1] == ["add"]:
            return "a new git worktree"
        if sub == "reset" and "--hard" in rest:
            return "git reset --hard"
        return None
    if cmd == "gh":
        p = _plain(args)
        if tuple(p[:2]) in _GH_WORK:
            return "gh " + " ".join(p[:2])
        return None
    if cmd in _PKG:
        p = _plain(args)
        if cmd == "uv" and p[:1] == ["pip"]:
            p = p[1:]
        if p and p[0] in _PKG_WORK:
            return f"{cmd} {p[0]}"
        if cmd in ("npm", "pnpm", "yarn", "bun") and len(p) > 1 and p[0] == "run" and _DEPLOY_NAME.search(p[1]):
            return "a deploy or release"
        return None
    if cmd == "vercel" and (not _plain(args) or "--prod" in args or _plain(args)[:1] in (["deploy"], ["promote"])):
        return "a deploy"
    if (cmd, (_plain(args) or [""])[0]) in _DEPLOY_TOOLS:
        return "a deploy or release"
    if cmd in ("systemctl", "service", "launchctl") and set(_plain(args)) & (_SERVICE_WORK | {"kickstart", "load",
                                                                                          "unload", "bootout"}):
        return "restarting a service"
    if cmd in ("sed", "gsed") and any(a == "-i" or a.startswith("-i") or a.startswith("--in-place") for a in args):
        files, script_seen, skip = [], any(a in ("-e", "-f") or a.startswith("--expression") for a in args), False
        for a in args:
            if skip:
                skip = False
                continue
            if a in ("-e", "-f"):
                skip = True
            elif a.startswith("-"):
                continue
            elif not script_seen:
                script_seen = True
            else:
                files.append(a)
        if any(_outside(f, cwd, roots) for f in files):
            return "an in-place edit"
        return None
    if cmd == "perl" and any(re.match(r"^-[a-zA-Z]*i", a) for a in args):
        files, skip = [], False
        for a in args:
            if skip:
                skip = False
            elif re.match(r"^-[a-zA-Z]*e$", a):
                skip = True
            elif not a.startswith("-"):
                files.append(a)
        if any(_outside(f, cwd, roots) for f in files):
            return "an in-place edit"
        return None
    if cmd in ("rm", "rmdir", "unlink", "trash", "shred", "srm"):
        if any(_outside(p, cwd, roots) for p in _plain(args)):
            return "deleting files"
        return None
    if cmd == "mv":
        if any(_outside(p, cwd, roots) for p in _plain(args)):
            return "moving files"
        return None
    if cmd in ("cp", "ln", "install", "rsync", "scp", "ditto"):
        p = _plain(args)
        t = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-t", "--target-directory")), None)
        dest = t or (p[-1] if len(p) > 1 else "")
        if dest and _outside(_remote_path(dest), cwd if ":" not in dest else "~", roots):
            return "copying files into place"
        return None
    if cmd in ("tee", "truncate"):
        if any(_outside(p, cwd, roots) for p in _plain(args)):
            return "writing a file"
        return None
    if cmd == "dd":
        out = next((a[3:] for a in args if a.startswith("of=")), "")
        return "writing a file" if out and _outside(out, cwd, roots) else None
    if cmd == "find" and any(a in ("-delete", "-exec", "-execdir", "-ok") for a in args):
        hits = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-exec", "-execdir", "-ok")]
        if "-delete" in args or any(os.path.basename(h) in ("rm", "mv", "sed", "perl", "trash") for h in hits):
            starts = []
            for a in args:
                if a.startswith("-") or a in ("(", "!", ")"):
                    break
                starts.append(a)
            if any(_outside(s, cwd, roots) for s in starts or ["."]):
                return "deleting files"
        return None
    if cmd in ("ssh", "mosh"):
        i, host = 0, None
        while i < len(args):
            a = args[i]
            if a.startswith("-") and len(a) > 1:
                for j, ch in enumerate(a[1:]):
                    if ch in _SSH_ARGS:
                        if j == len(a) - 2:
                            i += 1      # its value is the next word
                        break
                i += 1
                continue
            host = a
            break
        remote = " ".join(args[i + 1:]) if host else ""
        if remote:
            what = classify(remote, "~", [r for r in _SCRATCH], depth + 1)
            return f"{what} over ssh" if what else None
        return None
    if cmd in _SHELLS or cmd == "eval":
        if cmd == "eval":
            return classify(" ".join(args), cwd, roots, depth + 1)
        for k, a in enumerate(args):
            if a.startswith("-") and not a.startswith("--") and "c" in a[1:] and k + 1 < len(args):
                return classify(args[k + 1], cwd, roots, depth + 1)
        return None
    return None


def classify(command: str, cwd: str = "", roots=None, depth: int = 0):
    """The real work a shell command does, in a few words, or None for a lookup."""
    roots = roots if roots is not None else list(_SCRATCH)
    for argv, writes in _segments(command):
        if any(_outside(w, cwd, roots) for w in writes):
            return "writing a file"
        what = _work(argv, cwd, roots, depth)
        if what:
            return what
    return None


def only_jobs(command: str) -> bool:
    """Whether a shell command does nothing but run jobs.py (with a cd or an echo around it)."""
    saw = False
    for argv, writes in _segments(command):
        if any(_outside(w, "", list(_SCRATCH)) for w in writes):
            return False
        argv = _unwrap(argv)
        if not argv:
            continue
        cmd = os.path.basename(argv[0])
        if re.match(r"^python[\d.]*$", cmd) and len(argv) > 1:
            cmd = os.path.basename(argv[1])
        if cmd == "jobs.py":
            saw = True
        elif cmd not in ("cd", "echo", "true", ":", "wait", "printf"):
            return False
    return saw


def _deny_work(what: str) -> str:
    if what == "relay.py new":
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
LIVE_DIRS = ("voice-assistant", "sunday-car", "voice-src")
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
            f"and the next release overwrites it, so a change made there is lost; that is how the 6:25 truck start "
            f"and other fixes vanished. Make the change in a clone of the project's repository instead (for Sunday: "
            f"`git clone https://github.com/bradley-t-t/Sunday ~/work/<branch> && cd ~/work/<branch> && git checkout "
            f"-b <branch> origin/develop`), land it through a pull request into develop, release develop into main, "
            f"then wait in the foreground for the Pi's autodeploy to put it live (~/routine-logs/voice-autodeploy.log "
            f"says 'deployed <sha>') and check it there.")


def live_write(call: dict, home: str | None = None) -> str:
    """The running-copy path a job's tool call would change, or "". Edits and writes by path, the
    shell's redirects, copies, moves and deletions, in-place edits, git commands that change a
    working tree, and scripts that write a file named in them or run from inside one."""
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
        args = [a for a in argv[1:] if not a.startswith("-")]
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
        turn = json.loads(((data or DATA) / "turns" / f"{thread}.json").read_text())
        at = float(turn.get("at") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return True, ""
    now = time.time() if now is None else now
    budget = TURN_BUDGET if budget is None else budget
    age = now - at
    if budget and 0 < at and budget < age <= TURN_FRESH:
        return False, _deny_budget(age, budget)
    return True, ""


def hook() -> int:
    """The PreToolUse hook: the tool call on stdin, a JSON deny on stdout when it is refused."""
    try:
        call = json.load(sys.stdin)
        allowed, reason = hook_decision(call, os.environ.get("SUNDAY_THREAD", ""))
        if not allowed:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": reason}}))
    except Exception:
        pass        # fail open: a broken hook must never stand between him and an answer
    return 0


def voice_hook(python: str = sys.executable) -> dict:
    """The PreToolUse entry the voice sessions' settings add beside action_gate's. It runs the
    hook as an import, so Python keeps this file compiled in __pycache__ rather than compiling
    all of it on every tool call (about 50 ms on the Pi)."""
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import jobs"
    return {"matcher": "*", "hooks": [{"type": "command", "timeout": 10,
                                       "command": f"SUNDAY_JOBS_HOOK=1 {shlex.quote(python)} -c {shlex.quote(code)}"}]}


# The hook runs before every tool call of every voice turn, so it returns here, before the rest
# of this file (asyncio, sqlite3 and the job runner) is even imported: about 80 ms on the Pi.
if (__name__ == "__main__" and sys.argv[1:2] == ["hook"]) or \
        (os.environ.get("SUNDAY_JOBS_HOOK") == "1" and sys.argv[:1] == ["-c"]):
    sys.exit(hook())


import asyncio  # noqa: E402
import contextlib  # noqa: E402
import logging  # noqa: E402
import signal  # noqa: E402
import sqlite3  # noqa: E402
import subprocess  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402
from collections import deque  # noqa: E402

log = logging.getLogger("jobs")

JOB_MODEL = os.environ.get("VOICE_JOB_MODEL", "claude-sonnet-5-5")
JOB_HOURS = float(os.environ.get("VOICE_JOB_HOURS", "4"))          # a Pi or headless job is stopped after this
MAC_HOURS = float(os.environ.get("VOICE_JOB_MAC_HOURS", "4"))      # how long the desk's answer is waited on
# A Mac job whose Mac doesn't answer (asleep, off the network) waits for it and starts the
# moment it does, trying every MAC_RETRY_S for MAC_WAIT_HOURS. On 2026-11-17 a Mac job failed
# in the second it was asked for, while the turn promised to do it "once the Mac is back".
MAC_WAIT_HOURS = float(os.environ.get("VOICE_JOB_MAC_WAIT_HOURS", "12"))
MAC_RETRY_S = float(os.environ.get("VOICE_JOB_MAC_RETRY_S", "60"))
MAC_WAITING = "waiting for your Mac to answer"
RECENT = 2 * 3600          # finished jobs status() and describe() still mention
REUSE_AFTER = 24 * 3600    # a job's id is free to be used again this long after it ended
TURN_REFRESH = 300         # how often a running job's turn file is made fresh again
CHANGE_GRACE = 30.0        # after a result, how long a change not yet taken in is waited for
# A job cut off partway (the server restarted under it, its session died, or it was lost) is
# picked back up where it stopped, on its own Claude session, as many times as this before it
# is said to have failed. On 2026-12-01 two jobs that restarted the server to load their own
# fix were cut off by that restart and only said "I was restarted while it was running".
RESUMES = int(os.environ.get("VOICE_JOB_RESUMES", "3"))
RESUME_DELAY = float(os.environ.get("VOICE_JOB_RESUME_DELAY", "20"))   # before a session that died is tried again
LIMIT_RETRY_S = float(os.environ.get("VOICE_JOB_LIMIT_RETRY_S", "1800"))  # a job the usage limit stopped is tried again this often
LIMIT_HOURS = float(os.environ.get("VOICE_JOB_LIMIT_HOURS", "12"))      # ... for this long after it was asked
LIMIT_WAITING = "waiting for the usage limit to reset"
ACTIVE = ("queued", "running")
FINAL = ("done", "failed", "stopped")
# A job's last words that say it isn't finished: it ended its turn on a wait of its own ("I'm
# waiting for the autodeploy to put the change live", "I'll check it once the deploy is done"),
# not on something left for him to decide, like a release that waits on his word. Nothing comes
# back to a session once it ends, so that wait would never be followed up; the session is told
# to finish instead, up to NUDGES times. On 2026-12-01 a job merged its fix, started a wait for
# the deploy in the background and ended on "I'm waiting for the autodeploy"; nothing followed.
UNFINISHED = re.compile(r"\bI(?:'m| am) (?:still )?waiting (?:for|on|until)\b"
                        r"|\bI'?ll (?:check|confirm|verify|report|let you know|tell you|follow up)\b[^.]{0,80}?"
                        r"\b(?:once|when|after|as soon as)\b", re.I)
NUDGES = 2
# Every job's end is checked against what he asked before it is said: a quick model reads his
# words and the job's own report, and when the report shows part of it undone (saved but not
# released, fixed in one place of several, not checked), the same session is told what is left,
# up to CHECKS times. Until 2026-12-01 jobs said they were done after doing part of the work.
JUDGE_MODEL = os.environ.get("VOICE_JOB_JUDGE_MODEL", "claude-haiku-4-5-20251001")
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
    try:
        import mtoa_config
    except ImportError:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("mtoa_config", str(HERE / "mtoa_config.py"))
        mtoa_config = ilu.module_from_spec(spec)
        spec.loader.exec_module(mtoa_config)
    return mtoa_config


def render(text: str) -> str:
    try:
        return _config().render(text)
    except Exception:
        return text.replace("{assistant}", "Sunday").replace("{user}", "him").replace("{he}", "he") \
            .replace("{him}", "him").replace("{his}", "his").replace("{He}", "He").replace("{His}", "His")


# ---------------------------------------------------------------- speaking about jobs

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: int) -> str:
    n = int(n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    return str(n)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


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
        parts.append(f"{_cap(words(n))} job{'s' if n != 1 else ''} running: "
                     + "; ".join(f"{_name(r)}, " + (MAC_WAITING if r.get("progress") == MAC_WAITING
                                                     else since_phrase(now - (r.get('started') or now)))
                                 for r in running) + ".")
    if queued:
        n = len(queued)
        lead = f"{_cap(words(n))} more waiting: " if running else f"{_cap(words(n))} job{'s' if n != 1 else ''} waiting: "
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
    lab = _cap(label or "that job")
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


def _machine_token() -> str:
    """The Pi's own login, for a session started from somewhere it wasn't passed down to."""
    try:
        for line in (Path.home() / ".claude" / "machine.env").read_text().splitlines():
            if line.startswith("CLAUDE_CODE_OAUTH_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return ""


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


SCHEMA = """
create table if not exists jobs (
    n integer primary key autoincrement,
    id text not null,
    qid text not null default '',
    asked text not null default '',
    task text not null,
    label text not null default '',
    "where" text not null,
    folder text not null default '',
    thread text not null default '',
    status text not null,
    how text not null default '',
    created real, started real, updated real, ended real,
    progress text not null default '',
    result text not null default '',
    error text not null default '',
    news integer not null default 0,
    reported integer not null default 0,
    pid integer not null default 0,
    session text not null default '',
    turn text not null default '{}'
);
create index if not exists jobs_id on jobs (id);
create index if not exists jobs_status on jobs (status);
"""
# Added since the table was first made, so an older jobs.sqlite3 gets them on open:
# resumes   how many times it has been picked back up
# cut       why it was cut off, while it waits to be picked back up ("" otherwise)
# retry_at  a waiting job isn't started before this (the usage limit, a session that just died)
COLUMNS = {"resumes": "integer not null default 0", "cut": "text not null default ''",
           "retry_at": "real not null default 0"}


class JobRunner:
    """The job list, inside the voice server's event loop. `report` is the server's
    `async def report(items: list[dict])`, which says them as late answers."""

    def __init__(self, data_dir, report, max_jobs: int | None = None, here=HERE, *, port: int | None = None,
                 python: str = sys.executable, model: str | None = None, batch: float = 15.0,
                 commands: dict | None = None):
        self.data = Path(data_dir)
        self.data.mkdir(parents=True, exist_ok=True)
        self.turns = self.data / "turns"
        self.turns.mkdir(parents=True, exist_ok=True)
        self.report = report
        # No cap by default: every job starts the moment it is asked for. A cap (a test's) makes
        # the rest wait their turn, first in, first out.
        self.max_jobs = None if max_jobs is None else max(1, int(max_jobs))
        self.here = Path(here)
        self.port = int(port if port is not None else PORT)
        self.python = python
        self.model = model or JOB_MODEL
        self.batch = float(batch)
        self.commands = {"pi": self._pi_argv, "mac_start": self._mac_start_argv, "mac_session": self._mac_session_argv,
                         "relay_send": self._relay_send_argv, "mac_tell": self._mac_tell_argv,
                         "judge": self._judge_argv, **(commands or {})}
        self.live: dict = {}
        self.pending: list = []
        self._first = self._last = 0.0
        self._flusher = None
        self._tasks: set = set()
        self._booted = False
        self._closed = False
        self._sending: set = set()     # finished jobs whose report is being said right now
        self._waker = None             # the wake-up for the soonest held job
        self._wake_at = 0.0
        self.db = sqlite3.connect(str(self.data / "jobs.sqlite3"), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=normal")
        self.db.executescript(SCHEMA)
        have = {r[1] for r in self.db.execute("pragma table_info(jobs)")}
        for col, ddl in COLUMNS.items():
            if col not in have:
                self.db.execute(f"alter table jobs add column {col} {ddl}")
        self._recover()
        try:
            asyncio.get_running_loop()
            self._boot()
        except RuntimeError:
            pass        # booted by the first call made from inside the loop

    # ------------------------------------------------------------ the record

    def _row(self, n: int):
        return self.db.execute("select * from jobs where n = ?", (n,)).fetchone()

    def _update(self, n: int, **fields):
        fields.setdefault("updated", time.time())
        cols = ", ".join(f'"{k}" = ?' for k in fields)
        self.db.execute(f"update jobs set {cols} where n = ?", (*fields.values(), n))

    @staticmethod
    def _rec(row) -> dict:
        d = dict(row)
        d.pop("turn", None)
        d.pop("pid", None)
        d["news"] = bool(d["news"])
        d["reported"] = bool(d["reported"])
        return d

    def get(self, which: str) -> dict | None:
        try:
            return self._rec(self._find(which))
        except NoJob:
            return None

    def _find(self, which: str, running_only: bool = False):
        w = (which or "latest").strip().lower()
        if w in ("latest", "last", "newest", "current", "it", ""):
            row = self.db.execute("select * from jobs where status = 'running' order by started desc, n desc "
                                  "limit 1").fetchone()
            if not row and not running_only:
                row = self.db.execute("select * from jobs where status = 'queued' order by n desc limit 1").fetchone()
            if not row:
                raise NoJob("no job is running")
            return row
        m = re.search(r"(\d+)", w)
        if not m:
            raise NoJob(f"no job called {which}: jobs are named like j7")
        row = self.db.execute("select * from jobs where id = ? order by n desc limit 1", (f"j{int(m.group(1))}",)).fetchone()
        if not row:
            raise NoJob(f"there is no job j{int(m.group(1))}")
        return row

    def _new_id(self) -> str:
        """The smallest number no recent job has, so ids stay short enough to say: j1, j2, ..."""
        now = time.time()
        used = {r[0] for r in self.db.execute(
            "select id from jobs where status in ('queued', 'running') or coalesce(ended, created) > ?",
            (now - REUSE_AFTER,))}
        k = 1
        while f"j{k}" in used:
            k += 1
        return f"j{k}"

    def for_question(self, qid: str) -> bool:
        """Whether a job was started for question `qid`."""
        return bool(qid) and self.db.execute("select 1 from jobs where qid = ? limit 1", (qid,)).fetchone() is not None

    def status(self) -> list:
        """Running, then waiting, then whatever finished in the last two hours."""
        since = time.time() - RECENT
        rows = self.db.execute(
            "select * from jobs where status in ('queued', 'running') or ended > ? order by "
            "case status when 'running' then 0 when 'queued' then 1 else 2 end, "
            "case when status = 'running' then started when status = 'queued' then n else -ended end", (since,))
        return [self._rec(r) for r in rows]

    def describe(self) -> str:
        return describe_jobs(self.status())

    # ------------------------------------------------------------ starting

    def _spawn(self, coro):
        t = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    def _turn_of(self, thread: str) -> dict:
        if not thread:
            return {}
        try:
            t = json.loads((self.turns / f"{thread}.json").read_text())
        except (OSError, ValueError):
            return {}
        return t if isinstance(t, dict) and time.time() - float(t.get("at") or 0) <= TURN_FRESH else {}

    def start(self, task: str, where: str = "pi", folder: str = "", asked: str = "", qid: str = "",
              thread: str = "", label: str = "", source: str = "") -> dict:
        """Put a job on the list and return its record at once; it starts when a slot is free.
        `source` is where the question came from ("phone"), for a caller with no voice thread:
        it is kept with the job, so its report still goes there after a restart."""
        self._ensure_boot()
        task = (task or "").strip()
        where = (where or "pi").strip().lower()
        if not task:
            raise ValueError("nothing to do: the task is empty")
        if where not in ("pi", "mac"):
            raise ValueError("where is pi or mac")
        if where == "pi":
            folder = os.path.abspath(os.path.expanduser(folder or str(Path.home())))
            if not os.path.isdir(folder):
                # A folder the work is to make ("in /tmp/new, create..."): the job runs in the
                # nearest folder that exists, and its task still names the one it makes.
                parent = Path(folder)
                while not parent.is_dir() and parent != parent.parent:
                    parent = parent.parent
                if not parent.is_dir() or str(parent) == "/":
                    raise ValueError(f"there is no folder {folder} on the Pi, so nothing was started; pass one that exists")
                if folder not in task:
                    task = f"{task} (in the folder {folder}, which doesn't exist yet: make it)"
                folder = str(parent)
        elif not folder.strip():
            raise ValueError("a Mac job needs --folder, the project's folder on the Mac")
        # The question behind it, as it stands now: by the time a queued job runs, the voice
        # thread's turn file belongs to some later question.
        turn = self._turn_of(thread)
        if qid and turn.get("qid") and turn.get("qid") != qid:
            turn = {}
        turn = dict(turn) or {"source": source or "unknown", "qid": qid, "heard": asked}
        turn["asked_at"] = turn.get("at") or time.time()
        asked = asked or turn.get("heard", "") or ""
        qid = qid or turn.get("qid", "") or ""
        jid, now = self._new_id(), time.time()
        cur = self.db.execute(
            'insert into jobs (id, qid, asked, task, label, "where", folder, thread, status, created, updated, turn) '
            "values (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)",
            (jid, qid, asked, task, (label or "").strip() or label_for(task), where, folder.strip(), thread, now, now,
             json.dumps(turn)))
        n = cur.lastrowid
        log.info("job %s asked for (%s, %s): %s", jid, where, folder, task[:160])
        self._pump()
        return self._rec(self._row(n))

    def _pump(self):
        """Start waiting jobs, oldest first, while there are free slots. One held back for a
        while (retry_at: the usage limit, a session that just died) waits until then."""
        if self._closed:
            return
        running = self.db.execute("select count(*) from jobs where status = 'running'").fetchone()[0]
        while self.max_jobs is None or running < self.max_jobs:
            row = self.db.execute("select * from jobs where status = 'queued' and retry_at <= ? order by n limit 1",
                                  (time.time(),)).fetchone()
            if not row:
                break
            self._launch(row)
            running += 1
        self._wake_for_held()

    def _wake_for_held(self):
        """One wake-up for the soonest job held back, so it starts on time even when nothing
        else happens (after a restart too, since the hold is on disk)."""
        nxt = self.db.execute("select min(retry_at) from jobs where status = 'queued' and retry_at > ?",
                              (time.time(),)).fetchone()[0]
        if not nxt or (self._waker is not None and not self._waker.done() and self._wake_at <= nxt):
            return
        if self._waker is not None and not self._waker.done():
            self._waker.cancel()
        try:
            self._waker = self._spawn(self._pump_later(nxt - time.time()))
            self._wake_at = nxt
        except RuntimeError:
            pass        # no loop yet: the boot pumps

    async def _pump_later(self, delay: float):
        await asyncio.sleep(max(0.0, delay) + 0.05)
        self._waker = None
        self._pump()

    def _launch(self, row):
        n = row["n"]
        # A job picked back up keeps the time it first started: it is the same job.
        self._update(n, status="running", started=row["started"] if row["cut"] and row["started"] else time.time(),
                     retry_at=0)
        live = self.live[n] = _Live()
        if row["where"] == "pi":
            self._write_turn(row)
        live.task = self._spawn(self._run(n, live))
        log.info("job %s %s", row["id"], f"picked back up ({row['cut']})" if row["cut"] else "started")

    def _job_thread(self, row) -> str:
        return f"job-{row['id']}"

    def _write_turn(self, row, turn: dict | None = None):
        """The question the job answers, where action_gate reads it, stamped now."""
        try:
            t = dict(turn if turn is not None else json.loads(row["turn"] or "{}"))
        except ValueError:
            t = {}
        t.update(at=time.time(), job=row["id"])
        path = self.turns / f"{self._job_thread(row)}.json"
        tmp = self.turns / f".{self._job_thread(row)}.tmp"
        tmp.write_text(json.dumps(t))
        tmp.replace(path)

    async def _run(self, n: int, live: _Live):
        row = self._row(n)
        try:
            if row["where"] == "pi":
                env = {**os.environ, "SUNDAY_THREAD": self._job_thread(row), "VOICE_DATA": str(self.data),
                       "VOICE_PORT": str(self.port)}
                if not env.get("CLAUDE_CODE_OAUTH_TOKEN") and not env.get("ANTHROPIC_API_KEY"):
                    token = _machine_token()
                    if token:
                        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
                # Cut off partway with a session to go back to: that session carries on, so it
                # knows everything it did and found. With none (it died before it began), it
                # starts again from the task, told to check what the first try did.
                prompt = self._resume_prompt(row) if row["cut"] and row["session"] else self._pi_prompt(row)
                await self._session(n, live, self.commands["pi"](self._rec(row)), row["folder"], env, prompt,
                                    fresh_turn=True)
            elif row["cut"] and row["how"] == "headless" and row["session"]:
                await self._resume_mac(n, live)
            else:
                await self._run_mac(n, live)
        except Exception as e:
            log.exception("job %s failed to run", row["id"])
            self._finish(n, "failed", error=f"error: {type(e).__name__}: {e}")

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
        hook = {"type": "command", "command": f"{self.python} {self.here / 'action_gate.py'} hook", "timeout": 150}
        # Never the running copy: jobs.py's hook refuses a change a release would overwrite.
        live = {"type": "command", "command": f"{self.python} {self.here / 'jobs.py'} hook", "timeout": 20}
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
        return ["claude", "-p", "--model", JUDGE_MODEL, "--setting-sources", "", "--strict-mcp-config", "--tools", "",
                "--output-format", "text", prompt]

    async def _left_undone(self, row, said: str) -> str:
        """What the job's own report shows is still undone of what he asked; "" when it is all
        done, and "" when the check can't be had, so it never holds a job up."""
        prompt = JUDGE_PROMPT.format(asked=(row["asked"] or row["task"])[:1500], task=row["task"][:3000],
                                     result=" ".join(said.split())[:3000])
        env = {**os.environ}
        if not env.get("CLAUDE_CODE_OAUTH_TOKEN") and not env.get("ANTHROPIC_API_KEY"):
            token = _machine_token()
            if token:
                env["CLAUDE_CODE_OAUTH_TOKEN"] = token
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *self.commands["judge"](prompt), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env=env, start_new_session=True)
            out, _ = await asyncio.wait_for(proc.communicate(), 120)
            m = re.search(r"\{.*\}", out.decode(errors="replace"), re.S)
            verdict = json.loads(m.group(0)) if m else {}
        except Exception as e:
            log.warning("job %s: its end couldn't be checked (%s); taken as it is", row["id"], e)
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

        async def read_errs():
            async for line in proc.stderr:
                errs.append(line.decode(errors="replace").rstrip())

        err_task = self._spawn(read_errs())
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
                        and not m.get("is_error") and m.get("subtype", "success") == "success"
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
                        and not m.get("is_error") and m.get("subtype", "success") == "success"):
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
        live.closing = True
        final = final or pending
        if refresh:
            refresh.cancel()
        await self._close(proc)
        err_task.cancel()
        if live.stopping or self._row(n)["status"] != "running":
            return
        tail = " ".join(errs)[-600:]
        if timed_out:
            self._finish(n, "failed", error=f"timeout: past {JOB_HOURS:g} hours")
        elif final and not final.get("is_error") and final.get("subtype", "success") == "success":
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
        for sig, wait in ((None, 15), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            if sig is not None:
                try:
                    os.killpg(proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            try:
                await asyncio.wait_for(proc.wait(), wait)
                return
            except asyncio.TimeoutError:
                continue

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
        for sig, wait in ((None, 3), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            if sig is not None:
                try:
                    os.killpg(proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            try:
                await asyncio.wait_for(proc.wait(), wait)
                return
            except asyncio.TimeoutError:
                continue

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
        # As relay.py's on(): the Pi's token goes over stdin, never on a command line.
        remote = ("IFS= read -r CLAUDE_CODE_OAUTH_TOKEN; TETHER_OAUTH_TOKEN=$CLAUDE_CODE_OAUTH_TOKEN; "
                  "export CLAUDE_CODE_OAUTH_TOKEN TETHER_OAUTH_TOKEN; exec zsh -lc " + shlex.quote(script))
        return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=30", mac, remote]

    def _relay_send_argv(self, rec: dict, message: str) -> list:
        return [self.python, str(self.here / "relay.py"), "send", "desk", message]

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
            token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or _machine_token()
            got = await self._session(n, live, self.commands["mac_session"](self._rec(row), {"folder": row["folder"]}),
                                      None, {**os.environ}, self._resume_prompt(row), (token + "\n").encode(),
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

        async def read_errs():
            async for line in proc.stderr:
                errs.append(line.decode(errors="replace").rstrip())

        err_task = self._spawn(read_errs())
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
                    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or _machine_token()
                    await self._session(n, live, self.commands["mac_session"](self._rec(self._row(n)), ev), None,
                                        {**os.environ}, ev.get("prompt") or row["task"], (token + "\n").encode())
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

    # ------------------------------------------------------------ stopping, changing, news

    def stop(self, which: str = "latest", tell: bool = False) -> dict:
        """Stop a job: a waiting one never starts, a running one is ended now. Said only with
        tell=True, since the turn that stopped it says so itself."""
        self._ensure_boot()
        row = self._find(which)
        n = row["n"]
        if row["status"] in FINAL:
            return self._rec(row)
        live = self.live.get(n)
        if live:
            live.stopping = True
            if live.proc:
                self._spawn(self._kill(live))
            if live.route == "desk":
                self._tell_desk(n, self._stop_message(row))
        self._finish(n, "stopped", tell=tell)
        log.info("job %s stopped", row["id"])
        return self._rec(self._row(n))

    def change(self, which: str, words_: str, thread: str = "") -> dict:
        """Hand his words to a job: a waiting one gets them in its task, a running one is told."""
        self._ensure_boot()
        words_ = (words_ or "").strip()
        if not words_:
            raise ValueError("nothing to pass on")
        row = self._find(which)
        n = row["n"]
        if row["status"] == "queued":
            self._update(n, task=row["task"] + f"\n\n(Then he added: {words_})")
            return self._rec(self._row(n))
        live = self.live.get(n)
        if row["status"] != "running" or (live and (live.closing or live.stopping)):
            raise ValueError(f"{row['id']} has already finished, so nothing was passed on; start a new job for that")
        # His newer words stand behind what the job does from here, for the gate too.
        new = self._turn_of(thread)
        if new:
            try:
                old = json.loads(row["turn"] or "{}")
            except ValueError:
                old = {}
            merged = {**new, "heard": f"{old.get('heard', '')} ... Later: {new.get('heard', '')}".strip(" ."),
                      "asked_at": old.get("asked_at") or new.get("at")}
            self._update(n, turn=json.dumps(merged))
            if row["where"] == "pi":
                self._write_turn(self._row(n), merged)
        if live and live.proc and live.proc.returncode is None:
            self._say_to(live, self._change_text(words_))
        elif live and live.route == "desk" or (row["where"] == "mac" and row["how"] == "desk"):
            self._relay_change(n, words_)
        elif live:
            live.early.append(words_)       # a Mac job still on its way to the desk or a session
        else:
            raise ValueError(f"{row['id']} can't take changes now; stop it and start it again with the change")
        self._update(n, progress=f"changed: {words_[:120]}")
        log.info("job %s changed: %s", row["id"], words_[:120])
        return self._rec(self._row(n))

    def news(self, which: str, text: str) -> dict:
        """A job's one word to him before it is done."""
        self._ensure_boot()
        text = " ".join((text or "").split())[:400]
        if not text:
            raise ValueError("no news to pass on")
        row = self._find(which)
        if row["status"] != "running":
            raise ValueError(f"{row['id']} isn't running, so its news wasn't passed on")
        if row["news"]:
            raise ValueError(f"{row['id']} has already passed on its one piece of news; save the rest for the end")
        self._update(row["n"], news=1)
        self._queue_report(row["n"], "news", text)
        return self._rec(self._row(row["n"]))

    def finish_mac(self, which: str, text: str, ok: bool = True) -> dict:
        """The desk on the Mac reporting a job's end (jobs.py done / failed over ssh)."""
        self._ensure_boot()
        row = self._find(which)
        text = (text or "").strip()
        if row["where"] != "mac":
            raise ValueError(f"{row['id']} runs on the Pi and reports through its own session")
        revived = row["status"] == "failed" and (row["error"] or "").startswith("restart")
        if row["status"] != "running" and not revived:
            raise ValueError(f"{row['id']} is already {row['status']}, so this wasn't taken")
        if ok:
            self._finish(row["n"], "done", result=text or "It's done.", revive=revived)
        else:
            self._finish(row["n"], "failed", error=f"mac: {text[:300]}", text=text or None, revive=revived)
        return self._rec(self._row(row["n"]))

    def _finish(self, n: int, status: str, result: str = "", error: str = "", text: str | None = None,
                tell: bool = True, revive: bool = False):
        row = self._row(n)
        if self._closed or (row["status"] not in ACTIVE and not revive):
            return
        self._update(n, status=status, ended=time.time(), result=result or row["result"], error=error, pid=0,
                     reported=0, cut="", retry_at=0)
        (self.turns / f"{self._job_thread(row)}.json").unlink(missing_ok=True)
        live = self.live.pop(n, None)
        label = row["label"] or label_for(row["task"])
        said = text or (result if status == "done" else failure_line(label, error) if status == "failed"
                        else f"I stopped {label}.")
        if not tell or (live and live.caller_waiting):
            self._update(n, reported=1)       # whoever asked has the answer already
        else:
            self._queue_report(n, status, said)
        log.info("job %s %s: %s", row["id"], status, (said or "")[:160])
        self._pump()

    # ------------------------------------------------------------ reports, batched

    def _queue_report(self, n: int, kind: str, text: str):
        row = self._row(n)
        try:
            source = str(json.loads(row["turn"] or "{}").get("source") or "")
        except (ValueError, AttributeError):
            source = ""
        item = {"id": row["id"], "asked": row["asked"], "task": row["task"], "label": row["label"],
                "where": row["where"], "kind": kind, "text": text, "qid": row["qid"], "created": row["created"],
                "started": row["started"] or row["created"], "source": source}
        now = time.monotonic()
        if not self.pending:
            self._first = now
        self._last = now
        self.pending.append((n, item))
        if self._flusher is None:
            self._flusher = self._spawn(self._flush_later())

    async def _flush_later(self):
        """Reports that come within `batch` seconds of each other go out together, and none
        waits more than four windows behind the first."""
        while True:
            due = min(self._last + self.batch, self._first + 4 * self.batch)
            wait = due - time.monotonic()
            if wait <= 0:
                break
            await asyncio.sleep(wait)
        batch, self.pending, self._flusher = self.pending, [], None
        if not batch:
            return
        sending = {n for n, _ in batch}
        self._sending |= sending
        try:
            await self.report([item for _, item in batch])
        except Exception:
            log.exception("could not report %d job items; the pickup says them again", len(batch))
            return
        finally:
            self._sending -= sending
        for n, item in batch:
            if item["kind"] in FINAL:
                self._update(n, reported=1, updated=self._row(n)["updated"])

    async def flush(self):
        """Send whatever is waiting now (for shutdown and tests)."""
        if self._flusher:
            self._flusher.cancel()
            self._flusher = None
        self._last = self._first = time.monotonic() - 4 * self.batch
        if self.pending:
            self._flusher = self._spawn(self._flush_later())
            await self._flusher

    # ------------------------------------------------------------ picking work back up

    def _requeue(self, n: int, why: str, delay: float = 0.0, count: bool = True, pump: bool = True) -> bool:
        """Put a job that was cut off partway back on the list, to be picked up where it stopped
        on its own session. Nothing is said: what he hears is the job's end. False when it has
        been picked back up RESUMES times already, so the caller settles it as failed."""
        if self._closed:
            return True         # the server is going down: its next start picks the job up
        row = self._row(n)
        if count and row["resumes"] >= RESUMES:
            log.warning("job %s cut off again (%s) after %d pickups: not picked up again", row["id"], why,
                        row["resumes"])
            return False
        self.live.pop(n, None)
        (self.turns / f"{self._job_thread(row)}.json").unlink(missing_ok=True)
        self._update(n, status="queued", cut=why, resumes=row["resumes"] + (1 if count else 0), pid=0,
                     retry_at=time.time() + delay if delay else 0,
                     progress=LIMIT_WAITING if why == LIMIT_WAITING else "picking it back up where it stopped")
        log.info("job %s cut off (%s): picked back up%s", row["id"], why, f" in {delay:g}s" if delay else "")
        if pump:
            self._pump()
        return True

    def _hold_for_limit(self, n: int) -> bool:
        """A job the usage limit stopped waits for it to reset and carries on, tried again every
        LIMIT_RETRY_S, until LIMIT_HOURS after it was asked for. False once that has passed."""
        row = self._row(n)
        if time.time() - (row["created"] or time.time()) > LIMIT_HOURS * 3600:
            return False
        return self._requeue(n, LIMIT_WAITING, delay=LIMIT_RETRY_S, count=False)

    def _recover(self):
        """Jobs the last run left running: a Pi or headless session died with that server, so
        it is picked back up where it stopped (and said to have failed only once it has been
        cut off RESUMES times); a job the desk on the Mac took is still the desk's."""
        now = time.time()
        for row in self.db.execute("select * from jobs where status = 'running'").fetchall():
            if row["where"] == "mac" and row["how"] == "desk":
                continue
            self._kill_leftover(row["pid"])
            if self._requeue(row["n"], "the server restarted while it ran", pump=False):
                continue
            self._update(row["n"], status="failed", ended=now, error="restart: the server restarted while it ran",
                         reported=0, pid=0, cut="", retry_at=0)
            (self.turns / f"{self._job_thread(row)}.json").unlink(missing_ok=True)
            log.info("job %s was running when the server stopped, again: marked failed", row["id"])

    def sweep(self) -> dict:
        """The work pickup, every five minutes (ops/work-pickup.py) and whenever it is asked:
        a job still marked running whose work has gone is picked back up, a waiting one whose
        time has come starts, and a finished one whose end never reached him is said again."""
        self._ensure_boot()
        now = time.time()
        picked, failed, resent = [], [], []
        for row in self.db.execute("select * from jobs where status = 'running'").fetchall():
            if row["where"] == "mac" and row["how"] == "desk":
                continue            # the desk on the Mac has it, and says when it's done
            live = self.live.get(row["n"])
            if live and live.task is not None and not live.task.done():
                continue
            self._kill_leftover(row["pid"])     # never two sessions on one job
            if self._requeue(row["n"], "its work stopped without a word", pump=False):
                picked.append(row["id"])
            else:
                self._finish(row["n"], "failed", error="lost: its work stopped without a word")
                failed.append(row["id"])
        before = {r[0] for r in self.db.execute("select n from jobs where status = 'running'")}
        self._pump()
        started = [r["id"] for r in self.db.execute("select n, id from jobs where status = 'running'")
                   if r["n"] not in before]
        waiting = {n for n, _ in self.pending} | self._sending
        for row in self.db.execute("select * from jobs where status in ('done', 'failed', 'stopped') and reported = 0 "
                                   "and ended > ? order by ended", (now - RECENT,)).fetchall():
            if row["n"] in waiting:
                continue
            self._queue_report(row["n"], row["status"], self._said(row))
            resent.append(row["id"])
        held = [r["id"] for r in self.db.execute("select id from jobs where status = 'queued' and retry_at > ?", (now,))]
        running = self.db.execute("select count(*) from jobs where status = 'running'").fetchone()[0]
        if picked or failed or started or resent:
            log.info("pickup: picked back up %s, failed %s, started %s, said again %s", picked, failed, started, resent)
        return {"picked": picked, "failed": failed, "started": started, "resent": resent, "held": held,
                "running": running}

    def resume(self, which: str = "latest", words_: str = "") -> dict:
        """Pick a job back up on his word: one that failed or was stopped carries on where it
        stopped, on its own session, with his words if he gave any. "latest" is the job that
        ended last that way."""
        self._ensure_boot()
        w = (which or "latest").strip().lower()
        if w in ("latest", "last", "newest", "it", ""):
            row = self.db.execute("select * from jobs where status in ('failed', 'stopped') "
                                  "order by ended desc, n desc limit 1").fetchone()
            if not row:
                raise NoJob("no job has stopped short lately")
        else:
            row = self._find(which)
        if row["status"] in ACTIVE:
            raise ValueError(f"{row['id']} is still {row['status']}; pass his words to it with change instead")
        if row["status"] == "done":
            raise ValueError(f"{row['id']} already finished; start a new job for anything more")
        words_ = " ".join((words_ or "").split())
        why = "it is being picked back up" + (f", with this to go on: {words_}" if words_ else "")
        self._update(row["n"], status="queued", cut=why, resumes=row["resumes"] + 1, ended=None, error="",
                     reported=0, retry_at=0, progress="picking it back up where it stopped")
        log.info("job %s picked back up on his word", row["id"])
        self._pump()
        return self._rec(self._row(row["n"]))

    def _said(self, row) -> str:
        """What is said for a job that has ended."""
        label = row["label"] or label_for(row["task"])
        mac_said = (row["error"] or "").startswith("mac:") and row["error"][4:].strip()
        if row["status"] == "done":
            return row["result"]
        if row["status"] == "failed":
            return mac_said or failure_line(label, row["error"])
        return f"I stopped {label}."

    @staticmethod
    def _kill_leftover(pid: int):
        """A session that outlived its server (only where systemd didn't take it down with it)."""
        if not pid:
            return
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            return
        if b"claude" in cmdline or b"jobs.py" in cmdline or b"ssh" in cmdline:
            try:
                os.killpg(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass

    def _ensure_boot(self):
        if not self._booted:
            self._boot()

    def _boot(self):
        self._booted = True
        now = time.time()
        for row in self.db.execute("select * from jobs where status in ('done', 'failed', 'stopped') and reported = 0 "
                                   "order by ended").fetchall():
            if (row["ended"] or 0) < now - RECENT:
                self._update(row["n"], reported=1, updated=row["updated"])     # too old to be worth saying now
                continue
            self._queue_report(row["n"], row["status"], self._said(row))
        for row in self.db.execute("select * from jobs where status = 'running' and \"where\" = 'mac' and how = 'desk'"):
            self._spawn(self._desk_watch(row["n"], (row["started"] or now) + MAC_HOURS * 3600))
        self._pump()

    async def close(self, flush: bool = True):
        """Shut down: say what is waiting to be said, and end the sessions. Their jobs stay
        marked running, so the next start picks them back up."""
        if flush:
            await self.flush()
        # Closed first, so a session dying here settles nothing and frees no slot to start another.
        self._closed = True
        for t in list(self._tasks):
            t.cancel()
        for live in list(self.live.values()):
            for proc in (live.proc, live.helper):
                if proc and proc.returncode is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
                    try:
                        await asyncio.wait_for(proc.wait(), 5)
                    except asyncio.TimeoutError:
                        pass
        self.live.clear()

    # ------------------------------------------------------------ HTTP

    def started_line(self, rec: dict) -> str:
        where = "on the Pi" if rec["where"] == "pi" else "on your Mac"
        if rec["status"] == "queued":
            ahead = self.db.execute("select count(*) from jobs where status = 'running'").fetchone()[0]
            return f"Queued {rec['id']} {where} behind {words(ahead)} running: {rec['label']}. It starts when one finishes."
        if rec["status"] == "running" and rec.get("progress") == MAC_WAITING:
            return (f"Your Mac isn't answering, so {rec['id']} is waiting for it and starts the moment it's back: "
                    f"{rec['label']}.")
        if rec["status"] == "running":
            return f"Started {rec['id']} {where}: {rec['label']}."
        return f"{rec['id']} is {rec['status']}: {rec['label']}."

    async def _await_folder(self, rec: dict, wait: float) -> dict:
        """For a Mac job, wait (briefly) for the Mac to say the folder is there, so a wrong one comes
        back to the turn that asked and it can try again, as relay.py new did."""
        n = self.db.execute("select n from jobs where id = ? order by n desc limit 1", (rec["id"],)).fetchone()[0]
        live = self.live.get(n)
        if not live:
            return rec
        live.caller_waiting = True
        deadline = time.monotonic() + wait
        try:
            while time.monotonic() < deadline and not live.folder_checked and not live.mac_waiting \
                    and self._row(n)["status"] == "running":
                await asyncio.sleep(0.1)
        finally:
            live.caller_waiting = False
        return self._rec(self._row(n))

    async def handle(self, path: str, query: dict):
        """The localhost routes, for the server's request hook: (status, body) for /jobs...,
        None for any other path. `query` is parse_qs's dict, or a plain one."""
        if path != "/jobs" and not path.startswith("/jobs/"):
            return None
        q = {}
        for k, v in (query or {}).items():
            v = v[0] if isinstance(v, (list, tuple)) and v else v
            q[k] = "" if v is None or isinstance(v, (list, tuple)) else str(v)
        try:
            self._ensure_boot()
            if path == "/jobs":
                if q.get("id"):
                    rec = self._rec(self._find(q["id"]))
                    return 200, {"ok": True, "job": rec}
                return 200, {"ok": True, "jobs": self.status(), "describe": self.describe()}
            if path == "/jobs/start":
                rec = self.start(q.get("task", ""), q.get("where") or "pi", q.get("folder", ""), q.get("asked", ""),
                                 q.get("qid", ""), q.get("thread", ""), q.get("label", ""))
                try:
                    wait = min(max(float(q.get("wait") or 0), 0.0), 20.0)
                except ValueError:
                    wait = 0.0
                if wait and rec["where"] == "mac" and rec["status"] == "running":
                    rec = await self._await_folder(rec, wait)
                if rec["status"] == "failed":
                    detail = rec["error"].split(":", 1)[-1].strip()
                    return 200, {"ok": False, "job": rec, "error": f"nothing was started: {detail}"}
                return 200, {"ok": True, "job": rec, "said": self.started_line(rec)}
            if path == "/jobs/stop":
                rec = self.stop(q.get("id") or "latest", tell=q.get("tell") == "1")
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/change":
                rec = self.change(q.get("id") or "latest", q.get("words") or q.get("text", ""), q.get("thread", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/news":
                rec = self.news(q.get("id", ""), q.get("text", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/done":
                rec = self.finish_mac(q.get("id", ""), q.get("text", ""), ok=q.get("failed") != "1")
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/resume":
                rec = self.resume(q.get("id") or "latest", q.get("words") or q.get("text", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/sweep":
                return 200, {"ok": True, **self.sweep()}
            return 404, {"ok": False, "error": f"no route {path}"}
        except NoJob as e:
            return 404, {"ok": False, "error": str(e)}
        except ValueError as e:
            return 400, {"ok": False, "error": str(e)}
        except Exception as e:
            log.exception("job route %s failed", path)
            return 500, {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}


# ---------------------------------------------------------------- Mac helpers (own process)

def _relay(here: str):
    """relay.py, imported here in a helper process of its own: on import it takes over SIGTERM,
    which the voice server must keep."""
    sys.path.insert(0, here)
    import relay
    return relay


def _emit(**ev):
    print(json.dumps(ev), flush=True)


def mac_helper(spec: dict):
    """Start a Mac job by relay.py's new path: map the folder and check it, then hand the brief to
    the live desk, or say the desk isn't open so the runner runs it headless. One JSON event per
    line on stdout: folder (ok or why not), then desk or not_live."""
    relay = _relay(spec["here"])
    folder = relay.on_mac(spec["folder"])
    try:
        p = relay.on("mac", f"test -d {shlex.quote(folder)}", 20)
    except subprocess.TimeoutExpired:
        p = None
    if p is None or p.returncode not in (0, 1):
        _emit(event="folder", ok=False, folder=folder, why="unreachable",
              detail="the Mac can't be reached " + ((p.stderr or "").strip()[-200:] if p else "(timed out)"))
        return
    if p.returncode == 1:
        _emit(event="folder", ok=False, folder=folder, why="no_folder",
              detail=f"there is no folder {folder} on the Mac. The projects are under "
                     f"{relay.mtoa_config.get('desk.home', '~')}/Development; list it with ssh {relay.MAC} ls and "
                     "pass the absolute path")
        return
    _emit(event="folder", ok=True, folder=folder)
    jid = spec["id"]

    def post(verb: str) -> str:
        return (f"ssh {relay.HOST} \"VOICE_PORT={spec['port']} {spec['python']} {spec['jobs']} {verb} {jid}\" "
                f"<<'EOF'\n<{'the answer' if verb != 'news' else 'that one sentence'}>\nEOF")

    news = (f"If, before it's finished, you need {{his}} decision or find something {{he}}'d want to know right now, "
            f"post it once, in one plain sentence, by running:\n{post('news')}\nThe job keeps running.")
    brief = (relay._render("New task from {user} by voice.") + f" Work it in {folder}.\n\n{spec['task']}"
             f"{relay.NEW_SUFFIX}\n\n" + render(
                 f"(This is job {jid} on {{assistant}}'s job list. Run it in a background agent with a complete brief, "
                 "as you do for every task here, and keep taking messages. Whatever is said by voice about this work "
                 "later reaches you here: pass it to that agent before anything else, or stop the agent and brief a "
                 "new one.)"))
    back = render(f"\n\n(Sent by voice through the {{assistant}} speaker. The answer is read aloud from "
                  f"{{assistant}}'s job list, not by you: never send it to /say. When the job is finished, post the "
                  f"final answer, two or three plain sentences, by running:\n{post('done')}\nIf it can't be "
                  f"finished, post why the same way, with failed in place of done. {news})") + relay.VOICE
    if relay.deliver_live(relay.desk_title(), brief, back):
        _emit(event="desk")
        return
    prompt = (f"{spec['task']}{relay.NEW_SUFFIX}\n\n" + render(
        f"(This is job {jid} on {{assistant}}'s job list; your final reply is read aloud from it, so never send "
        f"anything to /say yourself. {news})"))
    _emit(event="not_live", folder=folder, ssh=relay.MAC, prompt=prompt)


def mac_tell(spec: dict):
    """Put a message in front of the live desk with nothing read aloud for it: he already knows."""
    relay = _relay(spec["here"])
    back = render("\n\n(Sent by voice through the {assistant} speaker. {He} has already been told, so don't read "
                  "anything aloud for this.)")
    _emit(delivered=relay.deliver_live(relay.desk_title(), spec["message"] + relay.ADAPT, back))


# ---------------------------------------------------------------- the command line

def _call(path: str, timeout: float = 15, **q) -> dict:
    url = f"http://127.0.0.1:{PORT}{path}?" + urllib.parse.urlencode({k: v for k, v in q.items() if v not in (None, "")})
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            return {"ok": False, "error": f"the job list answered {e.code}"}
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"the job list isn't reachable ({e})", "unreachable": True}


def _line(j: dict) -> str:
    took = ""
    if j["status"] == "running" and j.get("started"):
        took = f" {int((time.time() - j['started']) // 60)}m"
    tail = f" - {j['progress']}" if j["status"] == "running" and j.get("progress") else ""
    if j["status"] in FINAL:
        tail = f" - {(j.get('result') or j.get('error') or '')[:160]}"
    return f"{j['id']} {j['status']}{took} {j['where']}: {j['label']}{tail}"


def cli(argv: list) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="jobs.py", description="Sunday's background jobs.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="start a job; prints its id")
    s.add_argument("--where", choices=["pi", "mac"], default="pi")
    s.add_argument("--folder", default="")
    s.add_argument("--label", default="", help="a few words for it, read well after 'running:'")
    s.add_argument("task", nargs="+")
    sub.add_parser("list", help="what is running, waiting and recently finished")
    sub.add_parser("pickup", help="pick back up what was cut off, start what waits, say again what didn't reach him")
    r = sub.add_parser("resume", help="pick a job that failed or was stopped back up where it stopped")
    r.add_argument("id", nargs="?", default="latest")
    r.add_argument("text", nargs="*")
    for name in ("stop", "change", "news", "done", "failed"):
        c = sub.add_parser(name)
        c.add_argument("id")
        if name != "stop":
            c.add_argument("text", nargs="*")
    a = p.parse_args(argv)
    thread = os.environ.get("SUNDAY_THREAD", "")
    if a.cmd == "start":
        folder = a.folder
        if a.where == "pi":
            folder = os.path.abspath(os.path.expanduser(folder or str(Path.home())))
        wait = float(os.environ.get("VOICE_JOB_START_WAIT", "12")) if a.where == "mac" else 0
        out = _call("/jobs/start", timeout=wait + 15, task=" ".join(a.task), where=a.where, folder=folder,
                    label=a.label, thread=thread, wait=wait or None)
        if not out.get("ok"):
            print(f"Not started: {out.get('error') or out.get('reason')}", file=sys.stderr)
            return 1
        print(out["said"] + " Its result is said on its own when it finishes.")
        return 0
    if a.cmd == "pickup":
        out = _call("/jobs/sweep", timeout=60)
        if not out.get("ok"):
            print(out.get("error") or out.get("reason") or "the voice server didn't answer", file=sys.stderr)
            return 1
        print(json.dumps({k: out.get(k) for k in ("picked", "failed", "started", "resent", "held", "running")}))
        return 0
    if a.cmd == "resume":
        out = _call("/jobs/resume", id=a.id, words=" ".join(a.text).strip(), thread=thread)
        if out.get("ok"):
            print(f"Picked {out['job']['id']} back up ({out['job']['label']}); it carries on where it stopped and is "
                  "said when it finishes.")
            return 0
        print(f"Not picked up: {out.get('error') or out.get('reason')}", file=sys.stderr)
        return 1
    if a.cmd == "list":
        out = _call("/jobs")
        if not out.get("ok"):
            print(out.get("error") or out.get("reason"), file=sys.stderr)
            return 1
        print(out["describe"])
        for j in out["jobs"]:
            print("  " + _line(j))
        return 0
    if a.cmd == "stop":
        out = _call("/jobs/stop", id=a.id)
        if out.get("ok"):
            print(f"Stopped {out['job']['id']}: {out['job']['label']}." if out["job"]["status"] == "stopped"
                  else f"{out['job']['id']} had already {out['job']['status'].replace('done', 'finished')}.")
            return 0
    else:
        text = " ".join(a.text).strip()
        if not text and a.cmd in ("done", "failed", "news") and not sys.stdin.isatty():
            text = sys.stdin.read().strip()
        if a.cmd == "change":
            out = _call("/jobs/change", id=a.id, words=text, thread=thread)
            if out.get("ok"):
                print(f"Passed to {out['job']['id']} ({out['job']['label']}); it carries on with the change.")
                return 0
        elif a.cmd == "news":
            out = _call("/jobs/news", id=a.id, text=text)
            if out.get("ok"):
                print("Passed on. Carry on with the job.")
                return 0
        else:
            out = _call("/jobs/done", id=a.id, text=text, failed="1" if a.cmd == "failed" else None)
            if out.get("ok"):
                print(f"Recorded {out['job']['id']} as {out['job']['status']}; it will be said from the job list.")
                return 0
    print(f"Not done: {out.get('error') or out.get('reason')}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------- selftest

FAKE_CLAUDE = r'''
import json, queue, re, sys, threading, time
q = queue.Queue()
def reader():
    for line in sys.stdin:
        q.put(line)
    q.put(None)
threading.Thread(target=reader, daemon=True).start()
def out(**m):
    print(json.dumps(m), flush=True)
out(type="system", subtype="init", session_id="fake-session")
while True:
    line = q.get()
    if line is None:
        break
    if not line.startswith("{"):
        continue                        # a token preamble
    m = json.loads(line)
    if m.get("type") != "user":
        continue
    text = m["message"]["content"]
    out(type="user", isReplay=True, message=m["message"])
    if "CRASH" in text:
        print("Error: not logged in", file=sys.stderr, flush=True)
        sys.exit(3)
    secs = 0.05 if "was cut off partway" in text else float((re.search(r"SLEEP=([\d.]+)", text) or [0, "0.05"])[1])
    out(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash",
        "input": {"command": "sleep", "description": "Working on it"}}]})
    end, extra, interrupted = time.time() + secs, [], False
    while time.time() < end:
        try:
            l = q.get(timeout=max(0.01, end - time.time()))
        except queue.Empty:
            break
        if l is None:
            sys.exit(0)
        mm = json.loads(l)
        if mm.get("type") == "control_request":
            interrupted = True
            break
        if mm.get("type") == "user":
            extra.append(mm)
    for mm in extra:                    # taken in at the tool boundary, as Claude Code does
        out(type="user", isReplay=True, message=mm["message"])
    if interrupted:
        out(type="result", subtype="error_during_execution", is_error=True, result="")
        continue
    if "LIMIT" in text:
        out(type="result", subtype="success", is_error=True, result="Claude AI usage limit reached")
        continue
    got = " ".join(mm["message"]["content"].split("]", 1)[-1].split("\n")[0].strip() for mm in extra)
    out(type="assistant", message={"content": [{"type": "text", "text": "Done."}]})
    out(type="result", subtype="success", is_error=False, session_id="fake-session",
        result="I finished the job." + (f" With the change: {got}" if got else ""))
'''

FAKE_MAC_START = r'''
import json, sys, time
spec = json.loads(sys.argv[1])
task = spec["task"]
def emit(**e):
    print(json.dumps(e), flush=True)
if "NOFOLDER" in task:
    emit(event="folder", ok=False, folder=spec["folder"], why="no_folder", detail="there is no folder " + spec["folder"] + " on the Mac")
    sys.exit(0)
time.sleep(0.1)
emit(event="folder", ok=True, folder="/Users/owner/" + spec["folder"].lstrip("~/"))
if "HEADLESS" in task:
    emit(event="not_live", folder=spec["folder"], ssh="mac", prompt=task + " (headless brief)")
else:
    emit(event="desk")
'''


def selftest() -> int:
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="jobs-selftest-"))
    fails = 0

    def expect(name, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": got {got!r}, wanted {want!r}"))

    def expect_true(name, cond, detail=""):
        nonlocal fails
        fails += not cond
        print(("ok    " if cond else "FAIL  ") + name + ("" if cond else f": {detail}"))

    fake = tmp / "fake_claude.py"
    fake.write_text(FAKE_CLAUDE)
    fake_mac = tmp / "fake_mac_start.py"
    fake_mac.write_text(FAKE_MAC_START)
    relay_log = tmp / "relay_calls.jsonl"
    fake_send = tmp / "fake_send.py"
    fake_send.write_text(f"import json, sys\nopen({str(relay_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    work = tmp / "work"
    work.mkdir()
    commands = {"pi": lambda rec: [sys.executable, str(fake)],
                "mac_start": lambda rec: [sys.executable, str(fake_mac), json.dumps({"task": rec["task"],
                                                                                     "folder": rec["folder"]})],
                "mac_session": lambda rec, ev: [sys.executable, str(fake)],
                "relay_send": lambda rec, msg: [sys.executable, str(fake_send), "send", msg],
                "mac_tell": lambda rec, msg: [sys.executable, str(fake_send), "tell", msg],
                "judge": lambda prompt: [sys.executable, "-c", "print('{\"done\": true, \"missing\": \"\"}')"]}

    async def until(cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            await asyncio.sleep(0.02)
        return False

    async def run() -> None:
        # ---------- the hook: a table of decisions
        data = tmp / "hookdata"
        (data / "turns").mkdir(parents=True)
        now = 1_000_000.0
        (data / "turns" / "t0.json").write_text(json.dumps({"at": now - 3, "qid": "q1", "heard": "what's up"}))
        (data / "turns" / "t1.json").write_text(json.dumps({"at": now - 20, "qid": "q2", "heard": "fix the menu"}))
        (data / "turns" / "t2.json").write_text(json.dumps({"at": now - 4000, "qid": "q3"}))

        def bash(c, cwd="/home/sunday"):
            return {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": cwd}

        table = [
            # (call, thread, allowed, a word the reason must hold)
            (bash("~/voice-assistant/facts.py voice"), "t0", True, ""),
            (bash("curl -s https://taylorurl.com | head"), "t0", True, ""),
            (bash('~/voice-assistant/relay.py ask desk "what emails do I have"'), "t0", True, ""),
            (bash('~/voice-assistant/relay.py send desk "hold the emails"'), "t0", True, ""),
            (bash("~/voice-assistant/live.py weather"), "t0", True, ""),
            (bash("git status && git log --oneline -5"), "t0", True, ""),
            (bash("git diff HEAD~1 -- server/"), "t0", True, ""),
            (bash("gh pr list --state open"), "t0", True, ""),
            (bash("grep -n 'git push' ~/voice-assistant/system_prompt.md"), "t0", True, ""),
            (bash("echo 'run git commit later' > /tmp/note.txt"), "t0", True, ""),
            (bash("cat > /tmp/draft.md <<'EOF'\ngit push origin main\nrm -rf ~/x\nEOF"), "t0", True, ""),
            (bash("ls ~/Development 2>/dev/null; true"), "t0", True, ""),
            (bash("python3 -c 'print(1)' 2>&1"), "t0", True, ""),
            (bash("rm -f /tmp/old.txt && mv /tmp/a /tmp/b"), "t0", True, ""),
            (bash("sed -i 's/a/b/' /tmp/x.txt"), "t0", True, ""),
            (bash("ssh trenton-mac 'cd ~/Development/x && git log -3'"), "t0", True, ""),
            (bash("ssh trenton-mac ls ~/Development"), "t0", True, ""),
            (bash('~/voice-assistant/jobs.py start --where mac --folder ~/Development/x "fix the menu"'), "t0", True, ""),
            ({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, "t0", True, ""),
            ({"tool_name": "Edit", "tool_input": {"file_path": "/home/sunday/x.py"}}, "t0", False, "editing a file"),
            ({"tool_name": "Write", "tool_input": {"file_path": "/tmp/x"}}, "t0", False, "jobs.py start"),
            ({"tool_name": "MultiEdit", "tool_input": {}}, "", False, "editing a file"),
            ({"tool_name": "NotebookEdit", "tool_input": {}}, "t0", False, "editing a file"),
            (bash("cd ~/Development/x && git commit -am 'fix'"), "t0", False, "git commit"),
            (bash("git push origin develop"), "t0", False, "git push"),
            (bash("git -C ~/x merge feature"), "t0", False, "git merge"),
            (bash("git rebase main"), "t0", False, "git rebase"),
            (bash("git checkout -b fix/menu"), "t0", False, "a new git branch"),
            (bash("gh pr create --fill"), "t0", False, "gh pr create"),
            (bash("gh pr merge 12 --squash"), "t0", False, "gh pr merge"),
            (bash("npm install left-pad"), "t0", False, "npm install"),
            (bash("pip install requests"), "t0", False, "pip install"),
            (bash("python3 -m pip install requests"), "t0", False, "pip install"),
            (bash("./deploy/deploy-server.sh"), "t0", False, "deploy"),
            (bash("bash deploy/deploy-cube.sh cube1"), "t0", False, "deploy"),
            (bash("vercel --prod"), "t0", False, "deploy"),
            (bash("sudo systemctl restart voice-assistant"), "t0", False, "restarting a service"),
            (bash('~/voice-assistant/relay.py new ~/Development/x "fix the menu"'), "t0", False, "--where mac"),
            (bash('cd ~ && python3 relay.py new ~/x "y"'), "t0", False, "--where mac"),
            (bash("sed -i 's/a/b/' ~/voice-assistant/system_prompt.md"), "t0", False, "an in-place edit"),
            (bash("echo hi > notes.txt"), "t0", False, "writing a file"),
            (bash("echo hi >> ~/.bashrc"), "t0", False, "writing a file"),
            (bash("cat > ~/draft.md <<'EOF'\nhello\nEOF"), "t0", False, "writing a file"),
            (bash("echo x | tee ~/x.txt"), "t0", False, "writing a file"),
            (bash("rm -rf ~/Development/old"), "t0", False, "deleting files"),
            (bash("mv ~/a.txt /tmp/a.txt"), "t0", False, "moving files"),
            (bash("ssh trenton-mac 'cd ~/Development/x && git push'"), "t0", False, "git push over ssh"),
            (bash("ssh -o ConnectTimeout=5 trenton-mac \"rm ~/Desktop/old.pdf\""), "t0", False, "deleting files over ssh"),
            (bash("ssh trenton-mac 'bash -lc \"npm install\"'"), "t0", False, "npm install over ssh"),
            (bash('ssh trenton-mac "~/voice-assistant/relay.py new ~/x y"'), "t0", False, "over ssh"),
            # the turn budget
            (bash("~/voice-assistant/facts.py voice"), "t1", False, "past its 12-second budget"),
            ({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, "t1", False, "budget"),
            (bash('~/voice-assistant/jobs.py start --folder ~/x "fix the menu"'), "t1", True, ""),
            (bash('cd ~ && python3 ~/voice-assistant/jobs.py list'), "t1", True, ""),
            (bash('jobs.py list && facts.py voice'), "t1", False, "budget"),
            (bash("~/voice-assistant/facts.py voice"), "t2", True, ""),         # a stale turn: no budget
            (bash("~/voice-assistant/facts.py voice"), "", True, ""),           # no thread: no budget
            (bash("git push"), "job-j3", True, ""),                             # a job session
        ]
        for call, thread, want, word in table:
            allowed, reason = hook_decision(call, thread, data, now, 12)
            label = (call.get("tool_input", {}).get("command") or call["tool_name"]).replace("\n", " ")[:58]
            ok = allowed == want and (not word or word in reason)
            expect_true(f"hook {'allows' if want else 'denies'} [{thread or '-'}] {label}", ok,
                        f"allowed={allowed} reason={reason!r}")
        proc = subprocess.run([sys.executable, str(JOBS_FILE), "hook"], capture_output=True, text=True,
                              input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": "/x"}}),
                              env={**os.environ, "SUNDAY_THREAD": ""})
        out = json.loads(proc.stdout or "{}").get("hookSpecificOutput", {})
        expect("hook prints a PreToolUse deny and exits 0",
               (proc.returncode, out.get("hookEventName"), out.get("permissionDecision")), (0, "PreToolUse", "deny"))
        proc = subprocess.run([sys.executable, str(JOBS_FILE), "hook"], capture_output=True, text=True, input="not json")
        expect("hook fails open on garbage", (proc.returncode, proc.stdout), (0, ""))

        # ---------- wording
        expect("label: hide the overlay", label_for("Hide the game overlay when he's in a fullscreen game."),
               "hiding the game overlay")
        expect("label: check the totals", label_for("Check the Stripe totals for November"), "checking the Stripe totals")
        expect("label: can you fix", label_for("Can you fix the menu on the TaylorURL site"),
               "fixing the menu on the TaylorURL site")
        expect("label: run the tests", label_for("run the tests, then tell me"), "running the tests")
        expect("label: a file name stays whole", label_for("Create a file named done.txt here containing the word "
                                                           "ready, then say it's done."), "creating a file named done.txt")
        t = 5_000_000.0
        recs = [{"status": "running", "label": "hiding the game overlay", "started": t - 240, "where": "pi"},
                {"status": "running", "label": "checking the Stripe totals", "started": t - 10, "where": "pi"}]
        expect("describe two running", describe_jobs(recs, t),
               "Two jobs running: hiding the game overlay, about four minutes in; checking the Stripe totals, "
               "just started.")
        expect("describe running and waiting", describe_jobs(
            recs[:1] + [{"status": "queued", "label": "fixing the menu", "created": t, "where": "mac"}], t),
            "One job running: hiding the game overlay, about four minutes in. One more waiting: fixing the menu "
            "on your Mac.")
        expect("describe none", describe_jobs([], t), "No jobs running.")
        expect("describe last finished", describe_jobs(
            [{"status": "done", "label": "fixing the menu", "ended": t - 600, "where": "pi"}], t),
            "No jobs running. The last one, fixing the menu, finished about ten minutes ago.")
        expect("describe an hour in", since_phrase(3700), "about an hour in")

        # ---------- batching, on its own clock
        calls = []

        async def rep(items):
            calls.append([(i["id"], i["kind"]) for i in items])

        d0 = tmp / "batch"
        r0 = JobRunner(d0, rep, here=HERE, batch=0.3, commands=commands)
        a = r0.start("SLEEP=30 a", folder=str(work))
        b = r0.start("SLEEP=30 b", folder=str(work))
        c = r0.start("SLEEP=30 c", folder=str(work))
        await until(lambda: all(r0.live.get(x) and r0.live[x].proc for x in r0.live))
        r0.stop(a["id"], tell=True)
        await asyncio.sleep(0.15)
        r0.stop(b["id"], tell=True)          # within the window of the first: one call
        await asyncio.sleep(0.8)
        r0.stop(c["id"], tell=True)          # long after: a call of its own
        await asyncio.sleep(0.6)
        expect("reports within the window go out in one call", [len(x) for x in calls], [2, 1])
        await r0.close()

        # ---------- the cap, the queue, done, change, news, stop
        reports = []

        async def report(items):
            reports.append(items)

        d1 = tmp / "one"
        (d1 / "turns").mkdir(parents=True)
        (d1 / "turns" / "t0.json").write_text(json.dumps({"at": time.time(), "qid": "q9", "source": "voice",
                                                          "voice": "pass", "heard": "fix all the things"}))
        r = JobRunner(d1, report, here=HERE, batch=0.3, commands=commands, port=18794)
        jobs = [r.start(f"SLEEP=1.2 job {i}", folder=str(work), thread="t0") for i in range(6)]
        st = [j["status"] for j in r.status()]
        expect("all six start at once, none waits", (st.count("running"), st.count("queued")), (6, 0))
        expect("ids are short and speakable", [j["id"] for j in jobs], ["j1", "j2", "j3", "j4", "j5", "j6"])
        expect("the question is tied to the job", (jobs[0]["qid"], jobs[0]["asked"]), ("q9", "fix all the things"))
        tf = d1 / "turns" / "job-j1.json"
        tj = json.loads(tf.read_text()) if tf.exists() else {}
        expect("the job's turn file copies the question, stamped now",
               (tj.get("qid"), tj.get("heard"), tj.get("voice"), abs(tj.get("at", 0) - time.time()) < 5),
               ("q9", "fix all the things", "pass", True))
        await until(lambda: all(j["status"] == "done" for j in r.status() if j["id"] in {x["id"] for x in jobs}), 15)
        recs = {j["id"]: j for j in r.status()}
        expect("all six finished", sorted(j["status"] for j in recs.values()), ["done"] * 6)
        overlap = max(sum(1 for o in recs.values() if o["started"] <= x["started"] < o["ended"]) for x in recs.values())
        expect("all six ran side by side", overlap, 6)
        expect("the job's result is its last words", recs["j1"]["result"], "I finished the job.")
        expect("its turn file is gone once it ends", tf.exists(), False)
        await until(lambda: sum(len(x) for x in reports) >= 6, 5)
        done_items = [i for batch in reports for i in batch if i["kind"] == "done"]
        expect("every job reported once", sorted(i["id"] for i in done_items), [f"j{i}" for i in range(1, 7)])
        expect_true("finishing together is one report", len(reports) <= 3, f"{len(reports)} calls")
        expect("an item says who asked and what", sorted(done_items[0].keys()),
               ["asked", "created", "id", "kind", "label", "qid", "source", "started", "task", "text", "where"])

        reports.clear()
        j = r.start("SLEEP=1.5 bake the bread", folder=str(work))
        await until(lambda: r.live.get(r._find(j["id"])["n"]) and r.live[r._find(j["id"])["n"]].proc)
        await asyncio.sleep(0.3)
        r.change(j["id"], "use the banana recipe")
        await until(lambda: r.get(j["id"])["status"] != "running", 10)
        expect_true("a change reaches the running session and shapes its result",
                    "banana" in (r.get(j["id"])["result"] or ""), repr(r.get(j["id"])))

        reports.clear()
        j = r.start("SLEEP=2 look into it", folder=str(work))
        await until(lambda: r.get(j["id"])["status"] == "running")
        r.news(j["id"], "The totals are off by forty dollars.")
        try:
            r.news(j["id"], "And another thing.")
            second = "taken"
        except ValueError as e:
            second = "refused" if "already" in str(e) else str(e)
        expect("one piece of news per job", second, "refused")
        await until(lambda: r.get(j["id"])["status"] == "done", 10)
        try:
            r.news(j["id"], "Late word.")
            late = "taken"
        except ValueError:
            late = "refused"
        expect("no news once it has finished", late, "refused")
        await until(lambda: any(i["kind"] == "done" and i["id"] == j["id"] for b in reports for i in b), 5)
        kinds = [i["kind"] for b in reports for i in b if i["id"] == j["id"]]
        expect("the news is said, and before the result", kinds, ["news", "done"])

        reports.clear()
        j = r.start("SLEEP=30 a long one", folder=str(work))
        await until(lambda: r.live.get(r._find(j["id"])["n"]) and r.live[r._find(j["id"])["n"]].proc)
        proc = r.live[r._find(j["id"])["n"]].proc
        got = r.stop("latest")
        expect("stop latest stops the running job", (got["id"], got["status"]), (j["id"], "stopped"))
        await until(lambda: proc.returncode is not None, 10)
        expect_true("its session is ended", proc.returncode is not None)
        try:
            r.change(j["id"], "too late")
            ch = "taken"
        except ValueError:
            ch = "refused"
        expect("a stopped job takes no change", ch, "refused")
        await asyncio.sleep(0.5)
        expect("a stop he asked for isn't said again", [i for b in reports for i in b], [])
        q1 = r.start("SLEEP=0.1 waits", folder=str(work))
        expect("a job with a slot free runs at once", q1["status"], "running")
        j = r.start("CRASH", folder=str(work), label="checking the crash")
        await until(lambda: r.get(j["id"])["status"] != "running", 10)
        g = r.get(j["id"])
        expect("a session that dies fails with a plain reason", (g["status"], g["error"].split(":")[0]),
               ("failed", "auth"))
        await until(lambda: any(i["id"] == j["id"] for b in reports for i in b), 5)
        said = [i["text"] for b in reports for i in b if i["id"] == j["id"]]
        expect("and is said in plain words", said, ["Checking the crash couldn't run, because I couldn't sign in."])
        j = r.start("LIMIT", folder=str(work), label="checking the limit")
        await until(lambda: r.get(j["id"])["status"] != "running", 10)
        expect("a usage limit is told apart: the job waits for it to reset",
               (r.get(j["id"])["status"], r.get(j["id"])["progress"]), ("queued", LIMIT_WAITING))
        r.stop(j["id"])

        # ---------- the routes
        out = await r.handle("/health", {})
        expect("other paths are left to the server", out, None)
        code, body = await r.handle("/jobs/start", {"task": ["SLEEP=2 tidy the notes"], "where": ["pi"],
                                                    "folder": [str(work)], "thread": ["t0"]})
        expect("/jobs/start starts", (code, body["ok"], body["job"]["status"]), (200, True, "running"))
        await until(lambda: r.live.get(r._find(body["job"]["id"])["n"]) and r.live[r._find(body["job"]["id"])["n"]].proc)
        expect_true("/jobs/start says what started", body["said"].startswith(f"Started {body['job']['id']} on the Pi"),
                    body["said"])
        # A missing folder inside one that exists is made by the job (start() runs it in the
        # parent); one with nothing under / to stand in is refused.
        code, body2 = await r.handle("/jobs/start", {"task": "x", "folder": "/nope-sunday-selftest/a"})
        expect("/jobs/start refuses a folder the Pi doesn't have", (code, body2["ok"]), (400, False))
        code, body2 = await r.handle("/jobs", {})
        expect_true("/jobs lists and describes", code == 200 and body2["describe"] and body2["jobs"], repr(body2)[:200])
        code, body2 = await r.handle("/jobs", {"id": body["job"]["id"]})
        expect("/jobs?id= gets one", (code, body2["job"]["id"]), (200, body["job"]["id"]))
        code, body2 = await r.handle("/jobs/stop", {"id": "j99"})
        expect("/jobs/stop of no such job", code, 404)
        code, body2 = await r.handle("/jobs/news", {"id": body["job"]["id"], "text": "Halfway there."})
        expect("/jobs/news", (code, body2.get("ok")), (200, True))
        code, body2 = await r.handle("/jobs/change", {"id": "latest", "words": ""})
        expect("/jobs/change with nothing to say", code, 400)
        code, body2 = await r.handle("/jobs/done", {"id": body["job"]["id"], "text": "x"})
        expect("/jobs/done is for Mac jobs only", code, 400)
        code, body2 = await r.handle("/jobs/bogus", {})
        expect("/jobs/<unknown> is a 404", code, 404)

        # ---------- the real command lines (built, never run)
        rec = r.get("j1")
        argv = r._pi_argv(rec)
        expect_true("the Pi job runs claude headless in stream-json",
                    argv[:2] == ["claude", "-p"] and argv[argv.index("--input-format") + 1] == "stream-json"
                    and argv[argv.index("--output-format") + 1] == "stream-json" and "--verbose" in argv
                    and argv[argv.index("--permission-mode") + 1] == "bypassPermissions"
                    and argv[argv.index("--setting-sources") + 1] == ""
                    and argv[argv.index("--model") + 1] == JOB_MODEL, argv)
        settings = json.loads(Path(argv[argv.index("--settings") + 1]).read_text())
        hook_cmd = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        expect_true("with action_gate in front of its commands",
                    settings["hooks"]["PreToolUse"][0]["matcher"] == "Bash" and hook_cmd.endswith("action_gate.py hook"),
                    hook_cmd)
        prompt = r._pi_prompt(r._find("j1"))
        expect_true("its prompt has the news command and the spoken ending",
                    "jobs.py news j1" in prompt and "plain sentences" in prompt, prompt[:300])
        expect("the voice hook entry matches every tool", voice_hook()["matcher"], "*")
        await r.close()

        # ---------- Mac jobs, with a fake helper and a fake relay
        reports.clear()
        d2 = tmp / "mac"
        rm = JobRunner(d2, report, here=HERE, batch=0.2, commands=commands)
        code, body = await rm.handle("/jobs/start", {"task": "NOFOLDER fix it", "where": "mac", "folder": "~/nope",
                                                     "wait": "5"})
        expect("a Mac folder that isn't there comes back to the caller",
               (code, body["ok"], "no folder" in body.get("error", "")), (200, False, True))
        await asyncio.sleep(0.4)
        expect("and is not said again later", [i for b in reports for i in b], [])
        code, body = await rm.handle("/jobs/start", {"task": "fix the menu", "where": "mac",
                                                     "folder": "~/Development/site", "wait": "5"})
        mj = body["job"]["id"]
        expect("a Mac job the desk takes is running", (body["ok"], body["job"]["status"]), (True, "running"))
        await until(lambda: rm.get(mj)["how"] == "desk")
        expect("its folder is the Mac's", rm.get(mj)["folder"], "/Users/owner/Development/site")
        rm.change(mj, "make it blue")
        await until(lambda: relay_log.exists(), 5)
        sent = [json.loads(x) for x in relay_log.read_text().splitlines()]
        expect_true("a change to a desk job goes through relay.py send",
                    sent and sent[0][0] == "send" and "make it blue" in sent[0][1] and mj in sent[0][1], sent)
        code, body = await rm.handle("/jobs/done", {"id": mj, "text": "The menu is fixed and live."})
        expect("the desk's answer lands through /jobs/done", (code, rm.get(mj)["status"]), (200, "done"))
        code, body = await rm.handle("/jobs/done", {"id": mj, "text": "again"})
        expect("a second answer isn't taken", code, 400)
        await until(lambda: any(i["id"] == mj for b in reports for i in b), 5)
        said = [(i["kind"], i["text"]) for b in reports for i in b if i["id"] == mj]
        expect("and is said once, by the job list", said, [("done", "The menu is fixed and live.")])
        code, body = await rm.handle("/jobs/start", {"task": "HEADLESS SLEEP=0.2 update the copy", "where": "mac",
                                                     "folder": "~/Development/site"})
        hj = body["job"]["id"]
        await until(lambda: rm.get(hj)["status"] != "running", 10)
        expect("with the desk closed it runs headless and its result comes back",
               (rm.get(hj)["how"], rm.get(hj)["status"], rm.get(hj)["result"]), ("headless", "done", "I finished the job."))
        # a desk job, then a restart: still the desk's, and its answer is still taken
        code, body = await rm.handle("/jobs/start", {"task": "write the proposal", "where": "mac",
                                                     "folder": "~/Development/site", "wait": "5"})
        dj = body["job"]["id"]
        await until(lambda: rm.get(dj)["how"] == "desk")
        await rm.close(flush=False)

        # ---------- persistence and restart recovery
        reports.clear()
        d3 = tmp / "restart"
        ra = JobRunner(d3, report, max_jobs=1, here=HERE, batch=0.2, commands=commands)
        long = ra.start("SLEEP=60 the long one", folder=str(work), label="running the long one")
        waiting = ra.start("SLEEP=0.1 the next one", folder=str(work))
        await until(lambda: ra.live.get(ra._find(long["id"])["n"]) and ra.live[ra._find(long["id"])["n"]].proc)
        expect("with one slot the second waits", ra.get(waiting["id"])["status"], "queued")
        await ra.close(flush=False)          # the server goes down with both on the list
        rb = JobRunner(d3, report, max_jobs=1, here=HERE, batch=0.2, commands=commands)
        g = rb.get(long["id"])
        expect("a job left running is picked back up on restart", (g["status"], g["cut"], g["resumes"]),
               ("running", "the server restarted while it ran", 1))
        await until(lambda: rb.get(waiting["id"])["status"] == "done", 10)
        expect("and finishes on its own session", (rb.get(long["id"])["status"], rb.get(long["id"])["result"]),
               ("done", "I finished the job."))
        expect("a job left waiting starts after the restart", rb.get(waiting["id"])["status"], "done")
        await until(lambda: any(i["id"] == long["id"] for b in reports for i in b), 5)
        await asyncio.sleep(0.4)
        cut = [i for b in reports for i in b if i["id"] == long["id"]]
        expect("and only its end is said, once", [(i["kind"], i["text"]) for i in cut],
               [("done", "I finished the job.")])
        await rb.close()
        reports.clear()
        rc = JobRunner(d3, report, max_jobs=1, here=HERE, batch=0.2, commands=commands)
        await asyncio.sleep(0.5)
        expect("a second restart says nothing again", [i for b in reports for i in b], [])
        expect("the list survives restarts", sorted(j["id"] for j in rc.status()), ["j1", "j2"])
        await rc.close()
        rd = JobRunner(d2, report, here=HERE, batch=0.2, commands=commands)
        expect("a desk job is still the desk's after a restart", rd.get(dj)["status"], "running")
        code, _ = await rd.handle("/jobs/done", {"id": dj, "text": "The proposal is in your drafts."})
        await until(lambda: any(i["id"] == dj for b in reports for i in b), 5)
        expect("and its answer is taken when it comes", (code, rd.get(dj)["status"]), (200, "done"))
        await rd.close()

    try:
        asyncio.run(run())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("selftest:", "passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


def main(argv: list) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "hook":
        return hook()
    if cmd == "selftest":
        logging.basicConfig(level=logging.WARNING)
        return selftest()
    if cmd == "_mac" and len(argv) > 2:
        mac_helper(json.loads(argv[2]))
        return 0
    if cmd == "_mac_tell" and len(argv) > 2:
        mac_tell(json.loads(argv[2]))
        return 0
    if cmd in ("start", "list", "pickup", "resume", "stop", "change", "news", "done", "failed"):
        return cli(argv[1:])
    print(__doc__)
    return 0 if cmd in ("", "-h", "--help", "help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
