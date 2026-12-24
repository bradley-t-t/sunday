#!/usr/bin/env python3
"""Pass a spoken message to one of the owner's existing Claude Code chats.

    RelayService.py send <session id> "<message>"   a copy goes to the desk too, so work it has running adapts
    RelayService.py new <folder on the Mac> "<task>"
    RelayService.py ask <session id> "<question>"    waits up to ASK_WAIT seconds for that chat's answer; a
                                              question about where work stands goes to the desk, which
                                              keeps the record of every voice task, and so does anything
                                              asked of a session that never did work (a judge, a test)
    RelayService.py ask desk "<question>"            the same, put to the desk on his Mac, which has his
                                              accounts: mail, calendar, Teams, GitHub, Figma, Vercel
                                              and prints it; a later answer is said on its own
    RelayService.py doctor                           exit 0 when the desk chat can be found, and say which

Every question carries the rule that its answer comes from a check made now, at the
source, never from the chat's memory, a transcript or an earlier answer. The desk is
found by its session id (desk.session in the profile), so renaming it changes nothing.
`new` maps a folder written as this host's path, or as ~/..., to the Mac's, and refuses
one the Mac doesn't have before anything starts, so the turn that asked can try again.
A failure is said in plain words; the error text stays in relay.log.

The chat is resumed headless on the machine it lives on (the Mac over
`ssh <desk.ssh>`, or this host), in its own working directory, and its reply
is spoken on the cube when it arrives. Sending returns at once, so the voice
turn is never held up by the other chat's work.

A chat open in the Mac's desktop app gets the message delivered into the live
session, through a headless Claude on the Mac using its session messaging; it
lands in that chat's queue if the chat is mid-turn, so nothing is ever refused
as busy. A chat that isn't open is resumed headless instead.
"""

import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from constants.profiles import OwnerConfig as owner_config  # the owner's names and hosts; see OwnerConfig.py
from constants.prompts.RelayPromptConstants import (
    ADAPT, ASK_SUFFIX, LIVE, NEW_SUFFIX, SPEAK_BACK, SUFFIX, VOICE)
from constants.relays.RelayConfig import HOST
from services.relays.AskRecordService import REPLIES, ask_key, asks_locked, save, state
from services.relays.RelayChatService import desk_or_none, desk_title, is_desk, machinery, session
from services.relays.RelayMachineService import MACS, last_json, on, on_mac, resume
from services.transcripts import TranscriptService as transcripts
from services.transcripts.TranscriptService import working
from constants.servers.ServerConstants import VOICE_PORT_DEFAULT
from utils.files.FileUtility import read_json
from utils.environments.EnvironmentUtility import env_float, env_int

_render = owner_config.render

# A killed relay still says its work has ended: SIGTERM unwinds like an exception,
# so every `working` block below reports "end" on the way out.
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

HERE = Path(__file__).resolve().parents[2]  # the top of server/
LOG = HERE / "data" / "relay.log"
MAC = owner_config.get("desk.ssh", "")
PORT = env_int("VOICE_PORT", VOICE_PORT_DEFAULT)   # the voice server this runs beside (a test copy has its own)


def log(*a):
    with open(LOG, "a") as f:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, file=f)


def say(text: str):
    url = f"http://127.0.0.1:{PORT}/say?text=" + urllib.parse.quote(text[:1500])
    try:
        out = json.loads(urllib.request.urlopen(url, timeout=70).read() or b"{}")
        if not out.get("ok") and out.get("reason"):
            log("not spoken:", out["reason"], "|", text[:200])
    except (OSError, ValueError) as e:
        log("could not speak the reply:", e)


# What a failure is said as. The error text itself goes to relay.log, never to a speaker.
FAILURES = [
    (re.compile(r"no such file or directory|not a directory", re.I),
     "I couldn't start that one, because its folder isn't on your Mac."),
    (re.compile(r"could not resolve|connection (?:refused|timed out|closed)|connect to host|operation timed out|"
                r"no route to host|host is down", re.I),
     "I couldn't reach your Mac for that one."),
    (re.compile(r"not logged in|login|oauth|unauthori[sz]ed|401|invalid api key|authentication", re.I),
     "I couldn't sign in on your Mac for that one."),
]


def failure(stderr: str, what: str = "") -> str:
    """The plain line said for a run that failed, with the error logged instead."""
    log("failed", what, "|", " ".join((stderr or "").split())[:500])
    for pattern, line in FAILURES:
        if pattern.search(stderr or ""):
            return line
    return "That one stopped before it got going."


def about(row) -> str:
    return f"\n\n(This is about the work titled {json.dumps(row[3] or 'untitled')}.)"


