"""Every device's chats with Sunday, kept on the Core; what is said is never logged. Each reply is kept as its events,
written here by the engine (ChatCommandService.js) or handed over by the Mac or the PC (ChatHostService.js), so any
device can pick it up."""
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from constants.cars.CarConfig import HERE, HOME, STATE
from services.files.CarFileService import log

ENGINE = "popup/services/chats/ChatCommandService.js"     # deploy-phone.sh puts popup/'s part inside ~/sunday-phone
DATA = STATE / "chat"
QUICK_S = 20            # list, open and delete read files only
KEEP_S = 600            # a finished reply stays this long for a phone that lost the stream ...
PRIVATE_KEEP_S = 30     # ... and a private one this long, in memory only
GONE_S = 90             # a reply from a computer that has said nothing this long has been cut off
FILE_MAX = 25_000_000   # the largest file sent to the phone
PING_S = 12             # a silent stream says it is still there this often
# The service holds the truck's login in its environment, which is none of the engine's business.
PASSED = ("HOME", "USER", "LOGNAME", "PATH", "LANG")

replies: dict = {}      # reply id -> {"lines", "cond", "proc", "chat", "over", "told", "seen", "key"}; "proc" is None
                        # for one written on another computer, "told" what it is to do and "seen" its last word.
                        # "key" is the private chats', held in memory while such a reply is written and nowhere else
lock = threading.Lock()
vault_turn = threading.Lock()     # held while private chats may be moved into their vault
listing = {"moves": 0, "at": -1, "said": {}}     # the engine's list, kept until a chat changes
# Held by whatever changes a chat, since the engine reads a chat whole and saves it whole. Never two at once.
turns = [threading.Lock() for _ in range(32)]


class Busy(ValueError):
    """The chat is being answered, maybe from another device."""


class Locked(ValueError):
    """The private chats are asked for without their key."""


def turn(chat_id):
    """The lock of one chat. Take it before `lock` and a reply's "cond", never inside them, and never call
    give_up() or writing() while holding it: they take other chats' turns."""
    return turns[hash(chat_id) % len(turns)]


def unfinished(chat_id):
    """The replies being written in a chat. Asked inside its turn()."""
    with lock:
        return [r for r in replies.values() if r["chat"] == chat_id and not r["over"]]


def is_held(chat_id):
    """Whether an engine here is writing a reply in the chat. It holds the chat as it was when the reply
    began and saves that at the end, over anything saved in between."""
    return any(r["proc"] for r in unfinished(chat_id))


def engine(what):
    """Popen's arguments for one engine command."""
    root = next((r for r in (HERE, HERE.parent) if (r / ENGINE).exists()), HERE)
    env = {k: os.environ[k] for k in PASSED if k in os.environ}
    env.setdefault("HOME", str(HOME))
    return {"args": ["node", str(root / ENGINE), str(DATA), what], "env": env, "text": True, "encoding": "utf-8",
            "errors": "replace"}     # an engine killed in the middle of a letter still ends its reply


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


def new_reply(reply_id, chat_id, proc=None, key=""):
    reply = {"lines": [], "cond": threading.Condition(), "proc": proc, "chat": chat_id, "over": False,
             "told": "", "seen": time.time(), "key": key}
    with lock:
        replies[reply_id] = reply
    return reply


def let_go(reply_id):
    """Forget a finished reply, a while from now."""
    def forget():
        with lock:
            replies.pop(reply_id, None)
    with lock:
        reply = replies.get(reply_id) or {}
        private, reply["key"] = bool(reply.get("key")), ""
    timer = threading.Timer(PRIVATE_KEEP_S if private else KEEP_S, forget)
    timer.daemon = True
    timer.start()


def give_up():
    """End the replies whose computer went quiet, keeping what they had said. One that comes back (a Mac
    that slept) still hands its whole answer over."""
    with lock:
        gone = [(k, r) for k, r in replies.items()
                if r["proc"] is None and not r["over"] and time.time() - r["seen"] > GONE_S]
    for reply_id, r in gone:
        with turn(r["chat"]):
            if r["over"] or time.time() - r["seen"] <= GONE_S or is_held(r["chat"]):
                continue        # it ended or came back while this waited, or the chat can't be saved yet
            said = {"token": [], "step": [], "file": []}
            for e in r["lines"]:
                if e.get("type") == "answer":
                    said["token"] = [e["text"]]     # in place of the words before it
                elif e.get("type") in said:
                    said[e["type"]].append(e["text"])
            add(r, {"type": "error", "why": "unreachable"}, over=True)
            ask("finish", {"id": r["chat"], "reply": reply_id, "trouble": "unreachable", "key": r["key"],
                           "answer": {"text": "".join(said["token"]), "steps": said["step"], "files": said["file"]}})
            moved()
            let_go(reply_id)


