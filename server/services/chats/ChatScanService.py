
import json, os, re, subprocess, sys, time
from pathlib import Path
MODE = globals().get("MODE", "live")
H = Path.home()
REG = H / ".claude" / "sessions"
PROJ = H / ".claude" / "projects"
import tempfile
TEMP = {tempfile.gettempdir(), "/tmp/", "/private/tmp/", "/private/var/folders/", "/var/folders/",
        os.path.join(os.environ.get("LOCALAPPDATA", "~"), "Temp")}
DAY = 24 * 3600 * 1000
IDLE_FOR = DAY            # an open app chat between turns counts as live this long
HISTORY_FOR = 30 * DAY    # and the history goes back this far
NOW = int(time.time() * 1000)

def alive():
    try:
        if sys.platform.startswith("linux"):
            return {int(p) for p in os.listdir("/proc") if p.isdigit()}
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            n = 4096
            while True:
                arr = (wintypes.DWORD * n)()
                got = wintypes.DWORD()
                if not ctypes.windll.kernel32.K32EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(got)):
                    return set()
                k = got.value // ctypes.sizeof(wintypes.DWORD)
                if k < n:
                    return set(arr[:k])
                n *= 2
        out = subprocess.run(["ps", "-axo", "pid="], capture_output=True, text=True, timeout=5).stdout
        return {int(x) for x in out.split() if x.isdigit()}
    except Exception:
        return set()

def app_dirs():
    if sys.platform == "darwin":
        return [H / "Library" / "Application Support" / "Claude" / "claude-code-sessions"]
    if os.name == "nt":
        out = []
        if os.environ.get("APPDATA"):
            out.append(Path(os.environ["APPDATA"]) / "Claude" / "claude-code-sessions")
        if os.environ.get("LOCALAPPDATA"):
            local = Path(os.environ["LOCALAPPDATA"])
            for p in (local / "Packages").glob("Claude_*"):
                out.append(p / "LocalCache" / "Roaming" / "Claude" / "claude-code-sessions")
            # The Store build keeps its data beside the package, in Claude-Data\claude_<id>.
            for p in (local / "Claude-Data").glob("[Cc]laude_*"):
                out.append(p / "claude-code-sessions")
        return out
    return [H / ".config" / "Claude" / "claude-code-sessions"]

def app_records(within):
    # The Claude app's record of each Code tab session touched within `within` ms, by its own id.
    out = {}
    for d in app_dirs():
        for f in d.glob("*/*/*.json"):
            try:
                if NOW - f.stat().st_mtime * 1000 > within:
                    continue
                a = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(a, dict) and a.get("sessionId"):
                out[a["sessionId"]] = a
    return out

def transcript_file(sid):
    for f in PROJ.glob("*/" + sid + ".jsonl"):
        return f
    return None

def tail(f, size=262144):
    try:
        with open(f, "rb") as fh:
            fh.seek(0, 2)
            end = fh.tell()
            fh.seek(max(0, end - size))
            lines = fh.read().decode("utf-8", "replace").splitlines()
        return (lines[1:] if end > size else lines), f.stat().st_mtime
    except OSError:
        return [], 0.0

def transcript(sid):
    f = transcript_file(sid)
    return tail(f) if f else ([], 0.0)

def short(text, n=70):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"

# The Claude app's stand-in for a block it can't draw (a tool call, an artifact, a widget).
NOT_SHOWN = re.compile(r"`{3}\s*This block is not supported on your current device yet\.?\s*`{3}", re.I)

def text_of(content):
    if isinstance(content, str):
        return NOT_SHOWN.sub(" ", content)
    if isinstance(content, list):
        return NOT_SHOWN.sub(" ", " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text"))
    return ""

