"""The iPhone's chats with the local model. Each call runs the desktop chat's own engine
(popup/services/chats/ChatCommandService.js) on the Core. A reply goes on with no phone following it, and
is kept here as the lines the engine printed, so a phone that comes back picks it up where it left off.
What is said is never logged."""
import json
import os
import subprocess
import threading
import uuid
from pathlib import Path

from utils.cars.CarUtility import HERE, HOME, STATE, log

ENGINE = "popup/services/chats/ChatCommandService.js"     # deploy-car.sh puts popup/'s part inside ~/sunday-car
DATA = STATE / "chat"
QUICK_S = 20            # list, open and delete read files only
KEEP_S = 600            # a finished reply stays this long for a phone that lost the stream
FILE_MAX = 25_000_000   # the largest file sent to the phone
PING_S = 12             # a silent stream says it is still there this often
# The service holds the truck's login in its environment, which is none of the engine's business.
PASSED = ("HOME", "USER", "LOGNAME", "PATH", "LANG")

replies: dict = {}      # reply id -> {"lines", "cond", "proc", "chat", "over"}
lock = threading.Lock()


def engine(what):
    """Popen's arguments for one engine command."""
    root = next((r for r in (HERE, HERE.parent) if (r / ENGINE).exists()), HERE)
    env = {k: os.environ[k] for k in PASSED if k in os.environ}
    env.setdefault("HOME", str(HOME))
    return {"args": ["node", str(root / ENGINE), str(DATA), what], "env": env, "text": True, "encoding": "utf-8"}


def ask(what, body):
    """The engine's one-line answer to list, open or delete."""
    p = subprocess.run(**engine(what), input=json.dumps(body), capture_output=True, timeout=QUICK_S)
    if p.returncode:
        raise OSError("the chat engine's %s exited %d: %s" % (what, p.returncode, p.stderr.strip()[-300:]))
    return json.loads(p.stdout.strip().splitlines()[-1])


def writing():
    """The replies being written: chat id -> reply id."""
    with lock:
        return {r["chat"]: k for k, r in replies.items() if r["chat"] and not r["over"]}


def listed(answer):
    """The engine's list of chats, each with whether a reply is being written in it."""
    now = writing()
    for chat in answer["chats"]:
        chat["writing"] = chat["id"] in now
    return answer


def list_chats():
    return listed(ask("list", {}))


def open_chat(chat_id):
    """One chat, and the id of the reply being written in it, "" when there is none. That reply's own
    line is in the chat only once it is over, so it is followed from its start."""
    reply_id = writing().get(chat_id, "")     # before the read: a reply that ends in between is followed, not lost
    return {"chat": ask("open", {"id": chat_id}).get("chat"), "reply": reply_id}


def delete(chat_id):
    """Delete one chat, after ending any reply still being written in it, and return the rest."""
    with lock:
        its = {k: r for k, r in replies.items() if r["chat"] == chat_id}
    for r in its.values():
        if not r["over"]:
            r["proc"].terminate()
            r["proc"].wait(timeout=QUICK_S)
    left = ask("delete", {"id": chat_id})
    with lock:
        for k in its:
            replies.pop(k, None)
    return listed(left)


def read_file(chat_id, name):
    """The bytes of a file that chat wrote, or None for any other file."""
    chat = ask("open", {"id": chat_id}).get("chat") or {}
    if not any(name in (line.get("files") or []) for line in chat.get("lines") or []):
        return None
    path = Path(name)
    if not path.is_file() or path.stat().st_size > FILE_MAX:
        return None
    return path.read_bytes()


def send(body, what="reply"):
    """Start a reply and return its id. body is the message: {"id", "text", "private"}.
    With what="wake" it only gets the model ready, and says so the same way."""
    private = bool(body.get("private"))
    DATA.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(**engine(what), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    reply_id = uuid.uuid4().hex
    reply = {"lines": [], "cond": threading.Condition(), "proc": proc, "chat": str(body.get("id") or ""), "over": False}
    with lock:
        replies[reply_id] = reply

    def forget():
        with lock:
            replies.pop(reply_id, None)

    def add(line):
        with reply["cond"]:
            reply["lines"].append(line)
            reply["cond"].notify_all()

    def read():
        last = ""
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            last = event.get("type")
            if last == "chat":
                reply["chat"] = event.get("id") or ""
            add(event)
        code = proc.wait()
        if last not in ("done", "error"):
            log("chat: the engine stopped with exit %d before its reply was over" % code)
            add({"type": "error", "why": "failed"})
        with reply["cond"]:
            reply["over"] = True
            reply["cond"].notify_all()
        timer = threading.Timer(KEEP_S, forget)
        timer.daemon = True
        timer.start()

    def complaints():
        # The engine's own words are kept out of the log for a private chat.
        said = proc.stderr.read().strip()
        if said and not private:
            log("chat: %s" % said[-300:])

    for work in (read, complaints):
        threading.Thread(target=work, daemon=True).start()
    try:
        proc.stdin.write(json.dumps(body))
        proc.stdin.close()
    except OSError as e:
        log("chat: the engine took no message: %s" % e)
    return reply_id


def stop(reply_id):
    """End a reply early. What it has said so far stays in the chat."""
    with lock:
        reply = replies.get(reply_id)
    if reply and not reply["over"]:
        reply["proc"].terminate()


def follow(reply_id, after):
    """Each (number, line) of a reply past `after` as it comes, and None when nothing came for a
    while. Returns None when there is no such reply."""
    with lock:
        reply = replies.get(reply_id)
    if reply is None:
        return None

    def lines():
        n = after
        while True:
            with reply["cond"]:
                if n >= len(reply["lines"]) and not reply["over"]:
                    reply["cond"].wait(PING_S)
                fresh = reply["lines"][n:]
                over = reply["over"]
            for line in fresh:
                n += 1
                yield n, line
            if over and n >= len(reply["lines"]):
                return
            if not fresh:
                yield None
    return lines()
