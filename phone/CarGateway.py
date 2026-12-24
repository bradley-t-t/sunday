#!/usr/bin/env python3
"""The phone's gateway to Sunday and the truck, reached through Tailscale Funnel at /car on port 8795.
Every route but /health needs the phone key in X-Sunday-Key; Funnel hides the caller's address, so it is never trusted."""
import hmac
import io
import json
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from services.briefings import BriefingService as briefing
from services.briefings import BriefingSourceService as briefing_sources
from services.chats import LocalChatService as chats
from services.devices import DeviceLinkService as devices
from services.feeds import HomeFeedService as home_feed
import CarRoutine as routine
from utils.cars.CarUtility import (BRIEFING_FILE, DRIVE_RECENT_S, REMOTE_START_S, STATE, TRUCK_EVENTS, TRUCK_STATUS,
                    VOICE_DATA, ask_truck, log, read_json, voice_json, voice_request, voice_words, write_json)

PORT = 8795
PHONE_KEY = VOICE_DATA / "phone_key"
FOLLOWUPS = VOICE_DATA / "followups.json"      # the voice server's FollowUpService.py writes it
FOLLOWUP_WAIT_S = 25    # the longest /followups holds a request open waiting for a new one

STREAM_WAIT_S = 50      # the phone drops a request that sends nothing for about a minute
MESSAGE_MAX = 4_000_000   # bytes in one chat message
CLIP_MAX = 600_000      # bytes in one dictated clip ...
CLIP_MAX_S = 15         # ... and its seconds, the voice server's own limit
CLIP_RATE = 16000
DICTATE_WAIT_S = 25     # the desktop gives up on a call after 30
BAD_KEYS = 5            # wrong keys from one address before it is shut out ...
SHUT_OUT_S = 900        # ... for this long

TRUCK_WORD = r"(?:truck|ram|car|pickup)"
# Words that come before a command without changing it ("also start the truck").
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

# The shortcut can pick up the speaker's side of a phone call. Such a line is answered here at once, without
# the voice server, and its timed line is marked " (overheard)" so the answer-speed measure skips it.
OVERHEARD = "You're on a call, so I'll stay out of it."
CALL_GREETING = re.compile(r"\bhow (?:can|may) (?:i|we) help(?: you)?\b|\bthank you for calling\b|\byou'?ve reached\b",
                           re.I)
SAID_TO_OTHERS = {"sir", "ma'am", "maam"}
ACKS = {"okay", "ok", "k", "alright", "right", "cool", "thanks", "thank", "you", "got", "it", "sure", "yeah",
        "yep", "yes", "no", "nope", "nah", "fine", "good", "great", "perfect", "awesome", "nice", "uh", "um", "huh",
        "mm", "mhm", "hmm", "oh", "so", "well", "and"}
ASKED_WITHIN_S = 120    # a bare "yes" this soon after Sunday asked something answers her


def phone_key():
    try:
        return PHONE_KEY.read_text().strip()
    except OSError:
        return ""


def widget_command(cmd, brief, now=None):
    """The last command for the widgets. A remote start counts as running only for its 15-minute cycle
    or while driven; after that the widget shows "off" at the time it shut off."""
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
    """The widgets' data, from files on the Pi only. It never runs TruckService.py, so it never asks
    Uconnect or wakes the truck."""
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


def overheard(heard):
    """Why `heard` is his talk with someone else rather than a question for Sunday, or ''."""
    words = re.findall(r"[a-z0-9']+", heard.lower())
    if not words or "sunday" in words:
        return ""
    if CALL_GREETING.search(heard):
        return "a call greeting"
    if SAID_TO_OTHERS & set(words):
        return "said to someone else"
    if len(words) <= 3 and all(w in ACKS for w in words):
        last = read_json(STATE / "last-answer.json") or {}
        asked = (last.get("said") or "").rstrip().endswith("?") and time.time() - float(last.get("at") or 0) <= ASKED_WITHIN_S
        if not asked:
            return "an acknowledgement with nothing asked"
    return ""