def doing_of(block):
    # What a tool call is doing, in words for the popup's live line: a command's own description,
    # the file being edited, or the question being asked.
    name = str(block.get("name") or "")
    inp = block.get("input") if isinstance(block.get("input"), dict) else {}
    base = lambda k: os.path.basename(str(inp.get(k) or "").replace("\\", "/"))
    if name == "AskUserQuestion":
        qs = inp.get("questions") if isinstance(inp.get("questions"), list) else []
        q = qs[0].get("question") if qs and isinstance(qs[0], dict) else ""
        return short(q or "Asking you something", 200)
    if name == "ExitPlanMode":
        return "Waiting for you to approve its plan"
    if name in ("Bash", "PowerShell"):
        return short(inp.get("description") or "Running a command", 90)
    if name in ("Agent", "Task"):
        return short(inp.get("description") or "Working with a helper", 90)
    if name in ("Edit", "MultiEdit", "NotebookEdit"):
        return "Editing " + (base("file_path") or base("notebook_path") or "a file")
    if name == "Write":
        return "Writing " + (base("file_path") or "a file")
    if name == "Read":
        return "Reading " + (base("file_path") or "a file")
    if name in ("Grep", "Glob"):
        return "Searching the files"
    if name in ("WebFetch", "WebSearch"):
        return "Looking it up online"
    if name == "Skill":
        return "Running " + str(inp.get("skill") or "a skill").split(":")[-1]
    words = name.split("__")[-1].replace("_", " ").strip()
    return short(words[:1].upper() + words[1:], 90) if words else ""

def records(lines):
    # Each transcript line that parses, skipping any with no type.
    for line in lines:
        if '"type"' not in line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        yield m

def read(lines):
    # What the end of a transcript says: its title, the last thing the user asked and the last
    # thing said back, whether it is stopped on a question to the user, and whether its last turn failed.
    custom = ai = prompt = None
    pending, failed = {}, False
    asked = said = ""
    for m in records(lines):
        t = m.get("type")
        if t == "custom-title":
            custom = m.get("customTitle") or custom
        elif t == "ai-title":
            ai = m.get("aiTitle") or ai
        elif t == "last-prompt":
            prompt = m.get("lastPrompt") or prompt
        elif t in ("user", "assistant") and not m.get("isSidechain"):
            content = (m.get("message") or {}).get("content")
            blocks = content if isinstance(content, list) else []
            words = text_of(content).strip()
            if t == "assistant":
                failed = bool(m.get("isApiErrorMessage"))
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        pending[b.get("id")] = b
                if words and not failed:
                    said = words
            else:
                failed = False
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        pending.pop(b.get("tool_use_id"), None)
                if words and not m.get("isMeta") and not words.startswith("<"):
                    asked = words
    asking = any(b.get("name") in ("AskUserQuestion", "ExitPlanMode") for b in pending.values())
    last = list(pending.values())[-1] if pending else None
    return {"title": custom or ai, "prompt": prompt, "asking": asking, "failed": failed,
            "asked": short(asked or prompt, 280), "said": short(said, 600), "doing": doing_of(last) if last else ""}

def transcript_info(sid):
    lines, mtime = transcript(sid)
    return read(lines), mtime

def in_temp(cwd):
    return any(t and cwd.startswith(t) for t in TEMP)

def project(cwd):
    # The folder a session works in, by its last name; nothing for the home folder or a scratch one.
    cwd = str(cwd or "").rstrip("/\\")
    if not cwd or cwd == str(H).rstrip("/\\") or "scratch" in cwd or in_temp(cwd):
        return ""
    name = os.path.basename(cwd.replace("\\", "/"))
    return "" if name.lower() in ("desktop", "documents", "downloads", "home") else name

def title_of(info, cwd):
    return info["title"] or short(info["prompt"]) or project(cwd) or "Conversation"

def sid_of(a):
    return a.get("cliSessionId") or a.get("sessionId")

def wrap_of(a):
    return a.get("turnWrapUp") if isinstance(a.get("turnWrapUp"), dict) else {}

