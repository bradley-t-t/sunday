"""Every device's chats with Sunday, kept here on the Core. Each call runs the chat engine
(popup/services/chats/ChatCommandService.js). What the iPhone is told is written here, by the engine. What
the Mac or the PC is told is written there (ChatHostService.js), which hands over each thing that happens.
Either way the reply is kept here as those lines, so it goes on with nobody following it, and any device
picks it up where it stands. What is said is never logged."""
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from utils.cars.CarUtility import HERE, HOME, STATE, log

ENGINE = "popup/services/chats/ChatCommandService.js"     # deploy-phone.sh puts popup/'s part inside ~/sunday-phone
DATA = STATE / "chat"
QUICK_S = 20            # list, open and delete read files only
KEEP_S = 600            # a finished reply stays this long for a phone that lost the stream
GONE_S = 90             # a reply from a computer that has said nothing this long has been cut off
FILE_MAX = 25_000_000   # the largest file sent to the phone
PING_S = 12             # a silent stream says it is still there this often
# The service holds the truck's login in its environment, which is none of the engine's business.
PASSED = ("HOME", "USER", "LOGNAME", "PATH", "LANG")

replies: dict = {}      # reply id -> {"lines", "cond", "proc", "chat", "over", "told", "seen"}; "proc" is None
                        # for one written on another computer, "told" what it is to do and "seen" its last word
lock = threading.Lock()
listing = {"moves": 0, "at": -1, "said": {}}     # the engine's list, kept until a chat changes


class Busy(ValueError):
    """The chat is being answered, maybe from another device."""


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


def moved():
    """A chat changed, so the list is read again."""
    with lock:
        listing["moves"] += 1


def add(reply, *events, over=False):
    """Keep what happened in a reply, and tell whoever follows it."""
    with reply["cond"]:
        if not reply["over"]:
            reply["lines"].extend(events)
            reply["over"] = over
        reply["cond"].notify_all()


def new_reply(reply_id, chat_id, proc=None):
    reply = {"lines": [], "cond": threading.Condition(), "proc": proc, "chat": chat_id, "over": False,
             "told": "", "seen": time.time()}
    with lock:
        replies[reply_id] = reply
    return reply


def let_go(reply_id):
    """Forget a finished reply, a while from now."""
    def forget():
        with lock:
            replies.pop(reply_id, None)
    timer = threading.Timer(KEEP_S, forget)
    timer.daemon = True
    timer.start()


def give_up():
    """End the replies whose computer went quiet, keeping what they had said. One that comes back (a Mac
    that slept) still hands its whole answer over."""
    with lock:
        gone = [(k, r) for k, r in replies.items()
                if r["proc"] is None and not r["over"] and time.time() - r["seen"] > GONE_S]
    for reply_id, r in gone:
        said = {"token": [], "step": [], "file": []}
        for e in r["lines"]:
            if e.get("type") == "answer":
                said["token"] = [e["text"]]     # in place of the words before it
            elif e.get("type") in said:
                said[e["type"]].append(e["text"])
        add(r, {"type": "error", "why": "unreachable"}, over=True)
        ask("finish", {"id": r["chat"], "reply": reply_id, "trouble": "unreachable",
                       "answer": {"text": "".join(said["token"]), "steps": said["step"], "files": said["file"]}})
        moved()
        let_go(reply_id)


def writing():
    """The replies being written: chat id -> reply id."""
    give_up()
    with lock:
        return {r["chat"]: k for k, r in replies.items() if r["chat"] and not r["over"]}


def list_chats():
    """The chats, newest first, each with whether a reply is being written in it, and the models."""
    now = writing()
    with lock:
        moves, said = listing["moves"], listing["said"] if listing["at"] == listing["moves"] else None
    if said is None:
        said = ask("list", {})
        with lock:
            listing.update(at=moves, said=said)
    return {**said, "chats": [{**chat, "writing": chat["id"] in now} for chat in said["chats"]]}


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
        if r["proc"] and not r["over"]:
            r["proc"].terminate()
            r["proc"].wait(timeout=QUICK_S)
        add(r, over=True)
    ask("delete", {"id": chat_id})
    with lock:
        for k in its:
            replies.pop(k, None)     # a computer still writing in it hears that on its next word
    moved()
    return list_chats()


def begin(body):
    """Take a message a computer answers itself: {"reply", "id", "text", "model", "private",
    "place"}. Returns the chat as it was before it. The computer names the reply, so a call sent twice starts one."""
    reply_id, chat_id = str(body["reply"]), str(body.get("id") or "")
    with lock:
        known = replies.get(reply_id)
    if known is None:
        if chat_id and chat_id in writing():
            raise Busy("the chat is being answered")
        chat = ask("begin", body)["chat"]
        known = new_reply(reply_id, chat["id"])
        known["before"] = chat
        moved()
    return {"chat": known["before"]}


def push(body):
    """Take what happened in a computer's reply: {"reply", "id", "from", "events"}, the events numbered on
    from "from". Returns how many the Core has, and what the computer is to do."""
    with lock:
        reply = replies.get(str(body["reply"]))
    if reply is None:
        # Deleted, or the gateway started again since and is sent the reply from its start.
        if not ask("open", {"id": str(body["id"])}).get("chat"):
            return {"have": 0, "told": "delete"}
        reply = new_reply(str(body["reply"]), str(body["id"]))
    reply["seen"] = time.time()
    have = len(reply["lines"])
    if body["from"] == have and body["events"]:
        add(reply, *body["events"])
        have = len(reply["lines"])
    return {"have": have, "told": reply["told"]}


def finish(body):
    """Take a computer's whole answer, and end its reply. False when its chat was deleted."""
    if not ask("finish", body)["found"]:
        return False
    with lock:
        reply = replies.get(str(body["reply"]))
    if reply and not reply["over"]:
        rest = body["events"] if body["from"] == len(reply["lines"]) else []
        why = body.get("trouble")
        add(reply, *rest, {"type": "error", "why": why} if why else {"type": "done"}, over=True)
        let_go(str(body["reply"]))
    moved()
    return True


def take(body):
    """Take in a whole chat from a computer that kept its own."""
    found = ask("import", body)["found"]
    moved()
    return {"ok": found}


def read_file(chat_id, name):
    """The bytes of a file that chat wrote on the Core, or None for any other file."""
    chat = ask("open", {"id": chat_id}).get("chat") or {}
    if not any(name in (line.get("files") or []) and line.get("place", "core") == "core" for line in chat.get("lines") or []):
        return None
    path = Path(name)
    if not path.is_file() or path.stat().st_size > FILE_MAX:
        return None
    return path.read_bytes()


def send(body, what="reply"):
    """Start a reply and return its id. body is the message: {"id", "text", "model", "private"}.
    With what="wake" it only gets body's model ready, and says so the same way."""
    private, chat_id = bool(body.get("private")), str(body.get("id") or "")
    if chat_id and chat_id in writing():
        raise Busy("the chat is being answered")
    DATA.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(**engine(what), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    reply_id = uuid.uuid4().hex
    reply = new_reply(reply_id, chat_id, proc)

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
                moved()
            add(reply, event)
        code = proc.wait()
        if last not in ("done", "error"):
            log("chat: the engine stopped with exit %d before its reply was over" % code)
            add(reply, {"type": "error", "why": "failed"})
        moved()
        add(reply, over=True)
        let_go(reply_id)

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
        if reply["proc"]:
            reply["proc"].terminate()
        else:
            reply["told"] = "stop"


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
                give_up()
                yield None
    return lines()
