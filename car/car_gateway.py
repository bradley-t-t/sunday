#!/usr/bin/env python3
"""The car gateway: Sunday from the iPhone anywhere, the truck included. Tailscale Funnel carries
https://<pi>.ts.net/car to 127.0.0.1:8795 here.

Every route but /health needs the voice server's phone key (~/voice-assistant/data/phone_key) in
X-Sunday-Key. Funnel hands every request over from 127.0.0.1, so the address is never trusted, and
an address that sends a wrong key BAD_KEYS times is shut out for SHUT_OUT_S. A truck command
("start the truck", "is the truck locked") runs truck.py with no model; any other question goes to
the voice server's /phone. Every route may also be asked without the /car prefix.

    GET /phone?text=<q>                    the answer as one WAV (the Sunday shortcut)
    GET /phone/stream?sid=<n>&text=<q>     the first sentence's WAV, words in X-Sunday-Said; &chat=1
                                           is a typed question: answered as a chat reply, never voiced
    GET /phone/next?sid=<n>                the next piece's WAV, or the text "done" once there is none
    GET /briefing/arm                      CarPlay connected: arm the briefing and prepare its words
    GET /briefing                          the briefing as a WAV (silence unless armed); ?force=1
    GET /briefing/text                     the same words as JSON {said, skipped}
    GET /status                            the widgets' JSON, from files on the Pi only
    GET /home, /home/stream                the app's Home feed, as JSON or server-sent events
    GET /followups?after=<n>&wait=<s>      follow-ups newer than n, waiting up to 25 s for one
    GET /followups/audio?n=<n>             one follow-up's words as a WAV
    GET /routine?slot=morning|evening&wait=<s>[&test=1]   a truck routine run (routine.py), with
                                           the phone's place in X-Sunday-Lat and X-Sunday-Lon
    GET /routine/result?id=<run>&wait=<s>, /routine/status
    GET /truck?do=start|stop|lock|unlock|horn|status     {"ok", "say", "action", "status"}
    GET /jobs, /jobs/stop?id=<job>         the voice server's background jobs
    GET /routines, /routines/log?id=, /routines/chat?id=<id|new>[&text=][&reset=1], /routines/delete?id=
    GET /health

    car_gateway.py                 serve
    car_gateway.py --selftest      offline checks, the briefing's included
"""
import hmac
import json
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import briefing
import home_feed
import routine
from car_common import (BRIEFING_FILE, DRIVE_RECENT_S, REMOTE_START_S, STATE, TRUCK_EVENTS, TRUCK_STATUS, VOICE,
                    VOICE_DATA, ask_truck, log, read_json, write_json)

PORT = 8795
PHONE_KEY = VOICE_DATA / "phone_key"
FOLLOWUPS = VOICE_DATA / "followups.json"      # the voice server's followups.py writes it
FOLLOWUP_WAIT_S = 25    # the longest /followups holds a request open waiting for a new one

STREAM_WAIT_S = 50      # the phone drops a request that sends nothing for about a minute
BAD_KEYS = 5            # wrong keys from one address before it is shut out ...
SHUT_OUT_S = 900        # ... for this long

TRUCK_WORD = r"(?:truck|ram|car|pickup)"
# Words that come before a command without changing it ("also start my truck").
LEAD = re.compile(r"^(?:(?:hey|ok|okay|sunday|please|also|and|then|now|oh|can you|could you|would you|go ahead and|"
                  r"i need you to|i want you to)[\s,]+)+", re.I)
