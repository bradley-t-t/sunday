#!/usr/bin/env python3
"""Sunday from the iPhone anywhere, the truck included: the one door the Sunday shortcut
knocks on, reachable over the internet through Tailscale Funnel.

The Sunday shortcut (sunday-voice, tools/phone_shortcut.py), run by the Action button or
by the Vocal Shortcut that hears "Sunday", dictates his question and asks

    GET https://<pi>.ts.net/car/phone?text=<question>      header X-Sunday-Key: <phone key>

and plays the WAV that comes back. The key is the voice server's own phone key
(~/voice-assistant/data/phone_key), so the shortcut carries one secret, as before. Here:

  * a truck command ("start the truck", "lock the truck", "unlock the truck", "turn the
    truck off", "honk the horn", "is the truck locked") runs truck.py and is answered
    without any model, so it works whether or not Claude has usage left;
  * any other question goes to the voice server's /phone, the same answer path, voice and
    conversation the shortcut has always had, while Claude has usage;
  * while Claude's usage limit is hit, the question goes through ~/bin/claude-fallback.py
    to Grok Bot on Trenton's Grok Bot plan (a GitHub issue the "Pi Claude Fallback" routine
    answers; never the xAI API). An answer that takes longer than the phone can wait is
    kept, and "Sunday, what did you find" plays it.

Funnel hands requests over from 127.0.0.1, so nothing here trusts the address: every
request but /health needs the key, and an address that gets it wrong too often is shut out
for a while. Log: ~/sunday-car/car-gateway.log

The streaming shortcut asks for the same answer a piece at a time, so it starts talking
once the first sentence is spoken instead of once the whole answer is, and downloads less
before it does (Shortcuts can't play a stream, so it fetches and plays pieces in a loop):

    GET /car/phone/stream?sid=<its random number>&text=<question>   the first sentence's WAV
    GET /car/phone/next?sid=<the same number>                       the next piece's WAV, or the
                                                                     text "done" once there is none

The Sunday app asks the same way, with &chat=1 on a question he typed: that one is answered
as a chat reply (Markdown, four sentences at most) and never voiced, and its words come back
in the X-Sunday-Said header.

Every sentence after the first is voiced at once, beside the first, so each piece is
waiting by the time the one before it has played. The pieces are 24 kHz, half the
download of /phone's WAV and the same sound.

The Sunday Briefing Arm shortcut asks /car/briefing/arm when CarPlay connects
(no sound; CarPlay often connects while he is still walking up after a remote
start). The Sunday Briefing shortcut asks /car/briefing when Driving Focus turns
on (set to detect motion, not CarPlay) and plays the WAV, but only if a CarPlay
arm is still fresh:

    GET /car/briefing/arm        remember CarPlay connected, prepare the words
    GET /car/briefing            the briefing as a WAV (silence if not armed, or one was just read)
    GET /car/briefing/text       the same words as JSON, {said, skipped}

The words come from briefing.py (weather, calendar, due follow-ups, notable truck
status, a new email only when it looks like a real person), with no model. It
debounces to once per 30 minutes. ?force=1 reads it again anyway, without an arm.

The Sunday app follows up on anything that took longer than its question could wait (the
voice server's followups.py keeps them: a late answer, a job's result, a phone question
the phone stopped waiting for):

    GET /car/followups?after=<n>&wait=<s>   JSON {"items": [...], "latest": n}: those newer
                                            than n, waiting up to s seconds (25 at most) for one
    GET /car/followups/audio?n=<n>          that one's words as a WAV, to say in the app

The truck routine (routine.py) starts, then unlocks, the truck on weekday mornings at home
and evenings at work, asked by the app's Run Truck Routine action from his automations:

    GET /car/routine?slot=morning|evening&wait=s[&test=1]   start or find today's run, with where the
                                                            phone is in X-Sunday-Lat and X-Sunday-Lon
    GET /car/routine/result?id=<run>&wait=s                 that run, once it's finished
    GET /car/routine/status                                 the slots, when each runs next, the
                                                            latest runs and the next holidays skipped

The Sunday app's Truck and Activity screens:

    GET /car/truck?do=start|stop|lock|unlock|horn|status    runs it on the truck (truck.py, up to a
                                                            minute): {"ok", "say", "action", "status"},
                                                            status being what /car/status answers after
    GET /car/jobs                                           the voice server's background jobs
    GET /car/jobs/stop?id=<job>                             stop one
    GET /car/routines                                       every routine on the Core and in Claude
    GET /car/routines/log?id=<id>                           the end of one routine's latest log
    GET /car/routines/chat?id=<id|new>[&text=..][&reset=1]  a chat message about a routine (or a new one), answered
                                                            by Claude, which makes the change once he agrees; with
                                                            no text, the conversation so far
    GET /car/routines/delete?id=<id>                        delete a crontab routine
"""
import hmac
import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import briefing
import home_feed
import routine

HOME = Path.home()
HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("SUNDAY_CAR_PORT", "8795"))
VOICE = os.environ.get("SUNDAY_VOICE_URL", "http://127.0.0.1:8794")
PHONE_KEY = Path(os.environ.get("SUNDAY_PHONE_KEY", str(HOME / "voice-assistant" / "data" / "phone_key")))
FALLBACK = os.environ.get("SUNDAY_CLAUDE_FALLBACK", str(HOME / "bin" / "claude-fallback.py"))
FALLBACK_LOG = Path(os.environ.get("SUNDAY_FALLBACK_LOG", str(HOME / "routine-logs" / "claude-fallback.log")))
CLAUDE = os.environ.get("SUNDAY_CLAUDE", "/usr/bin/claude")
TRUCK = [sys.executable, str(HERE / "truck.py")]   # it fetches its login and venv itself
STATE = Path(os.environ.get("SUNDAY_CAR_STATE", str(HERE / "state")))
LOG = Path(os.environ.get("SUNDAY_CAR_LOG", str(HERE / "car-gateway.log")))