def truck_intent(heard):
    """The truck command in what the speaker said, or ''. Commands must lead the sentence, so a
    question that merely mentions locking ("how do I lock it from the app") is a question."""
    text = LEAD.sub("", heard.strip().rstrip(".?!")).strip()
    for name, pattern in COMMANDS:
        if pattern.search(text):
            return name
    return ""


def speak(text, rate=None):
    """text as the WAV the phone plays, in the voice the voice server answers in."""
    q = {"text": text, **({"rate": rate} if rate else {})}
    return voice_request("/speak", q, timeout=40, key=phone_key())


def voice_phone(heard):
    """The voice server's own /phone answer: its WAV, unchanged."""
    return voice_request("/phone", {"text": heard}, timeout=80, key=phone_key())


def voice_text(heard):
    """The voice server's own /phone answer as text (/phone/text), to speak a piece at a time."""
    return json.loads(voice_request("/phone/text", {"text": heard}, timeout=80, key=phone_key()).decode()).get("said", "")


def run_truck(action):
    """What TruckService.py says of one action."""
    out = ask_truck(action, 55) or {"ok": False}
    log("truck %s -> ok=%s %s" % (action, out.get("ok"), out.get("error", "")))
    return out.get("say") or NO_TRUCK


def noted(heard, said):
    """Return `said` after logging the exchange to the voice server (/phone/note), so its next answer
    knows this question was asked."""
    if heard and said:
        try:
            voice_request("/phone/note", {"heard": heard, "said": said}, timeout=5, key=phone_key())
        except OSError as e:
            log("exchange not kept in the conversation: %s" % e)
    return said


def answer(heard):
    """(how, WAV) for what the speaker said."""
    if not re.search(r"\w", heard):
        return "silence", speak("")
    action = truck_intent(heard)
    if action:
        return "truck:" + action, speak(noted(heard, run_truck(action)))
    why = overheard(heard)
    if why:
        log("phone %r is %s: not asked of Sunday" % (heard[:80], why))
        return "overheard", speak(OVERHEARD)
    try:
        return "claude", voice_phone(heard)
    except OSError as e:
        log("voice server /phone failed: %s" % e)
    return "failed", speak(NO_ANSWER)


def answer_text(heard):
    """(how, the words to say) for what the speaker said: answer()'s path, as text."""
    if not re.search(r"\w", heard):
        return "silence", ""
    action = truck_intent(heard)
    if action:
        return "truck:" + action, noted(heard, run_truck(action))
    why = overheard(heard)
    if why:
        log("phone %r is %s: not asked of Sunday" % (heard[:80], why))
        return "overheard", OVERHEARD
    try:
        return "claude", voice_text(heard) or NO_ANSWER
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