# Each command, the status check included, must be the whole question's head: a sentence that
# only mentions the truck's status goes to Claude.
COMMANDS = [
    ("unlock", re.compile(r"^unlock\b.*\b(?:%s|doors?)\b" % TRUCK_WORD, re.I)),
    ("lock", re.compile(r"^lock\b.*\b(?:%s|doors?)\b" % TRUCK_WORD, re.I)),
    ("stop", re.compile(r"^(?:turn off|shut off|shut down|stop|kill|cancel)\b.*\b(?:%s|engine|remote start)\b"
                        r"|^turn (?:the |my )?%s off\b" % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("start", re.compile(r"^(?:start|remote start|warm up|cool down|turn on|fire up)\b.*\b(?:%s|engine)\b"
                         r"|^remote start\b|^turn (?:the |my )?%s on\b" % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("horn", re.compile(r"^(?:honk|sound|beep|flash)\b.*\b(?:horn|lights|%s)\b|^find my %s\b"
                        % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("status", re.compile(r"^(?:is|are)\b.*\b(?:%s|doors?)\b.*\b(?:locked|unlocked|running|on|off)\b"
                          r"|^did i lock\b.*\b(?:%s|doors?)\b"
                          r"|^(?:(?:what(?:'s| is)|how(?:'s| is)|check|get|give me|tell me|read me)\s+)?"
                          r"(?:the |my )?%s(?:'s)? (?:status|range|fuel|gas)(?: level)?(?: now| right now)?$"
                          r"|^(?:tell me )?how much (?:gas|fuel|range)\b.*\b%s\b"
                          % (TRUCK_WORD, TRUCK_WORD, TRUCK_WORD, TRUCK_WORD), re.I)),
]

STREAM_KEEP_S = 600     # how long an unfinished streaming answer is kept for its next pieces
STREAM_RATE = 24000     # the pieces' rate: both voices are made at 24 kHz, so nothing is lost
STREAM_DONE = b"done"   # what /phone/next says once the answer has no pieces left
PIECE_MIN = 60          # a sentence shorter than this goes with the next, so short ones aren't a gap each

lock = threading.Lock()
strikes: dict = {}
NO_ANSWER = "Sorry, I couldn't get you an answer just now."
NO_TRUCK = "I couldn't reach the truck."


def phone_key():
    try:
        return PHONE_KEY.read_text().strip()
    except OSError:
        return ""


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
    truck = read_json(TRUCK_STATUS)
    events = read_json(TRUCK_EVENTS).get("events") or []
    brief = read_json(BRIEFING_FILE)
    last_cmd = widget_command(events[-1] if events else None, brief)
    keep = ("say", "locked", "ignition_on", "range_miles", "low_tires", "at", "hours_old")
    shown = {k: truck.get(k) for k in keep} if truck else None
    # A read older than a remote start's cycle can't say the engine is on now.
    if shown and shown.get("ignition_on") and time.time() - float(shown.get("at") or 0) > REMOTE_START_S:
        shown["ignition_on"] = None
        shown["say"] = ""
    return {
        "ok": True,
        "at": time.time(),
        "truck": shown,
        "last_command": last_cmd,
        "briefing": {"said": brief.get("said") or "", "at": brief.get("last") or 0} if brief else None,
        "last_answer": read_json(STATE / "last-answer.json") or None,
    }


def truck_intent(heard):
    """The truck command in what he said, or ''. Commands must lead the sentence, so a
    question that merely mentions locking ("how do I lock it from the app") is a question."""
    text = LEAD.sub("", heard.strip().rstrip(".?!")).strip()
    for name, pattern in COMMANDS:
        if pattern.search(text):
            return name
    return ""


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
    out = ask_truck(action, 55) or {"ok": False, "say": NO_TRUCK}
    log("truck %s -> ok=%s %s" % (action, out.get("ok"), out.get("error", "")))
    return out


def run_truck(action):
    return truck_out(action).get("say") or NO_TRUCK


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


def noted(heard, said):
    """`said`, once the exchange is in Sunday's conversation (the voice server's /phone/note): a
    question answered here never reached the voice server, which would answer the next one as if
    it had never been asked."""
    if heard and said:
        q = urllib.parse.urlencode({"heard": heard, "said": said})
        try:
            req = urllib.request.Request(VOICE + "/phone/note?" + q, headers={"X-Sunday-Key": phone_key()})
            with urllib.request.urlopen(req, timeout=5) as r:
                r.read()
        except OSError as e:
            log("exchange not kept in the conversation: %s" % e)
    return said


def answer(heard):
    """(how, WAV) for what he said."""
    if not re.search(r"\w", heard):
        return "silence", speak("")
    action = truck_intent(heard)
    if action:
        return "truck:" + action, speak(noted(heard, run_truck(action)))
    try:
        return "claude", voice_phone(heard)
    except OSError as e:
        log("voice server /phone failed: %s" % e)
    return "failed", speak(NO_ANSWER)


def answer_text(heard, chat=False):
    """(how, the words to say) for what he said: answer()'s path, as text."""
    if not re.search(r"\w", heard):
        return "silence", ""
    action = truck_intent(heard)
    if action:
        return "truck:" + action, noted(heard, run_truck(action))
    try:
        return "claude", voice_text(heard, chat) or NO_ANSWER
    except (OSError, ValueError) as e:
        log("voice server /phone/text failed: %s" % e)
    return "failed", NO_ANSWER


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


streams: dict = {}      # sid -> the streaming answer: {"cond", "wavs", "count", "sent", "done", "at", "said"}


def stream_start(sid, heard, chat=False):
    """Start answering `heard` for the streaming shortcut under its sid. The answer is spoken a
    piece at a time, every piece at once, each kept in order as soon as it is ready. A question
    typed in the app (`chat`) is answered as a chat reply and never voiced: its one piece is a
    moment of silence, and the words go to the app in X-Sunday-Said."""
    job = {"cond": threading.Condition(), "wavs": [], "sent": 0, "done": False, "at": time.time()}
    with lock:
        for old in [k for k, v in streams.items() if time.time() - v["at"] > STREAM_KEEP_S]:
            streams.pop(old, None)
        streams[sid] = job

    def voice(i, text):
        try:
            wav = speak(text, STREAM_RATE)
        except Exception as e:
            log("stream %s: piece %d not voiced: %s" % (sid, i, e))
            wav = b""
        with job["cond"]:
            job["wavs"][i] = wav
            job["cond"].notify_all()

    def work():
        started = time.time()
        try:
            how, said = answer_text(heard, chat)
        except Exception as e:
            log("stream failed: %s: %s" % (type(e).__name__, e))
            how, said = "failed", NO_ANSWER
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
        items = read_json(FOLLOWUPS).get("items") or []
        newer = [i for i in items if isinstance(i, dict) and int(i.get("n", 0)) > after]
        latest = int(items[-1].get("n", 0)) if items else 0
        if newer or time.time() >= end:
            return newer, latest
        time.sleep(0.5)


def followup_text(n):
    for i in read_json(FOLLOWUPS).get("items") or []:
        if isinstance(i, dict) and int(i.get("n", 0)) == n:
            return i.get("text") or ""
    return ""


def remember_answer(heard, said, how):
    """The last answer's words, for the phone's widgets (/car/status)."""
    try:
        write_json(STATE / "last-answer.json", {"heard": heard, "said": said, "how": how, "at": time.time()})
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
        if path == "/home":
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
        body = {"ok": bool(out.get("ok")), "say": out.get("say") or NO_TRUCK, "action": action,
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
                    wav = speak(NO_ANSWER, STREAM_RATE)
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
    # The first sentence comes alone and first, even when it takes longest to voice, the rest
    # after it in order, then nothing.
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
                routine_fn=routine.status,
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
