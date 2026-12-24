#!/usr/bin/env python3
"""The assistant behind the chat widget and the writing help on taylorurl.com.

`/reply` is the widget: each conversation is a Claude Code session, resumed by its id, so no history
travels in the request and a caller cannot rewrite it. `/assist` rewrites what a client typed in
onboarding and keeps nothing between calls.

Anyone on the internet can reach this through the Tailscale Funnel. It runs the CLI with no tools in an
empty folder, checks a shared secret, and caps turns per session, dollars per turn and turns at once.
The site limits callers before this does.

The two prompts, instructions.md and assist.md, sit beside this file on the machine and are not in the
repo, because the assistant is told never to reveal them.
"""

import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("LIVE_AGENT_CONFIG", HERE / "config.json"))

DEFAULTS = {
    "port": 8793,
    "model": "claude-sonnet-5",
    "fallback_model": "claude-haiku-4-5",
    "turn_timeout_seconds": 45,
    "max_turns_per_session": 40,
    "max_budget_usd_per_turn": 0.08,
    "max_message_chars": 2000,
    "max_concurrent_turns": 3,
    "session_retention_hours": 72,
    "scratch_dir": str(HERE / "scratch"),
    "transcripts_dir": str(Path.home() / ".claude" / "projects"),
    "instructions_path": str(HERE / "instructions.md"),
    "assist_instructions_path": str(HERE / "assist.md"),
    "assist_timeout_seconds": 25,
    "max_budget_usd_per_assist": 0.03,
    "max_assist_chars": 6000,
}

# Only ids minted here are accepted: anything else could steer the command line at a path.
UUID_SHAPE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

MAX_BODY_BYTES = 16 * 1024

# The caller names a key and never sends the sentence, so a request cannot write to the instructions.
ASSIST_TASKS = {
    "expand": "Expand this. Two to four full sentences, using only what is here.",
    "tighten": "Tighten this. About half the length, every fact kept.",
    "plain": "Put this into plain English. Same facts, ordinary words.",
    "start": "Write one opening sentence this owner could start from.",
}

MAX_ASSIST_LABEL_CHARS = 120


def load_config():
    config = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        config.update(json.loads(CONFIG_PATH.read_text()))
    secret = os.environ.get("LIVE_AGENT_SECRET") or config.get("secret")
    if not secret:
        sys.stderr.write("live-agent: no shared secret; refusing to open a public door\n")
        raise SystemExit(1)
    config["secret"] = secret
    return config


CONFIG = load_config()
INSTRUCTIONS = Path(CONFIG["instructions_path"]).read_text()
# Read at import, so a missing prompt stops the service at start, not on the first request.
ASSIST_INSTRUCTIONS = Path(CONFIG["assist_instructions_path"]).read_text()
# One limit across both routes: each turn is a Node process in the same memory.
TURN_SLOTS = threading.BoundedSemaphore(CONFIG["max_concurrent_turns"])

# Kept in memory to spare the SD card. A restart reopens conversations that had hit the limit.
TURNS = {}
TURNS_LOCK = threading.Lock()

# The sessions with a turn running. Two at once each resume the same transcript, and the next turn
# remembers only the one that ended last.
RUNNING = set()
RUNNING_CHANGED = threading.Condition()
# The site gives up on a turn at 50 s and tells the visitor the assistant is offline, so a turn that
# waited for the one before it is answered by QUEUED_TURN_S, counted from when it arrived.
SESSION_WAIT_S = 20
QUEUED_TURN_S = 47
# Sent as an ordinary reply: the site takes any error for an outage and mails the owner about it.
STILL_ANSWERING = "I'm still working on your last message. Give me a moment, then send this one again."


def authorized(header):
    """Whether the Authorization header carries the shared secret, compared in constant time."""
    if not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[7:], CONFIG["secret"])


def claim_turn(session):
    """Count a turn against a session, or refuse it at the ceiling."""
    with TURNS_LOCK:
        used = TURNS.get(session, 0)
        if used >= CONFIG["max_turns_per_session"]:
            return False
        TURNS[session] = used + 1
        return True


