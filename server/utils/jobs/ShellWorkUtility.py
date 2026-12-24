"""What real work a shell command does, in a few words: a commit, an install, a deploy, a write outside scratch
space. JobHookService.py asks on every tool call, so this imports only the standard library."""

import os
import re
import shlex
from pathlib import Path

# Paths a spoken turn may write, move or delete under: scratch space only.
_SCRATCH = ("/tmp", "/private/tmp", "/var/tmp", "/dev/null", "/dev/stdout", "/dev/stderr", "/dev/fd",
            "/dev/tty", "/proc/self/fd")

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


def _outside(path: str, cwd: str, roots: list) -> bool:
    """Whether a written path lands outside scratch space. An unknowable path (a shell variable other
    than HOME or TMPDIR) counts as inside: the hook refuses only what it is sure of."""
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


# Each returns the real work a command family does, in a few words, or None. Args: name, arguments,
# where it runs, writable paths, and nesting depth (ssh, bash -c).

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