def writing():
    """The replies being written: chat id -> reply id."""
    give_up()
    with lock:
        return {r["chat"]: k for k, r in replies.items() if r["chat"] and not r["over"]}


def list_chats(key=""):
    """The chats, newest first, each with whether a reply is being written in it, the models, and the private
    chats' lock. The private ones are listed only for their key, and that list is never kept."""
    now = writing()
    if key:
        with vault_turn:
            said = ask("list", {"key": key})
        return marked(said, now)
    with lock:
        moves, said = listing["moves"], listing["said"] if listing["at"] == listing["moves"] else None
    if said is None:
        said = ask("list", {})
        with lock:
            listing.update(at=moves, said=said)
    return marked(said, now)


def marked(said, now):
    """The engine's list, with whether each chat is being answered."""
    return {**said, "chats": [{**chat, "writing": chat["id"] in now} for chat in said["chats"]]}


def make_vault(body):
    """Lock the private chats: {"vault", "key"}. False when they have a lock already."""
    with vault_turn:
        made = ask("vault", {"vault": body["vault"], "key": str(body["key"])})["made"]
    moved()
    return made


def open_chat(chat_id, key=""):
    """One chat, and the id of the reply being written in it, "" when there is none. That reply's own
    line is in the chat only once it is over, so it is followed from its start."""
    reply_id = writing().get(chat_id, "")     # before the read: a reply that ends in between is followed, not lost
    return {"chat": ask("open", {"id": chat_id, "key": key}).get("chat"), "reply": reply_id}


def delete(chat_id, key=""):
    """Delete one chat, after ending any reply still being written in it, and return the rest."""
    with turn(chat_id):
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
    return list_chats(key)


def begin(body):
    """Take a message a computer answers itself: {"reply", "id", "text", "model", "private",
    "place"}. Returns the chat as it was before it. The computer names the reply, so a call sent twice starts one."""
    reply_id, chat_id = str(body["reply"]), str(body.get("id") or "")
    if chat_id:
        give_up()
    with turn(chat_id or reply_id):       # a new chat has no id yet
        with lock:
            known = replies.get(reply_id)
        if known is None:
            if chat_id and unfinished(chat_id):
                raise Busy("the chat is being answered")
            said = ask("begin", body)
            if said.get("locked"):
                raise Locked("the private chats are locked")
            chat = said["chat"]
            known = new_reply(reply_id, chat["id"], key=str(body.get("key") or ""))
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
        key = str(body.get("key") or "")
        if not ask("open", {"id": str(body["id"]), "key": key}).get("chat"):
            return {"have": 0, "told": "delete"}
        reply = new_reply(str(body["reply"]), str(body["id"]), key=key)
    reply["seen"] = time.time()
    have = len(reply["lines"])
    if body["from"] == have and body["events"]:
        add(reply, *body["events"])
        have = len(reply["lines"])
    return {"have": have, "told": reply["told"]}


def finish(body):
    """Take a computer's whole answer, and end its reply. False when its chat was deleted.
    Raises Busy while the Core writes in the chat, and the computer hands it over again later."""
    with turn(str(body["id"])):
        if is_held(str(body["id"])):
            raise Busy("the Core is writing in the chat")
        said = ask("finish", body)
        if said.get("locked"):
            raise Locked("the private chats are locked")
        if not said["found"]:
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
    with turn(str(body["chat"]["id"])):
        found = ask("import", body)["found"]
    moved()
    return {"ok": found}


def read_file(chat_id, name, key=""):
    """The bytes of a file that chat wrote on the Core, or None for any other file."""
    chat = ask("open", {"id": chat_id, "key": key}).get("chat") or {}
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
    if chat_id:
        give_up()
    with turn(chat_id):
        if chat_id and unfinished(chat_id):
            raise Busy("the chat is being answered")
        DATA.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(**engine(what), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        reply_id = uuid.uuid4().hex
        reply = new_reply(reply_id, chat_id, proc, str(body.get("key") or ""))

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