def turn_failed(a, info):
    return info["failed"] or (a.get("error") and (a.get("errorAt") or 0) >= (a.get("lastTurnEdgeAt") or 0))

def from_app(a, info, mtime, status):
    sid = sid_of(a)
    title = a.get("title") or title_of(info, a.get("originCwd") or a.get("cwd"))
    post = a.get("postTurnSummary") if isinstance(a.get("postTurnSummary"), dict) else {}
    wrap = wrap_of(a)
    last = int(a.get("lastActivityAt") or 0)
    return {"id": sid, "title": short(title, 90), "status": status, "since": int(a.get("lastTurnEdgeAt") or last),
            "at": max(last, int(mtime * 1000)) or int(a.get("createdAt") or 0), "created": int(a.get("createdAt") or 0),
            "summary": short(post.get("status_detail") or wrap.get("description") or "", 300),
            "project": project(a.get("originCwd") or a.get("cwd")), "link": "claude://claude.ai/epitaxy/" + a["sessionId"],
            "turns": int(a.get("completedTurns") or 0), "asked": info["asked"], "said": info["said"],
            "doing": info.get("doing", "")}

def app_status(a, info):
    wrap = wrap_of(a)
    if a.get("isArchived"):
        return "closed"
    if info["asking"] or a.get("interruptedAwaitingPerson") or wrap.get("blocked"):
        return "waiting"
    if turn_failed(a, info):
        return "error"
    return "idle"

if MODE == "log":
    # The whole of one conversation, the user's words and what was said back, oldest first.
    f = transcript_file(globals().get("SID", ""))
    msgs = []
    try:
        fh = open(f, encoding="utf-8", errors="replace") if f else []
        for m in records(fh):
            t = m.get("type")
            if t not in ("user", "assistant") or m.get("isSidechain") or m.get("isMeta") or m.get("isApiErrorMessage") or m.get("isCompactSummary"):
                continue
            words = text_of((m.get("message") or {}).get("content")).strip()
            if not words or (t == "user" and words.startswith("<")):
                continue
            who = "you" if t == "user" else "them"
            if msgs and msgs[-1]["who"] == who:
                msgs[-1]["text"] += "\n\n" + words
            else:
                msgs.append({"who": who, "text": words})
    except OSError:
        pass
    msgs = msgs[-300:]
    for m in msgs:
        m["text"] = m["text"][:8000]
    print(json.dumps(msgs))
    raise SystemExit(0)

out = []
seen = set()

if MODE == "live":
    live = alive()
    apps = app_records(IDLE_FOR)
    try:
        names = os.listdir(REG)
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".json") or not name[:-5].isdigit() or int(name[:-5]) not in live:
            continue
        try:
            r = json.loads((REG / name).read_text(encoding="utf-8"))
        except Exception:
            continue
        sid = r.get("sessionId")
        entry = str(r.get("entrypoint") or "")
        if not sid or entry.startswith("sdk") or r.get("kind") not in (None, "interactive"):
            continue
        # A check or helper that a hook starts inherits its session's entrypoint, and runs in a
        # scratch folder: not a chat.
        cwd = str(r.get("cwd") or "")
        if in_temp(cwd):
            continue
        host = r.get("hostSessionId") or ""
        app = apps.get(host)
        if app is None and host:
            app = app_records(10 ** 15).get(host)
        app = app or {}
        if app.get("isArchived") or (entry == "claude-desktop" and not app):
            continue
        info, mtime = transcript_info(sid)
        said = str(r.get("status") or "idle")
        status = "working" if said == "busy" else "idle" if said == "idle" else "waiting"
        wrap = wrap_of(app)
        if info["asking"] or app.get("interruptedAwaitingPerson") or (status == "idle" and wrap.get("blocked")):
            status = "waiting"
        elif status == "idle" and turn_failed(app, info):
            status = "error"
        since = int(r.get("statusUpdatedAt") or r.get("updatedAt") or r.get("startedAt") or 0)
        if app:
            row = from_app(app, info, mtime, status)
            row.update(id=sid, since=since, title=short(r.get("name") or row["title"], 90))
        else:
            title = r.get("name") or title_of(info, cwd)
            row = {"id": sid, "title": short(title, 90), "status": status, "since": since,
                   "at": max(int(r.get("updatedAt") or 0), int(mtime * 1000)) or since, "created": int(r.get("startedAt") or 0),
                   "summary": "", "project": project(cwd), "link": "", "turns": 0, "asked": info["asked"], "said": info["said"],
                   "doing": info.get("doing", "")}
        out.append(row)
        seen.add(sid)
    # A chat open in the Claude app that is between turns may have no process at all: the app
    # starts one when the user next writes. One not archived and active within IDLE_FOR still counts.
    for a in apps.values():
        sid = sid_of(a)
        if a.get("isArchived") or sid in seen or NOW - int(a.get("lastActivityAt") or 0) > IDLE_FOR:
            continue
        seen.add(sid)
        info, mtime = transcript_info(sid)
        out.append(from_app(a, info, mtime, app_status(a, info)))