def stream_start(sid, heard, mark=""):
    """Start answering `heard` for the streaming shortcut, one WAV piece at a time in order."""
    job = {"cond": threading.Condition(), "wavs": [], "sent": 0, "done": False, "at": time.time()}
    with lock:
        for old in [k for k, v in streams.items() if time.time() - v["at"] > STREAM_KEEP_S]:
            streams.pop(old, None)
        streams[sid] = job

    def voice(i, text):
        try:
            wav = speak(text, STREAM_RATE)
        except Exception as e:
            log("stream %s: piece %d not voiced: %s\n%s" % (sid, i, e, traceback.format_exc()))
            wav = b""
        with job["cond"]:
            job["wavs"][i] = wav
            job["cond"].notify_all()

    def work():
        started = time.time()
        try:
            how, said = answer_text(heard)
        except Exception as e:
            log("stream failed: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
            how, said = "failed", NO_ANSWER
        job["said"], job["how"] = said, how
        remember_answer(heard, said, how)
        parts = pieces(said)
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
        log("stream %r -> %s%s in %.1fs, %d piece(s)"
            % (heard[:80], how, mark, time.time() - started, len(parts)))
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


def clip_pcm(body):
    """The samples of a dictated clip. Raises ValueError unless it is 16 kHz mono 16-bit WAV."""
    try:
        with wave.open(io.BytesIO(body)) as w:
            form = (w.getframerate(), w.getnchannels(), w.getsampwidth())
            pcm = w.readframes(w.getnframes())
    except (wave.Error, EOFError, RuntimeError) as e:      # RuntimeError: a chunk's size is wrong
        raise ValueError("not a WAV") from e
    if form != (CLIP_RATE, 1, 2) or not pcm or len(pcm) % 2:
        raise ValueError("not 16 kHz mono 16-bit")
    return pcm


def arg(q, name):
    """One field of a parsed query, stripped, or ''."""
    return (q.get(name, [""])[0] or "").strip()


class Handler(BaseHTTPRequestHandler):
    server_version = "sunday-phone"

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

    def send_json(self, data, code=200):
        self.send(code, json.dumps(data).encode(), "application/json")

    def asked_mark(self):
        """What a timed line says about where the question came from: nothing for the phone and the
        truck, which reach this gateway only through the Funnel and so carry a forwarded address, and
        " (local probe)" for a call made on this machine. The answer-speed measure reads those lines
        and counts the unmarked ones, so a test run here is never mistaken for an answer anyone heard."""
        return "" if self.headers.get("X-Forwarded-For") else " (local probe)"

    def admitted(self):
        """True when the request carries the phone key. Otherwise the refusal has been sent."""
        who = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
        now = time.time()
        with lock:
            n, until = strikes.get(who, (0, 0))
        if until > now:
            self.send(429, b"later\n")
            return False
        key = phone_key()
        if not key or not hmac.compare_digest(self.headers.get("X-Sunday-Key", "").encode(), key.encode()):
            with lock:
                n = strikes.get(who, (0, 0))[0] + 1
                strikes[who] = (0, now + SHUT_OUT_S) if n >= BAD_KEYS else (n, 0)
            log("wrong key from %s" % who)
            self.send(403, b"wrong key\n")
            return False
        with lock:
            strikes.pop(who, None)
        return True

    def do_POST(self):
        """The chats: what is said comes in the body, so it never sits in a URL or a log."""
        path = self.path.partition("?")[0]
        path = path[4:] if path.startswith("/car/") else path
        if path not in ("/chat/open", "/chat/delete", "/chat/send", "/chat/stop", "/chat/wake", "/chat/file",
                        "/chat/begin", "/chat/push", "/chat/finish", "/chat/import",
                        "/chat/dictate", "/chat/dictating", "/devices/do"):
            return self.send(404, b"not found\n")
        if not self.admitted():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= MESSAGE_MAX:
                return self.send(413, b"too long\n")
            body = self.rfile.read(size)
            if path == "/chat/dictate":
                return self.dictate(body)
            body = json.loads(body)
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError:
            return self.send(400, b"not a message\n")
        if path == "/devices/do":
            return self.device(str(body.get("tool") or ""), body.get("arguments"))
        try:
            if path == "/chat/open":
                return self.send_json(chats.open_chat(str(body.get("id") or "")))
            if path == "/chat/delete":
                return self.send_json(chats.delete(str(body.get("id") or "")))
            if path == "/chat/wake":
                return self.send_json({"ok": True, "reply": chats.send({k: body.get(k) for k in ("model", "private")}, "wake")})
            if path == "/chat/file":
                found = chats.read_file(str(body.get("id") or ""), str(body.get("file") or ""))
                if found is None:
                    return self.send(404, b"no such file\n")
                return self.send(200, found, "application/octet-stream")
            if path == "/chat/stop":
                chats.stop(str(body.get("reply") or ""))
                return self.send_json({"ok": True})
            if path == "/chat/dictating":
                return self.send_json(voice_json("/dictating", {"s": body.get("s")}, timeout=10, key=phone_key()))
            if path == "/chat/push":
                return self.send_json(chats.push(body))
            if path == "/chat/finish":
                return self.send_json({"ok": True}) if chats.finish(body) else self.send(404, b"no such chat\n")
            if path == "/chat/import":
                return self.send_json(chats.take(body))
            if not str(body.get("text") or "").strip():
                return self.send(400, b"no text\n")
            if path == "/chat/begin":
                return self.send_json(chats.begin(body))
            return self.send_json({"ok": True, "reply": chats.send(body)})
        except chats.Busy:
            return self.send(409, b"being answered\n")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            log("%s failed: %s" % (path, type(e).__name__))
            return self.send(502, b"sunday failed\n")

    def dictate(self, clip):
        """A dictated clip's words. Neither the sound nor the words are logged or kept."""
        if len(clip) > CLIP_MAX:
            return self.send(413, b"too long\n")
        try:
            pcm = clip_pcm(clip)
        except ValueError:
            return self.send(400, b"not 16 kHz mono 16-bit WAV\n")
        if len(pcm) > CLIP_MAX_S * CLIP_RATE * 2:
            return self.send(413, b"too long\n")
        try:
            text = voice_words(pcm, timeout=DICTATE_WAIT_S, key=phone_key())
        except (OSError, ValueError) as e:
            log("/chat/dictate failed: %s" % type(e).__name__)
            return self.send(502, b"sunday failed\n")
        self.send_json({"text": text})

    def device(self, tool, arguments=None):
        """One call to the device manager for a remote. What it was asked to type or show is never logged."""
        try:
            return self.send_json(devices.call(tool, arguments))
        except devices.Refused:
            return self.send(400, b"not a device call\n")
        except (OSError, ValueError, KeyError, IndexError) as e:
            log("devices %s failed: %s" % (tool, type(e).__name__))
            return self.send(502, b"the devices failed\n")

    def chat_events(self, q):
        """One reply as server-sent events, each numbered so a phone can come back for the rest."""
        try:
            after = max(0, int(arg(q, "after") or 0))
        except ValueError:
            after = 0
        lines = chats.follow(arg(q, "reply"), after)
        if lines is None:
            return self.send(404, b"no such reply\n")
        self.start_events()
        try:
            for item in lines:
                chunk = ": ping\n\n" if item is None else "id: %d\ndata: %s\n\n" % (item[0], json.dumps(item[1]))
                self.wfile.write(chunk.encode())
                self.wfile.flush()
        except OSError:
            pass

    def start_events(self):
        """The headers of a stream of server-sent events."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        path, _, query = self.path.partition("?")
        path = path[4:] if path.startswith("/car/") else path
        if path == "/health":
            return self.send_json({"ok": True})
        if path not in ("/phone", "/phone/stream", "/phone/next", "/briefing", "/briefing/text", "/briefing/arm", "/status",
                        "/followups", "/followups/audio", "/routine", "/routine/result", "/routines", "/home/stream",
                        "/chat/list", "/chat/events", "/devices"):
            return self.send(404, b"not found\n")
        if not self.admitted():
            return
        q = urllib.parse.parse_qs(query)
        if path == "/status":
            return self.send_json(cached_status())
        if path == "/home/stream":
            return self.home()
        if path == "/chat/events":
            return self.chat_events(q)
        if path == "/devices":
            return self.device("list_devices", {"status": arg(q, "status") != "0"})
        if path == "/chat/list":
            try:
                return self.send_json(chats.list_chats())
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                log("the chats not read: %s" % e)
                return self.send(502, b"sunday failed\n")
        if path.startswith("/followups"):
            return self.followups(path, q)
        if path == "/routines":
            return self.routines()
        if path.startswith("/routine"):
            return self.routine(path, q)
        if path.startswith("/briefing"):
            return self.briefing(path, q)
        if path != "/phone":
            return self.stream(path, q)
        heard = arg(q, "text")
        started = time.time()
        try:
            how, wav = answer(heard)
        except Exception as e:
            log("failed: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
            return self.send(502, b"sunday failed\n")
        mark = self.asked_mark() + (" (overheard)" if how == "overheard" else "")
        log("phone %r -> %s%s in %.1fs" % (heard[:80], how, mark, time.time() - started))
        self.send(200, wav, "audio/wav")

    def home(self):
        """The app's live picture, as a stream of server-sent events."""
        f = feed()
        sub = f.subscribe()
        try:
            self.start_events()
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
        return self.send_json({"items": items, "latest": latest})

    def routine(self, path, q):
        """The truck routine (CarRoutine.py): the app's Run Truck Routine action, then its result."""
        def number(name, default=None):
            try:
                return float(arg(q, name))
            except ValueError:
                return default

        def header(name):
            try:
                return float(self.headers.get(name, ""))
            except ValueError:
                return None
        wait = number("wait", 20.0)
        if path == "/routine/result":
            out = routine.result(arg(q, "id"), wait)
        else:
            # Where the phone is comes in headers, so it never sits in a URL or a log.
            lat, lon = header("X-Sunday-Lat"), header("X-Sunday-Lon")
            phone = (lat, lon) if lat is not None and lon is not None else None
            out = routine.ask(arg(q, "slot"), phone, arg(q, "test").lower() in ("1", "true", "yes"), wait)
        return self.send_json(out, 200 if out.get("ok") else 400)

    def routines(self):
        """The widgets' routines: every one on the Core and in Claude."""
        try:
            got = voice_json("/routines", timeout=15)
        except (OSError, ValueError) as e:
            log("routines not read: %s" % e)
            got = {"ok": False, "reason": "Sunday's routines didn't answer."}
        return self.send_json(got)

    def briefing(self, path, q):
        """Arm on CarPlay, speak when Driving Focus asks, or return the words as text."""
        force = q.get("force", [""])[0].lower() in ("1", "true", "yes")
        started = time.time()
        if path == "/briefing/arm":
            try:
                result = briefing.arm_briefing()
            except Exception as e:
                log("briefing/arm failed: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
                return self.send(502, b"sunday failed\n")
            said = result.get("said") or ""
            log("briefing/arm %d word(s) in %.1fs" % (len(said.split()), time.time() - started))
            return self.send_json({"ok": True, "armed": True, "said": said, "skipped": ""})
        try:
            result = briefing.build_briefing(force=force)
        except Exception as e:
            log("briefing failed: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
            return self.send(502, b"sunday failed\n")
        said, skipped = result.get("said") or "", result.get("skipped") or ""
        if path == "/briefing/text":
            log("briefing/text skipped=%s %d word(s) in %.1fs" % (
                skipped or "no", len(said.split()), time.time() - started))
            return self.send_json({"ok": True, "said": said, "skipped": skipped})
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
            mark = self.asked_mark()
            job = stream_start(sid, arg(q, "text"), mark)
            wav = stream_piece(job, STREAM_WAIT_S + 20)
            if job.get("how") == "overheard":
                mark += " (overheard)"
            log("stream first piece%s in %.1fs" % (mark, time.time() - started))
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


_feed = None
_feed_lock = threading.Lock()


def feed():
    """The app's live feed, started the first time it's asked for."""
    global _feed
    with _feed_lock:
        if _feed is None:
            _feed = home_feed.Feed(
                status_fn=cached_status, jobs_fn=lambda: voice_json("/jobs", timeout=10),
                routine_fn=routine.status,
                calendar_fn=lambda: briefing_sources.calendar_events(2),
                mail_fn=lambda: briefing_sources.important_mail([]), log=log)
            _feed.start()
        return _feed


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    feed()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.daemon_threads = True
    log("listening on 127.0.0.1:%d" % PORT)
    srv.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