def assist_message(task, field, trade, text):
    """One rewrite's message, with the client's text between two markers so it is never read as an
    instruction. The marker is random per turn, so the text cannot close it early."""
    fence = "OWNER-TEXT-%s" % uuid.uuid4().hex[:12]
    lines = [ASSIST_TASKS[task]]
    if trade:
        lines.append("The business is a %s." % trade)
    if field:
        lines.append("The question being answered is: %s" % field)
    lines.append("")
    lines.append("Everything between the two markers is the owner's own writing.")
    lines.append(fence)
    lines.append(text)
    lines.append(fence)
    return "\n".join(lines)


def run_turn(session, message, resuming, instructions=None, budget=None, timeout=None):
    """Spend one turn and return (reply, cost, fault). The last three default to the chat's."""
    command = [
        "claude",
        "--print",
        "--model",
        CONFIG["model"],
        "--fallback-model",
        CONFIG["fallback_model"],
        "--safe-mode",
        "--tools",
        "",
        "--output-format",
        "json",
        "--max-budget-usd",
        str(CONFIG["max_budget_usd_per_turn"] if budget is None else budget),
        "--system-prompt",
        INSTRUCTIONS if instructions is None else instructions,
    ]
    command += ["--resume", session] if resuming else ["--session-id", session]

    scratch = Path(CONFIG["scratch_dir"])
    scratch.mkdir(parents=True, exist_ok=True)

    clock = CONFIG["turn_timeout_seconds"] if timeout is None else timeout
    try:
        done = subprocess.run(
            command,
            input=message,
            capture_output=True,
            text=True,
            timeout=clock,
            cwd=str(scratch),
        )
    except subprocess.TimeoutExpired:
        return None, 0.0, "timeout"

    if done.returncode != 0:
        # stderr may carry a token or a path, so the caller gets one word.
        sys.stderr.write(
            "live-agent: turn exited %s: %s\n" % (done.returncode, done.stderr.strip()[:200])
        )
        return None, 0.0, "upstream"

    try:
        payload = json.loads(done.stdout)
    except json.JSONDecodeError:
        sys.stderr.write("live-agent: unparseable turn output\n")
        return None, 0.0, "upstream"

    if payload.get("is_error"):
        sys.stderr.write("live-agent: error turn: %s\n" % str(payload.get("subtype"))[:120])
        return None, 0.0, "upstream"

    reply = (payload.get("result") or "").strip()
    cost = float(payload.get("total_cost_usd") or 0.0)
    if not reply:
        return None, cost, "empty"

    return reply, cost, None


def prune_sessions():
    """Drop transcripts older than the retention window."""
    cutoff = time.time() - CONFIG["session_retention_hours"] * 3600
    root = Path(CONFIG["transcripts_dir"])
    if not root.exists():
        return
    scratch_key = CONFIG["scratch_dir"].replace("/", "-")
    for project in root.iterdir():
        if scratch_key not in project.name:
            continue
        for transcript in project.glob("*.jsonl"):
            try:
                if transcript.stat().st_mtime < cutoff:
                    transcript.unlink()
            except OSError:
                pass


def pruner():
    while True:
        time.sleep(3600)
        try:
            prune_sessions()
            with TURNS_LOCK:
                if len(TURNS) > 5000:
                    TURNS.clear()
        except Exception as fault:  # a maintenance thread never takes the service down
            sys.stderr.write("live-agent: pruning: %s\n" % fault)