VOICE_DATA = Path(os.environ.get("SUNDAY_VOICE_DATA", str(HOME / "voice-assistant" / "data")))
FOLLOWUPS = VOICE_DATA / "followups.json"      # followups.py writes it, the app reads it here
FOLLOWUP_WAIT_S = 25    # the longest /followups holds a request open waiting for a new one

PHONE_WAIT_S = 15       # how long the phone waits before it hears the answer will follow
STREAM_WAIT_S = 50      # the phone drops a request that sends nothing for about a minute
# One sentence, worded differently from the last time (he asked for that on 2026-11-30; the
# voice server's phone_working does the same and names what he asked).
PHONE_WORKING = (
    "This one needs a little longer, so I'll send the answer to your phone.",
    "Still on it; the answer will come to your phone.",
    "Give me a bit longer, and I'll send it to your phone.",
    "I'll send that to your phone as soon as it's ready.",
    "That one's taking some digging, so watch your phone for the answer.",
)
working_last = [""]


def phone_working():
    pick = random.choice([x for x in PHONE_WORKING if x != working_last[0]])
    working_last[0] = pick
    return pick
GROK_WAIT_S = 4 * 3600  # how long a Grok Bot answer is still worth keeping for "what did you find"
LIMIT_FRESH_S = 3600    # a limit refusal in the fallback log this recent means Claude is out
PROBE_EVERY_S = 600     # with nothing that recent, one tiny claude turn decides, at most this often
BAD_KEYS = 5            # wrong keys from one address before it is shut out ...
SHUT_OUT_S = 900        # ... for this long

LIMIT = re.compile(r"hit your (?:[\w-]+ ){0,2}limit|usage limit (?:reached|hit|exceeded)"
                   r"|reached your (?:[\w-]+ ){0,2}(?:usage )?limit|out of (?:extra )?usage", re.I)

TRUCK_WORD = r"(?:truck|ram|car|pickup)"
# Words that come before a command without changing it. "Also start my truck" on 2026-11-18 had
# no command at its head, so it went to Claude and took a minute instead of being run at once.
LEAD = re.compile(r"^(?:(?:hey|ok|okay|sunday|please|also|and|then|now|oh|can you|could you|would you|go ahead and|"
                  r"i need you to|i want you to)[\s,]+)+", re.I)