else:
    # The history: every Code tab session the app holds from the last HISTORY_FOR, archived or
    # not, and every terminal session. What each transcript says is cached by its size and time
    # in ~/.cache/sunday/chat-history.json, so a scan reads only what changed.
    cache_file = H / ".cache" / "sunday" / "chat-history.json"
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    kept = {}

    def stamp_of(f):
        st = f.stat()
        return [int(st.st_mtime), st.st_size], st.st_mtime

    def cached(f, stamp):
        c = cache.get(str(f))
        return dict(c) if isinstance(c, dict) and c.get("stamp") == stamp else {"stamp": stamp}

    def info_in(c, f):
        if "info" not in c:
            c["info"] = read(tail(f)[0])
        return c["info"]

    for a in sorted(app_records(HISTORY_FOR).values(), key=lambda a: -int(a.get("lastActivityAt") or 0))[:250]:
        sid = sid_of(a)
        if sid in seen:
            continue
        seen.add(sid)
        f = transcript_file(sid)
        info, mtime = read([]), 0.0
        if f:
            try:
                stamp, mtime = stamp_of(f)
                c = cached(f, stamp)
                info = info_in(c, f)
                kept[str(f)] = c
            except OSError:
                pass
        out.append(from_app(a, info, mtime, app_status(a, info)))
    # Terminal sessions: a transcript whose first lines say it was started by hand in a terminal.
    for f in PROJ.glob("*/*.jsonl"):
        sid = f.stem
        if sid in seen:
            continue
        try:
            stamp, mtime = stamp_of(f)
        except OSError:
            continue
        if NOW - mtime * 1000 > HISTORY_FOR:
            continue
        c = cached(f, stamp)
        if "entry" not in c:
            entry, cwd = "", ""
            try:
                with open(f, "rb") as fh:
                    for _ in range(60):
                        line = fh.readline()
                        if not line:
                            break
                        try:
                            m = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(m, dict) and m.get("entrypoint"):
                            entry, cwd = str(m["entrypoint"]), str(m.get("cwd") or "")
                            break
            except OSError:
                pass
            c["entry"], c["cwd"] = entry, cwd
        kept[str(f)] = c
        cwd = c.get("cwd") or ""
        if c["entry"] != "cli" or in_temp(cwd):
            continue
        seen.add(sid)
        info = info_in(c, f)
        title = title_of(info, cwd)
        out.append({"id": sid, "title": short(title, 90), "status": "closed", "since": int(mtime * 1000),
                    "at": int(mtime * 1000), "created": 0, "summary": "", "project": project(cwd), "link": "",
                    "turns": 0, "asked": info["asked"], "said": info["said"]})
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(kept), encoding="utf-8")
    except OSError:
        pass
    out.sort(key=lambda r: -(r.get("at") or 0))
    out = out[:250]
print(json.dumps(out))