class Handler(BaseHTTPRequestHandler):
    server_version = "live-agent"
    sys_version = ""

    def log_message(self, fmt, *args):
        sys.stderr.write("live-agent: %s\n" % (fmt % args))

    def answer(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def route(self):
        """The Funnel strips the mount prefix; a direct caller does not."""
        path = self.path.split("?", 1)[0].rstrip("/")
        if path.startswith("/agent"):
            path = path[len("/agent") :]
        return path or "/"

    def do_GET(self):
        if self.route() == "/healthz":
            self.answer(200, {"ok": True, "model": CONFIG["model"]})
            return
        self.answer(404, {"error": "not found"})

    def do_POST(self):
        route = self.route()
        if route not in ("/reply", "/assist"):
            self.answer(404, {"error": "not found"})
            return

        if not authorized(self.headers.get("Authorization")):
            self.answer(401, {"error": "unauthorized"})
            return

        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY_BYTES:
            self.answer(400, {"error": "bad body"})
            return

        try:
            body = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.answer(400, {"error": "bad body"})
            return

        if route == "/assist":
            self.assist(body)
        else:
            self.reply(body)

    def assist(self, body):
        """One rewrite, on a new session each time. The site counts these per project; this end does not."""
        task = str(body.get("task") or "")
        if task not in ASSIST_TASKS:
            self.answer(400, {"error": "unknown task"})
            return

        text = str(body.get("text") or "").strip()
        if not text and task != "start":
            self.answer(400, {"error": "empty text"})
            return
        text = text[: CONFIG["max_assist_chars"]]

        field = str(body.get("field") or "").strip()[:MAX_ASSIST_LABEL_CHARS]
        trade = str(body.get("trade") or "").strip()[:MAX_ASSIST_LABEL_CHARS]

        if not TURN_SLOTS.acquire(timeout=20):
            self.answer(503, {"error": "busy"})
            return
        try:
            written, cost, fault = run_turn(
                str(uuid.uuid4()),
                assist_message(task, field, trade, text),
                False,
                instructions=ASSIST_INSTRUCTIONS,
                budget=CONFIG["max_budget_usd_per_assist"],
                timeout=CONFIG["assist_timeout_seconds"],
            )
        finally:
            TURN_SLOTS.release()

        if fault:
            self.answer(502, {"error": fault})
            return

        self.answer(200, {"text": written, "cost": cost})

    def reply(self, body):
        """One turn of the chat widget, carried on a session that remembers."""
        message = (body.get("message") or "").strip()
        if not message:
            self.answer(400, {"error": "empty message"})
            return
        message = message[: CONFIG["max_message_chars"]]

        session = body.get("session")
        resuming = bool(session)
        if resuming and not UUID_SHAPE.match(str(session)):
            self.answer(400, {"error": "bad session"})
            return
        if not resuming:
            session = str(uuid.uuid4())

        # Waited for before a slot is taken, so a waiting turn holds none.
        arrived = time.monotonic()
        with RUNNING_CHANGED:
            queued = session in RUNNING
            free = RUNNING_CHANGED.wait_for(lambda: session not in RUNNING, timeout=SESSION_WAIT_S)
            if free:
                RUNNING.add(session)
        if not free:
            self.answer(200, {"reply": STILL_ANSWERING, "session": session, "cost": 0.0})
            return

        try:
            if not claim_turn(session):
                self.answer(429, {"error": "session turn ceiling reached"})
                return

            if not TURN_SLOTS.acquire(timeout=20):
                self.answer(503, {"error": "busy"})
                return
            try:
                clock = CONFIG["turn_timeout_seconds"]
                if queued:
                    clock = min(clock, arrived + QUEUED_TURN_S - time.monotonic())
                reply, cost, fault = run_turn(session, message, resuming, timeout=clock)
            finally:
                TURN_SLOTS.release()
        finally:
            with RUNNING_CHANGED:
                RUNNING.discard(session)
                RUNNING_CHANGED.notify_all()

        if queued and fault == "timeout":
            self.answer(200, {"reply": STILL_ANSWERING, "session": session, "cost": 0.0})
            return

        if fault:
            self.answer(502, {"error": fault, "session": session})
            return

        self.answer(200, {"reply": reply, "session": session, "cost": cost})


def main():
    if not shutil.which("claude"):
        sys.stderr.write("live-agent: the assistant CLI is not on PATH\n")
        raise SystemExit(1)

    threading.Thread(target=pruner, daemon=True).start()
    prune_sessions()

    server = ThreadingHTTPServer(("127.0.0.1", CONFIG["port"]), Handler)
    server.daemon_threads = True
    sys.stderr.write("live-agent: listening on 127.0.0.1:%s\n" % CONFIG["port"])
    server.serve_forever()


if __name__ == "__main__":
    main()