def background(*args):
    """One of this script's own commands, run detached."""
    subprocess.Popen([sys.executable, __file__, *args],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def send(sid: str, message: str):
    if not message.strip():
        log("send refused, nothing to send, was for", sid)
        sys.exit("nothing to send")
    row = session(sid)
    if not is_desk(row) and machinery(row):
        # A judge or a delivery run never did the work, so a change of course goes to the desk.
        log("send rerouted to the desk (never did any work), was for", row[3], "|", message)
        message += about(row)
        row = session("desk")
    desk = is_desk(row)
    sid, machine, cwd, title = row
    background("_run", sid, message + (ADAPT if desk else ""))
    if not desk:
        # The desk may be running this same work in an agent of its own, so the change reaches it too.
        background("_copy", title or "untitled", message)
    print(f"passing it to '{title}' on {machine}; its reply will be spoken when it arrives")


def copy_to_desk(title: str, message: str):
    """Put a change of course sent to another chat in front of the live desk as well. Nothing is
    said aloud for it unless it changed work the desk had running; the chat it was for answers."""
    note = (_render("\n\n(A copy of what {user} said by voice to the chat titled ") + json.dumps(title)
            + _render(", which answers {him}. If it touches nothing you are running, do nothing and have nothing "
                      "read aloud. If you changed or stopped work for it, say so in one plain sentence by running: ")
            + "ssh " + HOST + " \"curl -s --get localhost:8794/say --data-urlencode text='<that sentence>'\")" + VOICE)
    log("copy -> the desk | was for", title, "|", message)
    deliver_live(desk_title(), message + ADAPT, note)


def deliver_live(title: str, message: str, back: str = SPEAK_BACK, machine: str = "mac") -> bool:
    """Hand the message to the live desktop session with this title, if one is open."""
    if not title:
        return False
    prompt = (
        "Call ListAgents. If a session titled exactly " + json.dumps(title) + " is listed, call SendMessage "
        "to it with exactly the text between the markers, unchanged, and then print DELIVERED. If no such "
        "session is listed, print NOT_LIVE and do nothing else.\n<<<\n" + message + back + "\n>>>"
    )
    p = on(machine, "cd ~ && claude -p --permission-mode bypassPermissions --output-format text "
                   + shlex.quote(prompt) + " < /dev/null", 300)
    log("live delivery to", title, "->", p.stdout.strip()[-200:] or p.stderr.strip()[-200:])
    return "DELIVERED" in p.stdout


def run(sid: str, message: str):
    sid, machine, cwd, title = session(sid)
    with working("Relay", f"To {title or 'a chat'}: {message}", "Waiting for Reply"):
        reply = _run(sid, machine, cwd, title, message)
    # Said once its own work has left the queue, so the speech gate doesn't read the
    # report of finished work as a claim about work still in progress.
    if reply:
        say(reply)


def _run(sid, machine, cwd, title, message):
    log("->", title, "|", message)
    if machine in MACS and deliver_live(title, message, machine=machine):
        return ""   # the live chat speaks its own reply
    script = resume(cwd, sid, message + SUFFIX)
    try:
        p = on(machine, script, 1800)
        reply = last_json(p).get("result", "") if p.stdout.strip() else ""
        if not reply:
            reply = "I didn't get an answer on that one." if p.returncode == 0 else failure(p.stderr, title)
    except subprocess.TimeoutExpired:
        reply = "That's taking longer than half an hour, so I've stopped waiting on it."
    except (ValueError, IndexError):
        reply = "I lost the answer to that one."
    log("<-", title, "|", reply)
    return reply


def new(folder: str, task: str):
    folder = on_mac(folder)
    try:
        p = on("mac", f"test -d {shlex.quote(folder)}", 20)
    except subprocess.TimeoutExpired:
        p = None
    if p is None or p.returncode not in (0, 1):
        log("new refused, the Mac can't be reached |", folder, "|", (p.stderr.strip()[-200:] if p else "timed out"))
        sys.exit("the Mac can't be reached, so nothing was started")
    if p.returncode == 1:
        log("new refused, no such folder on the Mac |", folder, "|", task)
        sys.exit(f"there is no folder {folder} on the Mac, so nothing was started. The projects are under "
                 f"{owner_config.get('desk.home', '~')}/Development; list it with ssh {MAC} ls and pass the absolute path")
    background("_new", folder, task)
    print(f"started a new chat in {folder} on the Mac; its result will be spoken when it finishes")


def doctor():
    """Whether voice work has somewhere to go: the desk chat found, and which one it is."""
    row = desk_or_none()
    if not row:
        sys.exit(transcripts.NO_DESK)
    print(f"desk: {row[0]}  {row[3] or '(untitled)'}  [{row[1]} {row[2]}]")


def run_new(folder: str, task: str):
    """A fresh Claude Code chat on the Mac, working in the project's own folder:
    handed to the desk chat, or a background one when the desk is not open."""
    with working("New Chat", f"{Path(folder).name}: {task}", "Starting"):
        reply = _run_new(folder, task)
    if reply:
        say(reply)


def _run_new(folder: str, task: str):
    log("new chat in", folder, "|", task)
    brief = (_render("New task from {user} by voice.") + f" Work it in {folder}.\n\n{task}{NEW_SUFFIX}\n\n"
             "(Run it in a background agent with a complete brief, as you do for every task here, and keep "
             "taking messages. Whatever is said by voice about this work later reaches you here: pass it to that "
             "agent before anything else, or stop the agent and brief a new one. When it finishes, or needs his "
             "decision, have the answer read aloud as below.)")
    if deliver_live(desk_title(), brief):
        return ""   # the desk speaks the result itself
    log("desk not live; running headless, which lacks his app connectors")
    script = (f"cd {shlex.quote(folder)} && claude -p --permission-mode bypassPermissions "
              f"--output-format json {shlex.quote(task + NEW_SUFFIX)} < /dev/null")
    try:
        p = on("mac", script, 4 * 3600)
        out = last_json(p) if p.stdout.strip() else {}
        reply = out.get("result", "") or failure(p.stderr, folder)
        log("new chat", out.get("session_id", "?"), "finished |", reply)
    except subprocess.TimeoutExpired:
        reply = "That's been going for four hours, so I've stopped it."
    except (ValueError, IndexError):
        reply = "I lost track of how that one finished."
    synced = subprocess.run([sys.executable, str(HERE / "services" / "transcripts" / "TranscriptService.py"), "sync"], capture_output=True)
    if synced.returncode != 0:
        log("transcripts sync failed, exit", synced.returncode, "|", synced.stderr.decode(errors="replace").strip()[-500:])
    return reply


# How long a spoken question waits on one lookup. Whatever is not back by then is
# said on its own when it arrives, so checking several pieces of work never hangs.
ASK_WAIT = env_float("VOICE_ASK_WAIT", 30)
ASK_LATE_WAIT = env_int("VOICE_ASK_LATE_WAIT", 900)   # how long a late answer is still awaited
# The same question to the same place inside these windows is never asked twice: an
# answer that just came back is reused, and one still out is waited on rather than doubled.
ASK_REUSE = env_float("VOICE_ASK_REUSE", 150)
ASK_JOIN = env_float("VOICE_ASK_JOIN", 300)
LATE_GRACE = 3.0     # a question waiting on the same lookup gets this long to take the answer first
LATE_RETRY = 5.0     # between tries at a voice server that is down, for ASK_LATE_WAIT at most
STILL_CHECKING = "STILL CHECKING (lookup {key}): no answer on this yet. I'll say it on its own when it comes in."

# Status of a piece of work, as opposed to a question about its content.
STATUS = re.compile(
    r"\b(?:status|ship(?:ped)?|live|deploy(?:ed)?|releas(?:e|ed)|merged?|land(?:ed)?|done|finish(?:ed)?|"
    r"complete[d]?|sent|fixed|progress|yet|still|ready|verified|working|went out|gone out|how(?:'s| is| are| did)|"
    r"where (?:are|is|does|do) (?:we|it|things|that))\b", re.I)


def route(sid: str, question: str):
    """Where a question really goes: (row, question, why it was moved or ""). Status questions, and
    anything asked of a session that did no work, go to the desk; with no desk, they stay put."""
    row = session(sid)
    if is_desk(row):
        return row, question, ""
    junk = machinery(row)
    if not junk and not STATUS.search(question):
        return row, question, ""
    desk = desk_or_none()
    if not desk:
        if junk:
            sys.exit("the desk chat can't be found, and that chat never did any work to ask about")
        log("ask kept with", row[3], "(the desk can't be found) |", question)
        return row, question, ""
    context = about(row)
    return desk, question + context, "never did any work" if junk else "status goes to the desk"


def asked_from() -> str:
    """"phone" when this lookup's voice session (SUNDAY_THREAD) is answering a phone question, read from
    the turn file TurnFileService writes. A late answer to a phone question goes to the phone alone."""
    thread = os.environ.get("SUNDAY_THREAD", "")
    if not re.fullmatch(r"[\w-]+", thread):
        return ""
    return read_json(HERE / "data" / "turns" / f"{thread}.json").get("source", "") or ""


def ask(sid: str, question: str) -> str:
    """Ask one of the owner's chats and wait up to ASK_WAIT for the answer. The asking runs on in the
    background; an answer that lands later is said on its own if no question took it."""
    aimed = session(sid)
    source = asked_from()
    row, put, why = route(sid, question)
    if why:
        log("ask rerouted to", row[3], f"({why}), was for", aimed[3], "|", question)
    key = ask_key(row[0], question)
    with asks_locked():
        now = time.time()
        for old in REPLIES.glob("ask-*.json"):
            with contextlib.suppress(OSError):
                if now - old.stat().st_mtime > 86400:
                    old.unlink()
        st = state(key)
        if st.get("answer") and now - st.get("answered_at", 0) < ASK_REUSE:
            log("ask reused the answer from", f"{now - st['answered_at']:.0f}s ago:", row[3], "|", question)
            st["taken"] = True
            save(key, st)
            return st["answer"]
        if st and not st.get("answer") and now - st.get("asked", 0) < ASK_JOIN:
            log("ask joined the same question already out", f"{now - st['asked']:.0f}s:", row[3], "|", question)
            save(key, {**st, "from": source})    # the answer goes where it was asked last
        else:
            rid = f"r{time.time_ns()}"
            save(key, {"rid": rid, "asked": now, "question": question, "title": row[3], "answer": "",
                       "answered_at": 0, "taken": False, "said_late": False, "from": source})
            background("_ask", rid, key, row[0], put)
    with working("Chat Lookup", f"{aimed[3] or 'a chat'}: {question}", "Waiting for Answer"):
        deadline = time.time() + ASK_WAIT
        while time.time() < deadline:
            with asks_locked():
                st = state(key)
                if st.get("answer") and not st.get("said_late"):
                    st["taken"] = True
                    save(key, st)
                    return st["answer"]
            time.sleep(0.5)
        return STILL_CHECKING.format(key=key)


def ask_behind(rid: str, key: str, sid: str, question: str):
    """The asking itself, detached from the question: deliver it, wait for the answer, and
    if no question took it within a moment, have it said on its own."""
    row = session(sid)
    _, machine, cwd, title = row
    asked = time.time()
    f = REPLIES / f"{rid}.txt"
    back = (_render("\n\n(Asked by voice through the {assistant} speaker, which") + f" is waiting on your answer.{LIVE} "
            f"Answer in two or three plain sentences, then post that answer back by running: ssh {HOST} \"cat > "
            f"~/voice-assistant/data/replies/{rid}.txt\" <<'EOF'\n<your answer>\nEOF){VOICE}")
    log("ask ->", title, "|", question)
    answer = ""
    if machine in MACS and deliver_live(title, question + back, machine=machine):
        deadline = asked + ASK_LATE_WAIT
        while time.time() < deadline and not (f.exists() and f.read_text().strip()):
            time.sleep(2)
        if f.exists():
            time.sleep(0.5)
            answer = f.read_text().strip()
    else:
        script = resume(cwd, sid, question + ASK_SUFFIX)
        try:
            p = on(machine, script, ASK_LATE_WAIT)
            answer = last_json(p).get("result", "")
        except (subprocess.TimeoutExpired, ValueError, IndexError):
            answer = ""
    log("ask <-", title, "|", answer or "(none)")
    with contextlib.suppress(OSError):
        f.unlink()
    with asks_locked():
        st = state(key)
        if st.get("answer"):
            return    # another asking of the same question already has its answer
        if not answer:
            # Nothing came back: the next asking of it starts afresh rather than joining this one. The
            # record stays, for an earlier asking still out to know where it was asked last.
            if st.get("rid") == rid:
                save(key, {**st, "asked": 0})
            return
        st.update(answer=answer, answered_at=time.time())
        save(key, st)
    time.sleep(LATE_GRACE)
    give_up = time.time() + ASK_LATE_WAIT
    while True:
        with asks_locked():
            st = state(key)
            if st.get("taken") or st.get("answer") != answer:
                return
            st["said_late"] = True
            save(key, st)
        if late(st.get("question") or question, answer, st.get("asked") or asked, st.get("from", "")) \
                or time.time() >= give_up:
            return
        time.sleep(LATE_RETRY)


def late(question: str, answer: str, asked: float, source: str = "") -> bool:
    """Hand a late answer to the voice server. False when it never got there, so it can be tried again; one
    that may have arrived counts as handed over, or it would be said twice."""
    q = urllib.parse.urlencode({"about": question[:500], "text": answer[:1500], "asked": f"{asked:.0f}",
                                **({"from": "phone"} if source == "phone" else {})})
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/late?" + q, timeout=10).read()
    except OSError as e:
        log("could not pass on the late answer:", e)
        return isinstance(e, urllib.error.HTTPError) or not isinstance(e, (urllib.error.URLError, ConnectionError))
    return True


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "send":
        send(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "_run":
        run(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "_copy":
        copy_to_desk(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "ask":
        print(ask(sys.argv[2], sys.argv[3]))
    elif len(sys.argv) == 6 and sys.argv[1] == "_ask":
        ask_behind(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
    elif len(sys.argv) == 4 and sys.argv[1] == "new":
        new(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "_new":
        run_new(sys.argv[2], sys.argv[3])
    elif sys.argv[1:] == ["doctor"]:
        doctor()
    else:
        sys.exit(__doc__)
