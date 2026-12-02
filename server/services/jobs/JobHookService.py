"""The hook that keeps spoken turns short: it runs before each tool call of the voice sessions
and refuses real work, and in a job session refuses a change to the running copy. JobService.py's
docstring says what it refuses and why. It imports only the standard library, ServerConstants.py, FileUtility.py and EnvironmentUtility.py.
JobService.py imports this; it imports nothing from JobService.py."""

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


# What each family of commands does that is real work, in a few words, or None. All take the
# command's name and arguments, where it runs, the paths it may write under, and how many
# commands deep (ssh, bash -c) it is.

def _git_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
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


def _gh_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    p = _plain(args)
    if tuple(p[:2]) in _GH_WORK:
        return "gh " + " ".join(p[:2])
    return None


def _package_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    p = _plain(args)
    if cmd == "uv" and p[:1] == ["pip"]:
        p = p[1:]
    if p and p[0] in _PKG_WORK:
        return f"{cmd} {p[0]}"
    if cmd in ("npm", "pnpm", "yarn", "bun") and len(p) > 1 and p[0] == "run" and _DEPLOY_NAME.search(p[1]):
        return "a deploy or release"
    return None


def _vercel_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if not _plain(args) or "--prod" in args or _plain(args)[:1] in (["deploy"], ["promote"]):
        return "a deploy"
    return None


def _deploy_tool_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if (cmd, (_plain(args) or [""])[0]) in _DEPLOY_TOOLS:
        return "a deploy or release"
    return None


def _service_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if set(_plain(args)) & (_SERVICE_WORK | {"kickstart", "load", "unload", "bootout"}):
        return "restarting a service"
    return None


def _sed_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if any(a == "-i" or a.startswith("-i") or a.startswith("--in-place") for a in args):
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


def _perl_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if any(re.match(r"^-[a-zA-Z]*i", a) for a in args):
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


def _delete_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if any(_outside(p, cwd, roots) for p in _plain(args)):
        return "deleting files"
    return None


def _move_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if any(_outside(p, cwd, roots) for p in _plain(args)):
        return "moving files"
    return None


def _copy_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    p = _plain(args)
    t = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-t", "--target-directory")), None)
    dest = t or (p[-1] if len(p) > 1 else "")
    if dest and _outside(_remote_path(dest), cwd if ":" not in dest else "~", roots):
        return "copying files into place"
    return None


def _write_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if any(_outside(p, cwd, roots) for p in _plain(args)):
        return "writing a file"
    return None


def _dd_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    out = next((a[3:] for a in args if a.startswith("of=")), "")
    return "writing a file" if out and _outside(out, cwd, roots) else None


def _find_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if any(a in ("-delete", "-exec", "-execdir", "-ok") for a in args):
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


def _ssh_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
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


def _shell_work(cmd: str, args: list, cwd: str, roots: list, depth: int):
    if cmd == "eval":
        return classify(" ".join(args), cwd, roots, depth + 1)
    for k, a in enumerate(args):
        if a.startswith("-") and not a.startswith("--") and "c" in a[1:] and k + 1 < len(args):
            return classify(args[k + 1], cwd, roots, depth + 1)
    return None


_COMMANDS = (
    ({"git"}, _git_work),
    ({"gh"}, _gh_work),
    (_PKG, _package_work),
    ({"vercel"}, _vercel_work),
    ({tool for tool, _ in _DEPLOY_TOOLS}, _deploy_tool_work),
    ({"systemctl", "service", "launchctl"}, _service_work),
    ({"sed", "gsed"}, _sed_work),
    ({"perl"}, _perl_work),
    ({"rm", "rmdir", "unlink", "trash", "shred", "srm"}, _delete_work),
    ({"mv"}, _move_work),
    ({"cp", "ln", "install", "rsync", "scp", "ditto"}, _copy_work),
    ({"tee", "truncate"}, _write_work),
    ({"dd"}, _dd_work),
    ({"find"}, _find_work),
    ({"ssh", "mosh"}, _ssh_work),
    (_SHELLS | {"eval"}, _shell_work),
)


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
    if cmd == "RelayService.py" and args[:1] == ["new"]:
        return "RelayService.py new"
    if cmd == "JobService.py":
        return None
    if _DEPLOY_NAME.search(cmd) and cmd not in ("npm", "gh") and not cmd.endswith(".md"):
        return "a deploy or release"
    for names, work in _COMMANDS:
        if cmd in names:
            return work(cmd, args, cwd, roots, depth)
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
    """Whether a shell command does nothing but run JobService.py (with a cd or an echo around it)."""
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
        if cmd == "JobService.py":
            saw = True
        elif cmd not in ("cd", "echo", "true", ":", "wait", "printf"):
            return False
    return saw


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
            f"and the next release overwrites it, so a change made there is lost. Make the change in a clone of the "
            f"project's repository instead (for Sunday: `git clone https://github.com/bradley-t-t/Sunday "
            f"~/work/<branch> && cd ~/work/<branch> && git checkout -b <branch> origin/develop`), land it through a pull request into develop, release develop into main, "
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
        _hook_failed()        # fail open: a broken hook must never stand between him and an answer
    return 0


def voice_hook(python: str = sys.executable) -> dict:
    """The PreToolUse entry the voice sessions' settings add beside action_gate's. It runs the
    hook as an import, so Python keeps JobService.py compiled in __pycache__ rather than compiling
    all of it on every tool call (about 50 ms on the Pi)."""
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); from services.jobs import JobService as jobs"
    return {"matcher": "*", "hooks": [{"type": "command", "timeout": 10,
                                       "command": f"SUNDAY_JOBS_HOOK=1 {shlex.quote(python)} -c {shlex.quote(code)}"}]}