COMMANDS = [
    ("unlock", re.compile(r"^unlock\b.*\b(?:%s|doors?)\b" % TRUCK_WORD, re.I)),
    ("lock", re.compile(r"^lock\b.*\b(?:%s|doors?)\b" % TRUCK_WORD, re.I)),
    ("stop", re.compile(r"^(?:turn off|shut off|shut down|stop|kill|cancel)\b.*\b(?:%s|engine|remote start)\b"
                        r"|^turn (?:the |my )?%s off\b" % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("start", re.compile(r"^(?:start|remote start|warm up|cool down|turn on|fire up)\b.*\b(?:%s|engine)\b"
                         r"|^remote start\b|^turn (?:the |my )?%s on\b" % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("horn", re.compile(r"^(?:honk|sound|beep|flash)\b.*\b(?:horn|lights|%s)\b|^find my %s\b"
                        % (TRUCK_WORD, TRUCK_WORD), re.I)),
    # A status check has to be the question itself, like every command above. On 2026-11-30
    # "You need to build a system better aimed at tracking my truck status/variables. You seem to
    # always be guessing." held "truck status" mid-sentence, so it was answered with a truck
    # reading instead of going to Claude.
    ("status", re.compile(r"^(?:is|are)\b.*\b(?:%s|doors?)\b.*\b(?:locked|unlocked|running|on|off)\b"
                          r"|^did i lock\b.*\b(?:%s|doors?)\b"
                          r"|^(?:(?:what(?:'s| is)|how(?:'s| is)|check|get|give me|tell me|read me)\s+)?"
                          r"(?:the |my )?%s(?:'s)? (?:status|range|fuel|gas)(?: level)?(?: now| right now)?$"
                          r"|^(?:tell me )?how much (?:gas|fuel|range)\b.*\b%s\b"
                          % (TRUCK_WORD, TRUCK_WORD, TRUCK_WORD, TRUCK_WORD), re.I)),
]
RECALL = re.compile(r"\bwhat did you find\b|\bwhat(?:'s| is| was) the answer\b|\bany answer\b|\bdid you find\b", re.I)

STREAM_KEEP_S = 600     # how long an unfinished streaming answer is kept for its next pieces
STREAM_RATE = 24000     # the pieces' rate: both voices are made at 24 kHz, so nothing is lost
STREAM_DONE = b"done"   # what /phone/next says once the answer has no pieces left
PIECE_MIN = 60          # a sentence shorter than this goes with the next, so short ones aren't a gap each

lock = threading.Lock()
strikes: dict = {}
claude_state = {"out": None, "at": 0.0, "why": ""}
pending: dict = {}      # the latest Grok Bot question: {"heard", "asked", "answer", "done"}


def log(text):
    try:
        with open(LOG, "a") as f:
            f.write("%s  %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), text))
    except OSError:
        pass


def phone_key():
    try:
        return PHONE_KEY.read_text().strip()
    except OSError:
        return ""


def _read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        return {}


# A confirmed Ram remote start runs a 15-minute cycle, then shuts off unless he drives it.
REMOTE_START_S = 15 * 60
# A briefing play (Driving Focus) this recent means he is still driving.
DRIVE_RECENT_S = 5 * 60


def widget_command(cmd, brief, now=None):
    """The last command as the widgets should show it. A remote start is only "running" for
    its 15-minute cycle, or while he is still driving; after that the truck has shut off, so
    the widget gets an "off" at the time it shut off instead of a start from hours ago."""
    if not cmd or cmd.get("action") != "start" or not cmd.get("ok") or not cmd.get("at"):
        return cmd
    now = time.time() if now is None else now
    start_at = float(cmd["at"])
    drive_at = max(float((brief or {}).get(k) or 0) for k in ("last", "armed_at", "gathered_at"))
    if drive_at > start_at and now - drive_at <= DRIVE_RECENT_S:
        return cmd
    if now - start_at <= REMOTE_START_S:
        return cmd
    off_at = max(start_at + REMOTE_START_S, drive_at if drive_at > start_at else 0)
    return {"action": "stop", "ok": True, "at": min(off_at, now), "source": "remote-start-ended"}


def cached_status():
    """What the phone's widgets show: only files already on the Pi. It never runs truck.py,
    so it never asks Uconnect or wakes the truck; the truck part is the last status read and
    the last command Sunday sent, each with its time."""
    truck = _read_json(STATE / "truck-status.json")
    events = (_read_json(STATE / "truck-events.json").get("events") or [])
    last_cmd = events[-1] if events else None
    brief = _read_json(STATE / "briefing.json")
    last_cmd = widget_command(last_cmd, brief)
    keep = ("say", "locked", "ignition_on", "range_miles", "low_tires", "at", "hours_old")
    shown = {k: truck.get(k) for k in keep} if truck else None
    # "Running" is only true for a while: a remote start shuts off after 15 minutes, so a read
    # older than that can't say the engine is on now, and its spoken line goes with it.
    if shown and shown.get("ignition_on") and time.time() - float(shown.get("at") or 0) > REMOTE_START_S:
        shown["ignition_on"] = None
        shown["say"] = ""
    return {
        "ok": True,
        "at": time.time(),
        "claude_out": claude_state["out"],
        "truck": shown,
        "last_command": last_cmd,
        "briefing": {"said": brief.get("said") or "", "at": brief.get("last") or 0} if brief else None,
        "last_answer": _read_json(STATE / "last-answer.json") or None,
    }


def truck_intent(heard):
    """The truck command in what he said, or ''. Commands must lead the sentence, so a
    question that merely mentions locking ("how do I lock it from the app") is a question."""
    text = LEAD.sub("", heard.strip().rstrip(".?!")).strip()
    for name, pattern in COMMANDS:
        if pattern.search(text):
            return name
    return ""


RESETS = re.compile(r"resets\s+(?:(?:at\s+)?([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(?:at\s+)?)?"
                    r"(\d{1,2})(?::(\d\d))?\s*([ap]m)", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def limit_reset(text, base):
    """When the limit in a refusal ("... resets Nov 12, 6pm (America/Chicago)") ends, as a
    timestamp, or None. base is when it was said; this Pi keeps Chicago time, as Claude says it."""
    m = RESETS.search(text or "")
    if not m:
        return None
    mon, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0)
    t = time.localtime(base)
    try:
        if mon and mon.lower()[:3] in MONTHS:
            year = t.tm_year
            month = MONTHS.index(mon.lower()[:3]) + 1
            at = time.mktime((year, month, int(day), hour, int(minute or 0), 0, 0, 0, -1))
            if at < base - 180 * 86400:
                at = time.mktime((year + 1, month, int(day), hour, int(minute or 0), 0, 0, 0, -1))
        else:
            at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, int(minute or 0), 0, 0, 0, -1))
            if at <= base:
                at += 86400
    except (OverflowError, ValueError):
        return None
    return at


def claude_out(now=None):
    """Whether Claude's usage limit is hit, from the fallback log the Pi's jobs write
    (newest line about Claude wins), else from one tiny probe turn, cached. A refusal
    counts only until the reset time it names, so the morning the limit resets the
    phone is back on Claude's warm session without waiting for some other job to try.
    The sentence of the refusal is kept in claude_state["why"]."""
    now = now or time.time()
    try:
        lines = FALLBACK_LOG.read_text(errors="replace").splitlines()[-400:]
    except OSError:
        lines = []
    for line in reversed(lines):
        stamp = line[:24].strip()
        try:
            at = time.mktime(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            continue
        if now - at > LIMIT_FRESH_S:
            break
        if "backend=claude exit=0" in line:
            return False
        if "(limit" in line or LIMIT.search(line):
            # A handoff this gateway forced says nothing about Claude itself unless it
            # carries the refusal it was forced by (see ask_grok), so only real refusals count.
            reset = limit_reset(line, at)
            if reset is not None and now >= reset:
                break        # it named its reset, and that has passed: ask Claude again
            m = re.search(r'reason="([^"]+)"', line)
            with lock:
                claude_state["why"] = m.group(1) if m else claude_state["why"]
            return True
    with lock:
        if claude_state["out"] is not None and now - claude_state["at"] < PROBE_EVERY_S:
            reset = limit_reset(claude_state["why"], claude_state["at"]) if claude_state["out"] else None
            if reset is None or now < reset:
                return claude_state["out"]
    out, why = probe_claude()
    with lock:
        claude_state.update(out=out, at=now, why=why if out else "")
    return out


def probe_claude():
    """(out, its refusal sentence) from one tiny turn."""
    try:
        p = subprocess.run([CLAUDE, "-p", "--model", "claude-haiku-4-5", "--tools", "", "--setting-sources", "",
                            "Reply with the single word OK."], capture_output=True, text=True, timeout=40,
                           cwd=str(HOME), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    said = ((p.stdout or "") + (p.stderr or ""))[-2000:]
    m = LIMIT.search(said)
    if not (p.returncode and m):
        return False, ""
    line = next((l for l in said.splitlines() if LIMIT.search(l)), m.group(0))
    return True, " ".join(line.split())[:200]


def speak(text, rate=None):
    """text as the WAV the phone plays, in the voice the voice server answers in."""
    q = {"text": text, **({"rate": rate} if rate else {})}
    req = urllib.request.Request(VOICE + "/speak?" + urllib.parse.urlencode(q),
                                 headers={"X-Sunday-Key": phone_key()})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def voice_phone(heard):
    """The voice server's own /phone answer: its WAV, unchanged."""
    req = urllib.request.Request(VOICE + "/phone?" + urllib.parse.urlencode({"text": heard}),
                                 headers={"X-Sunday-Key": phone_key()})
    with urllib.request.urlopen(req, timeout=80) as r:
        return r.read()


def voice_text(heard, chat=False):
    """The voice server's own /phone answer as text (/phone/text), to speak a piece at a time.
    `chat` is a question typed in the app: answered as a chat reply (Markdown, four sentences)."""
    q = {"text": heard, **({"chat": "1"} if chat else {})}
    req = urllib.request.Request(VOICE + "/phone/text?" + urllib.parse.urlencode(q),
                                 headers={"X-Sunday-Key": phone_key()})
    with urllib.request.urlopen(req, timeout=80) as r:
        return json.loads(r.read().decode()).get("said", "")


def truck_out(action):
    """truck.py's whole answer to one action."""
    try:
        p = subprocess.run(TRUCK + [action], capture_output=True, text=True, timeout=55)
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        out = {"ok": False, "say": "I couldn't reach the truck."}
    log("truck %s -> ok=%s %s" % (action, out.get("ok"), out.get("error", "")))
    return out


def run_truck(action):
    return truck_out(action).get("say") or "I couldn't reach the truck."


TRUCK_BUTTONS = ("start", "stop", "lock", "unlock", "horn", "status")
JOB_FIELDS = ("id", "label", "status", "where", "asked", "created", "started", "ended", "result", "error")


def voice_jobs(path):
    """The voice server's job list (localhost only there), as the app's Activity screen reads it."""
    try:
        with urllib.request.urlopen(VOICE + path, timeout=10) as r:
            got = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            got = json.loads(e.read().decode() or "{}")
        except ValueError:
            got = {}
        got.setdefault("ok", False)
    except (OSError, ValueError) as e:
        log("jobs not read: %s" % e)
        return {"ok": False, "reason": "Sunday's job list didn't answer."}
    if isinstance(got.get("jobs"), list):
        got["jobs"] = [{k: (str(j.get(k))[:600] if k in ("result", "error") and j.get(k) else j.get(k))
                        for k in JOB_FIELDS} for j in got["jobs"] if isinstance(j, dict)]
    return got


def voice_get(path, what, timeout=15):
    """A read-only list from the voice server (localhost there), passed on as it is."""
    try:
        with urllib.request.urlopen(VOICE + path, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except (OSError, ValueError) as e:
        log("%s not read: %s" % (what, e))
        return {"ok": False, "reason": "Sunday's %s didn't answer." % what}


GROK_PROMPT = """Trenton asked Sunday, his assistant, this out loud from his iPhone (he may be driving),
and he is waiting to hear the answer:

{heard}

Answer him the way Sunday would aloud: plain words, no markdown, lists, links or emoji, and
nothing about how the answer was made. Do the whole of what he asked. Reply with only the words to say."""


def clean(answer):
    lines = [l for l in answer.splitlines() if not l.strip().startswith("ROUTINE-STATUS")]
    text = re.sub(r"[*_`#>]+", "", " ".join(" ".join(lines).split()))
    return text.strip()


def ask_grok(heard):
    """The question through claude-fallback.py, which hands it to Grok Bot because Claude
    is out (no xAI API anywhere on this path). Returns the spoken answer, or ''."""
    env = dict(os.environ)
    env.update(CLAUDE_FALLBACK_JOB="sunday-phone-%d" % int(time.time()),
               CLAUDE_FALLBACK_FORCE_LIMIT=(claude_state["why"] or "Claude's usage limit") + " (seen by sunday-car)",
               CLAUDE_FALLBACK_WAIT=str(GROK_WAIT_S))
    env.pop("ROUTINE_LIMIT", None)
    env.pop("XAI_API_KEY", None)
    try:
        p = subprocess.run([FALLBACK, "-p", "--dangerously-skip-permissions"], input=GROK_PROMPT.format(heard=heard),
                           capture_output=True, text=True, timeout=GROK_WAIT_S + 120, cwd=str(HOME), env=env)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    log("grok exit=%s %s" % (p.returncode, (p.stderr or "").strip()[-200:].replace("\n", " ")))
    return clean(p.stdout) if p.returncode == 0 else ""


def grok_answer(heard):
    """Grok Bot's answer if it comes in time for the phone; otherwise it is kept for
    "what did you find" and the phone hears that it's still coming."""
    job = {"heard": heard, "asked": time.time(), "answer": "", "done": threading.Event()}
    with lock:
        pending.clear()
        pending.update(job)

    def work():
        job["answer"] = ask_grok(heard)
        job["done"].set()
        if job.get("late") and job["answer"]:
            tell_late(heard, job["answer"], job["asked"])
    threading.Thread(target=work, daemon=True).start()
    if job["done"].wait(PHONE_WAIT_S):
        return job["answer"] or "Sorry, I couldn't get you an answer just now."
    job["late"] = True
    if job["done"].is_set() and job["answer"]:
        tell_late(heard, job["answer"], job["asked"])     # it came in between the wait and the flag
    return phone_working()


def tell_late(heard, said, asked):
    """An answer the phone stopped waiting for goes to the voice server's /late, which says it
    in the house and sends it to the Sunday app (followups.py), as it does for its own."""
    q = urllib.parse.urlencode({"about": heard, "text": said, "asked": "%.3f" % asked, "from": "phone"})
    try:
        with urllib.request.urlopen(VOICE + "/late?" + q, timeout=10) as r:
            r.read()
    except OSError as e:
        log("late answer not passed on: %s" % e)


def noted(heard, said):
    """`said`, once the exchange is in Sunday's conversation (the voice server's /phone/note).
    A phone question the gateway answers itself (the truck, "what did you find", Grok Bot) never
    reached the voice server, so the next question, on the phone or anywhere else, was answered
    as if it had never been asked: on 2026-11-30 "I didn't ask for a current reading" got "You're
    right, I jumped in with weather and truck numbers", about a reading it had no record of."""
    if heard and said:
        q = urllib.parse.urlencode({"heard": heard, "said": said})
        try:
            req = urllib.request.Request(VOICE + "/phone/note?" + q, headers={"X-Sunday-Key": phone_key()})
            with urllib.request.urlopen(req, timeout=5) as r:
                r.read()
        except OSError as e:
            log("exchange not kept in the conversation: %s" % e)
    return said


def recall():
    with lock:
        job = dict(pending)
    if not job:
        return "I don't have anything waiting."
    if not job["done"].is_set():
        return "Not yet, I'm still on it."
    return job["answer"] or "Sorry, that one didn't come back."


def answer(heard):
    """(how, WAV) for what he said."""
    if not re.search(r"\w", heard):
        return "silence", speak("")
    action = truck_intent(heard)
    if action:
        return "truck:" + action, speak(noted(heard, run_truck(action)))
    if RECALL.search(heard) and pending:
        return "recall", speak(noted(heard, recall()))
    if not claude_out():
        try:
            return "claude", voice_phone(heard)
        except OSError as e:
            log("voice server /phone failed: %s" % e)
    return "grok", speak(noted(heard, grok_answer(heard)))


def answer_text(heard, chat=False):
    """(how, the words to say) for what he said: answer()'s path, as text."""
    if not re.search(r"\w", heard):
        return "silence", ""
    action = truck_intent(heard)
    if action:
        return "truck:" + action, noted(heard, run_truck(action))
    if RECALL.search(heard) and pending:
        return "recall", noted(heard, recall())
    if not claude_out():
        try:
            return "claude", voice_text(heard, chat) or "Sorry, I couldn't get you an answer just now."
        except (OSError, ValueError) as e:
            log("voice server /phone/text failed: %s" % e)
    return "grok", noted(heard, grok_answer(heard))


ABBREVIATION = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|etc|No|Mt|Ft|Ave|Inc|Co|approx|e\.g|i\.e|[A-Z])\.$")
SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")


def pieces(text):
    """text cut where its sentences end, a short sentence kept with the one after it, so each
    piece is a sentence or more. The first piece is the first sentence alone, so it plays soonest."""
    sentences = []
    for x in SENTENCE_END.split(" ".join(text.split())):
        if sentences and ABBREVIATION.search(sentences[-1]):
            sentences[-1] += " " + x.strip()
        elif x.strip():
            sentences.append(x.strip())
    if not sentences:
        return [""]
    out = [sentences[0]]
    cur = ""
    for x in sentences[1:]:
        cur = (cur + " " + x).strip()
        if len(cur) >= PIECE_MIN:
            out.append(cur)
            cur = ""
    if cur:
        if len(out) > 1:
            out[-1] += " " + cur
        else:
            out.append(cur)
    return out


streams: dict = {}      # sid -> the streaming answer: {"cond", "wavs", "sent", "done", "at"}


def stream_start(sid, heard, chat=False):
    """Start answering `heard` for the streaming shortcut under its sid. The answer is spoken a
    piece at a time, every piece at once, each kept in order as soon as it is ready. A question
    typed in the app (`chat`) is answered as a chat reply and never voiced: its one piece is a
    moment of silence, and the words go to the app in X-Sunday-Said."""
    job = {"cond": threading.Condition(), "wavs": [], "sent": 0, "done": False, "at": time.time(),
           "how": "", "first": None}
    with lock:
        for old in [k for k, v in streams.items() if time.time() - v["at"] > STREAM_KEEP_S]:
            streams.pop(old, None)
        streams[sid] = job

    def put(i, wav):
        with job["cond"]:
            while len(job["wavs"]) < i + 1:
                job["wavs"].append(None)
            job["wavs"][i] = wav
            job["cond"].notify_all()

    def voice(i, text):
        try:
            wav = speak(text, STREAM_RATE)
        except Exception as e:
            log("stream %s: piece %d not voiced: %s" % (sid, i, e))
            wav = b""
        put(i, wav)

    def work():
        started = time.time()
        try:
            how, said = answer_text(heard, chat)
        except Exception as e:
            log("stream failed: %s: %s" % (type(e).__name__, e))
            how, said = "failed", "Sorry, I couldn't get you an answer just now."
        job["how"] = how
        job["said"] = said
        remember_answer(heard, said, how)
        parts = [""] if chat else pieces(said)
        with job["cond"]:
            job["wavs"] = [None] * len(parts)
            job["count"] = len(parts)
        threads = [threading.Thread(target=voice, args=(i, t), daemon=True) for i, t in enumerate(parts)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with job["cond"]:
            job["done"] = True
            job["cond"].notify_all()
        log("stream %r -> %s in %.1fs, %d piece(s)" % (heard[:80], how, time.time() - started, len(parts)))
    threading.Thread(target=work, daemon=True).start()
    return job


def followups_after(after, wait=0.0):
    """(the follow-ups newer than `after`, the newest n), waiting up to `wait` seconds for one."""
    end = time.time() + min(max(wait, 0.0), FOLLOWUP_WAIT_S)
    while True:
        items = _read_json(FOLLOWUPS).get("items") or []
        newer = [i for i in items if isinstance(i, dict) and int(i.get("n", 0)) > after]
        latest = int(items[-1].get("n", 0)) if items else 0
        if newer or time.time() >= end:
            return newer, latest
        time.sleep(0.5)


def followup_text(n):
    for i in _read_json(FOLLOWUPS).get("items") or []:
        if isinstance(i, dict) and int(i.get("n", 0)) == n:
            return i.get("text") or ""
    return ""


def remember_answer(heard, said, how):
    """The last answer's words, for the phone's widgets (/car/status)."""
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        tmp = STATE / "last-answer.json.tmp"
        tmp.write_text(json.dumps({"heard": heard, "said": said, "how": how, "at": time.time()}))
        tmp.replace(STATE / "last-answer.json")
    except OSError:
        pass


def stream_piece(job, wait):
    """The next unplayed piece's WAV once it is ready, or None when the answer has none left.
    A piece that failed to voice is skipped."""
    end = time.time() + wait
    with job["cond"]:
        while True:
            i = job["sent"]
            count = job.get("count")
            if count is not None and i >= count:
                return None
            if count is not None and i < len(job["wavs"]) and job["wavs"][i] is not None:
                job["sent"] += 1
                if job["wavs"][i]:
                    return job["wavs"][i]
                continue
            left = end - time.time()
            if left <= 0:
                return None
            job["cond"].wait(left)


class Handler(BaseHTTPRequestHandler):
    server_version = "sunday-car"

    def log_message(self, *args):
        pass

    def send(self, code, body, kind="text/plain", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        path = path[4:] if path.startswith("/car/") else path
        if path == "/health":
            return self.send(200, json.dumps({"ok": True}).encode(), "application/json")
        if path not in ("/phone", "/phone/stream", "/phone/next", "/briefing", "/briefing/text", "/briefing/arm", "/status",
                        "/followups", "/followups/audio", "/routine", "/routine/result", "/routine/status",
                        "/truck", "/jobs", "/jobs/stop", "/routines", "/routines/log", "/routines/chat",
                        "/routines/delete", "/home", "/home/stream"):
            return self.send(404, b"not found\n")
        who = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
        now = time.time()
        with lock:
            n, until = strikes.get(who, (0, 0))
            if until > now:
                return self.send(429, b"later\n")
        key = phone_key()
        if not key or not hmac.compare_digest(self.headers.get("X-Sunday-Key", "").encode(), key.encode()):
            with lock:
                n += 1
                strikes[who] = (0, now + SHUT_OUT_S) if n >= BAD_KEYS else (n, 0)
            log("wrong key from %s" % who)
            return self.send(403, b"wrong key\n")
        with lock:
            strikes.pop(who, None)
        q = urllib.parse.parse_qs(query)
        if path == "/status":
            return self.send(200, json.dumps(cached_status()).encode(), "application/json")
        if path in ("/home", "/home/stream"):
            return self.home(path, q)
        if path.startswith("/followups"):
            return self.followups(path, q)
        if path == "/truck":
            return self.truck(q)
        if path.startswith("/jobs"):
            return self.jobs(path, q)
        if path.startswith("/routines"):
            return self.routines(path, q)
        if path.startswith("/routine"):
            return self.routine(path, q)
        if path.startswith("/briefing"):
            return self.briefing(path, q)
        if path != "/phone":
            return self.stream(path, q)
        heard = q.get("text", [""])[0].strip()
        started = time.time()
        try:
            how, wav = answer(heard)
        except Exception as e:
            log("failed: %s: %s" % (type(e).__name__, e))
            return self.send(502, b"sunday failed\n")
        log("phone %r -> %s in %.1fs" % (heard[:80], how, time.time() - started))
        self.send(200, wav, "audio/wav")

    def home(self, path, q):
        """The app's Home tab: the live feed, as one snapshot or as a stream of server-sent events."""
        try:
            fix = (float(q.get("lat", [""])[0]), float(q.get("lon", [""])[0]))
            if abs(fix[0]) <= 90 and abs(fix[1]) <= 180:
                feed().phone_fix(*fix)
        except ValueError:
            pass
        if path == "/home":
            if q.get("compose", [""])[0] == "1":
                feed().compose_now()
            return self.send(200, json.dumps(feed().snapshot()).encode(), "application/json")
        f = feed()
        sub = f.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            first = f.snapshot()
            first["event"] = "feed"
            sub.put(first)
            while True:
                try:
                    item = sub.get(timeout=12)
                    chunk = "event: %s\ndata: %s\n\n" % (item.pop("event", "feed"), json.dumps(item))
                except queue.Empty:
                    chunk = ": ping\n\n"
                self.wfile.write(chunk.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            f.unsubscribe(sub)

    def followups(self, path, q):
        """The Sunday app's follow-ups: what's new, and one's words as sound."""
        def number(name):
            try:
                return float(q.get(name, ["0"])[0] or 0)
            except ValueError:
                return 0.0
        if path == "/followups/audio":
            text = followup_text(int(number("n")))
            if not text:
                return self.send(404, b"no such follow-up\n")
            try:
                return self.send(200, speak(text, STREAM_RATE), "audio/wav")
            except OSError as e:
                log("follow-up not voiced: %s" % e)
                return self.send(502, b"sunday failed\n")
        items, latest = followups_after(int(number("after")), number("wait"))
        return self.send(200, json.dumps({"items": items, "latest": latest}).encode(), "application/json")

    def routine(self, path, q):
        """The truck routine (routine.py): the app's Run Truck Routine action, then its result."""
        def one(name):
            return (q.get(name, [""])[0] or "").strip()

        def number(name, default=None):
            try:
                return float(one(name))
            except ValueError:
                return default
        def header(name):
            try:
                return float(self.headers.get(name, ""))
            except ValueError:
                return None
        wait = number("wait", 20.0)
        if path == "/routine/status":
            return self.send(200, json.dumps(routine.status()).encode(), "application/json")
        if path == "/routine/result":
            out = routine.result(one("id"), wait)
        else:
            # Where the phone is comes in headers, so it never sits in a URL or a log.
            lat, lon = header("X-Sunday-Lat"), header("X-Sunday-Lon")
            phone = (lat, lon) if lat is not None and lon is not None else None
            out = routine.ask(one("slot"), phone, one("test").lower() in ("1", "true", "yes"), wait)
        return self.send(200 if out.get("ok") else 400, json.dumps(out).encode(), "application/json")

    def truck(self, q):
        """A button on the app's Truck screen: the action on the truck, then the status after."""
        action = (q.get("do", [""])[0] or "").strip().lower()
        if action not in TRUCK_BUTTONS:
            return self.send(400, json.dumps({"ok": False, "say": "That isn't something the truck does."}).encode(),
                             "application/json")
        out = truck_out(action)
        body = {"ok": bool(out.get("ok")), "say": out.get("say") or "I couldn't reach the truck.", "action": action,
                "status": cached_status()}
        return self.send(200, json.dumps(body).encode(), "application/json")

    def jobs(self, path, q):
        """The app's Activity screen: the background jobs, and stopping one."""
        if path == "/jobs/stop":
            job = (q.get("id", [""])[0] or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", job):
                return self.send(400, json.dumps({"ok": False, "reason": "no such job"}).encode(), "application/json")
            got = voice_jobs("/jobs/stop?" + urllib.parse.urlencode({"id": job, "tell": "0"}))
        else:
            got = voice_jobs("/jobs")
        return self.send(200, json.dumps(got).encode(), "application/json")

    def routines(self, path, q):
        """The app's Routines screen: every routine on the Core and in Claude, and one's log."""
        if path in ("/routines/chat", "/routines/delete"):
            rid = (q.get("id", [""])[0] or "").strip()
            if not re.fullmatch(r"new|core:[A-Za-z0-9_.-]{1,70}", rid):
                return self.send(400, json.dumps({"ok": False, "reason": "no such routine"}).encode(), "application/json")
            want = {"id": rid}
            if path == "/routines/chat":
                want.update(text=(q.get("text", [""])[0] or "")[:2000], reset=q.get("reset", [""])[0])
            got = voice_get(path + "?" + urllib.parse.urlencode(want), "routine change", timeout=170)
            return self.send(200, json.dumps(got).encode(), "application/json")
        if path == "/routines/log":
            rid = (q.get("id", [""])[0] or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9:_.-]{1,80}", rid):
                return self.send(400, json.dumps({"ok": False, "reason": "no such routine"}).encode(), "application/json")
            got = voice_get("/routines/log?" + urllib.parse.urlencode({"id": rid}), "routines log")
        else:
            got = voice_get("/routines", "routines")
        return self.send(200, json.dumps(got).encode(), "application/json")

    def briefing(self, path, q):
        """Arm on CarPlay, speak when Driving Focus asks, or return the words as text."""
        force = q.get("force", [""])[0].lower() in ("1", "true", "yes")
        started = time.time()
        if path == "/briefing/arm":
            try:
                result = briefing.arm_briefing()
            except Exception as e:
                log("briefing/arm failed: %s: %s" % (type(e).__name__, e))
                return self.send(502, b"sunday failed\n")
            said = result.get("said") or ""
            log("briefing/arm %d word(s) in %.1fs" % (len(said.split()), time.time() - started))
            body = json.dumps({"ok": True, "armed": True, "said": said, "skipped": ""}).encode()
            return self.send(200, body, "application/json")
        try:
            result = briefing.build_briefing(force=force)
        except Exception as e:
            log("briefing failed: %s: %s" % (type(e).__name__, e))
            return self.send(502, b"sunday failed\n")
        said, skipped = result.get("said") or "", result.get("skipped") or ""
        if path == "/briefing/text":
            log("briefing/text skipped=%s %d word(s) in %.1fs" % (
                skipped or "no", len(said.split()), time.time() - started))
            body = json.dumps({"ok": True, "said": said, "skipped": skipped}).encode()
            return self.send(200, body, "application/json")
        if skipped or not said.strip():
            log("briefing skipped=%s in %.1fs" % (skipped or "empty", time.time() - started))
            return self.send(200, briefing.silent_wav(), "audio/wav")
        try:
            wav = speak(said, STREAM_RATE)
        except OSError as e:
            log("briefing not voiced: %s" % e)
            return self.send(502, b"sunday failed\n")
        briefing.mark_briefing()
        log("briefing %d word(s) in %.1fs" % (len(said.split()), time.time() - started))
        self.send(200, wav, "audio/wav")

    def stream(self, path, q):
        """The streaming shortcut: /phone/stream starts the answer and sends its first piece,
        /phone/next each piece after it, then "done"."""
        # The shortcut's random number, however its locale writes it ("123,456,789" or "123456789").
        sid = re.sub(r"\W", "", q.get("sid", [""])[0])[:40]
        if not sid:
            return self.send(400, b"no sid\n")
        if path == "/phone/stream":
            started = time.time()
            job = stream_start(sid, q.get("text", [""])[0].strip(), chat=q.get("chat", [""])[0] == "1")
            wav = stream_piece(job, STREAM_WAIT_S + 20)
            log("stream first piece in %.1fs" % (time.time() - started))
            said = {"X-Sunday-Said": urllib.parse.quote(job.get("said") or "")}
            if not wav:
                # The shortcut plays this one whatever it is, so it is always sound.
                try:
                    wav = speak("Sorry, I couldn't get you an answer just now.", STREAM_RATE)
                except OSError as e:
                    log("stream %s: no first piece: %s" % (sid, e))
                    return self.send(502, b"sunday failed\n")
            return self.send(200, wav, "audio/wav", said)
        with lock:
            job = streams.get(sid)
        wav = stream_piece(job, STREAM_WAIT_S) if job else None
        if wav:
            return self.send(200, wav, "audio/wav")
        with lock:
            if streams.get(sid) is job and job and job["done"]:
                streams.pop(sid, None)
        self.send(200, STREAM_DONE)


def selftest():
    fails = 0
    fails += briefing.selftest(verbose=False)

    def check(what, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print("%s %s: %r (wanted %r)" % ("ok  " if ok else "FAIL", what, got, want))

    for said, want in [
        ("Start the truck", "start"), ("Sunday, remote start", "start"), ("warm up the truck", "start"),
        ("Can you lock the truck?", "lock"), ("lock my doors", "lock"), ("Unlock the truck.", "unlock"),
        ("turn the truck off", "stop"), ("Shut off the engine", "stop"), ("honk the horn", "horn"),
        ("Find my truck", "horn"), ("Is the truck locked?", "status"), ("did I lock the truck", "status"),
        ("how much gas is in the truck", "status"), ("How do I lock the truck from the app", ""),
        ("What time is it", ""), ("Start a timer for ten minutes", ""), ("unlock my phone", ""),
        ("What's the weather tomorrow", ""), ("Sunday, what's the truck's range?", "status"),
        ("Check the truck status", "status"), ("Is my truck running right now", "status"),
        ("You need to build a system better aimed at tracking my truck status/variables. You seem to always be "
         "guessing.", ""),
        ("Why does the truck status keep saying unknown", ""), ("I didn't ask for a current reading", ""),
    ]:
        check("intent of %r" % said, truck_intent(said), want)
    global FALLBACK_LOG
    import tempfile
    saved = FALLBACK_LOG
    with tempfile.TemporaryDirectory() as d:
        FALLBACK_LOG = Path(d) / "log"
        t = time.strftime("%Y-%m-%dT%H:%M:%S-0600")
        FALLBACK_LOG.write_text("%s  backend=claude exit=1 cwd=/x (limit; answer turn, not sent to Grok Bot)\n" % t)
        check("a fresh limit refusal means Claude is out", claude_out(), True)
        FALLBACK_LOG.write_text(FALLBACK_LOG.read_text() + "%s  backend=claude exit=0 cwd=/x\n" % t)
        check("a success after it means Claude is back", claude_out(), False)
        FALLBACK_LOG.write_text("%s  backend=grokbot-start reason=\"Claude's usage limit (seen by sunday-car)\" cwd=/x\n"
                                "%s  backend=grokbot exit=0 cwd=/x answer=/x seconds=30\n" % (t, t))
        claude_state.update(out=False, at=time.time(), why="")
        check("the gateway's own handoffs say nothing about Claude", claude_out(), False)
        base = time.mktime((2026, 11, 10, 19, 0, 0, 0, 0, -1))
        check("reset with a date", limit_reset("You've hit your weekly limit · resets Nov 12, 6pm (America/Chicago)", base),
              time.mktime((2026, 11, 12, 18, 0, 0, 0, 0, -1)))
        check("reset with 'at'", limit_reset("hit your weekly limit · resets Nov 12 at 6pm (America/Chicago)", base),
              time.mktime((2026, 11, 12, 18, 0, 0, 0, 0, -1)))
        check("reset with only a time", limit_reset("hit your limit · resets 3am", base),
              time.mktime((2026, 11, 11, 3, 0, 0, 0, 0, -1)))
        check("no reset named", limit_reset("hit your weekly limit", base), None)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S-0600", time.localtime(base))
        FALLBACK_LOG.write_text('%s  backend=grokbot-start reason="You\'ve hit your weekly limit · resets Nov 12, 6pm '
                                '(America/Chicago) (seen by sunday-car)" cwd=/x\n' % stamp)
        check("a refusal holds until its reset", claude_out(base + 60), True)
        check("and carries its sentence on", "resets Nov 12, 6pm" in claude_state["why"], True)
        claude_state.update(out=False, at=base + 86400 * 3, why="")
        check("past its reset, Claude is asked again", claude_out(time.mktime((2026, 11, 12, 18, 5, 0, 0, 0, -1))), False)
    FALLBACK_LOG = saved
    for text, want in [
        ("It's Tuesday.", ["It's Tuesday."]),
        ("", [""]),
        ("The truck is off and not locked. About 400 miles of range. That's from its last report, about 21 hours ago.",
         ["The truck is off and not locked.",
          "About 400 miles of range. That's from its last report, about 21 hours ago."]),
        ("Yes. It's 5 o'clock. Dinner is at 6.", ["Yes.", "It's 5 o'clock. Dinner is at 6."]),
        ("It costs $3.50 at Dr. Smith's. That's all.", ["It costs $3.50 at Dr. Smith's.", "That's all."]),
    ]:
        check("pieces of %r" % text[:40], pieces(text), want)
    # A streaming answer: the first sentence comes alone and first, even when it takes longest to
    # voice, the rest after it in order, then nothing.
    global answer_text, speak, remember_answer
    saved_answer, saved_speak, saved_remember = answer_text, speak, remember_answer
    remember_answer = lambda *a: None   # a test answer is not his last answer
    answer_text = lambda heard, chat=False: ("test", "Yes. It's five o'clock and the truck is locked. Dinner is at six tonight, "
                                         "at the usual place.")
    speak = lambda text, rate=None: (time.sleep(0.3 if text == "Yes." else 0.05), text.encode())[1]
    job = stream_start("selftest", "What time is it?")
    got = [stream_piece(job, 5), stream_piece(job, 5), stream_piece(job, 5)]
    check("a streaming answer's pieces, in order", got,
          [b"Yes.", b"It's five o'clock and the truck is locked. Dinner is at six tonight, at the usual place.", None])
    answer_text, speak, remember_answer = saved_answer, saved_speak, saved_remember
    streams.clear()
    check("markdown and status lines are not spoken", clean("**Yes.** It's 5 o'clock.\nROUTINE-STATUS: ok"),
          "Yes. It's 5 o'clock.")
    print("all clear" if not fails else "%d failure(s)" % fails)
    return 1 if fails else 0


_feed = None
_feed_lock = threading.Lock()


def feed():
    """The Home tab's live feed, started the first time it's asked for."""
    global _feed
    with _feed_lock:
        if _feed is None:
            _feed = home_feed.Feed(
                status_fn=cached_status, jobs_fn=lambda: voice_jobs("/jobs"),
                routine_fn=routine.status, places_fn=routine.places,
                calendar_fn=lambda: briefing.calendar_events(2),
                mail_fn=lambda: briefing.important_mail([]), log=log)
            _feed.start()
        return _feed


def main():
    if sys.argv[1:2] == ["--selftest"]:
        return selftest()
    STATE.mkdir(parents=True, exist_ok=True)
    feed()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.daemon_threads = True
    log("listening on 127.0.0.1:%d" % PORT)
    srv.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
