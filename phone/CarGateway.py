#!/usr/bin/env python3
"""The phone's gateway to Sunday and the truck, reached through Tailscale Funnel at /car on port 8795.
Every route but /health needs the phone key in X-Sunday-Key; Funnel hides the caller's address, so it is never trusted."""
import hmac
import json
import queue
import re
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import CarRoutine as routine
from services.answers import PhoneStreamService as phone_streams
from services.answers.PhoneAnswerService import NO_ANSWER, answer
from services.answers.PhoneStreamService import STREAM_RATE
from services.briefings import BriefingService as briefing
from services.briefings import BriefingSourceService as briefing_sources
from services.chats import ChatRouteService as chat_routes
from services.devices import DeviceLinkService as devices
from services.feeds import HomeFeedService as home_feed
from services.follow_ups.PhoneFollowUpService import followup_text, followups_after
from services.voices.PhoneVoiceService import phone_key, speak
from services.widgets.WidgetStatusService import cached_status
from utils.cars.CarUtility import STATE, log, voice_json
from utils.trucks.TruckIntentUtility import truck_intent    # TruckAnswerService.py calls it here

PORT = 8795

STREAM_WAIT_S = 50      # the phone drops a request that sends nothing for about a minute
MESSAGE_MAX = 4_000_000   # bytes in one chat message

BAD_KEYS = 5            # wrong keys from one address before it is shut out ...
SHUT_OUT_S = 900        # ... for this long

STREAM_DONE = b"done"   # what /phone/next says once the answer has no pieces left

lock = threading.Lock()
strikes: dict = {}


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
                return chat_routes.dictate(self, body)
            body = json.loads(body)
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError:
            return self.send(400, b"not a message\n")
        if path == "/devices/do":
            return self.device(str(body.get("tool") or ""), body.get("arguments"))
        return chat_routes.post(self, path, body)

    def device(self, tool, arguments=None):
        """One call to the device manager for a remote. What it was asked to type or show is never logged."""
        try:
            return self.send_json(devices.call(tool, arguments))
        except devices.Refused:
            return self.send(400, b"not a device call\n")
        except (OSError, ValueError, KeyError, IndexError) as e:
            log("devices %s failed: %s" % (tool, type(e).__name__))
            return self.send(502, b"the devices failed\n")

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
            return chat_routes.events(self, arg(q, "reply"), arg(q, "after"))
        if path == "/devices":
            return self.device("list_devices", {"status": arg(q, "status") != "0"})
        if path == "/chat/list":
            return chat_routes.listed(self)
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
        self.send_json(out, 200 if out.get("ok") else 400)
        if out.get("done") and not out.get("repeat"):
            routine.collected(out["id"])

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
        self.send(200, wav, "audio/wav")
        briefing.mark_briefing()
        log("briefing %d word(s) in %.1fs" % (len(said.split()), time.time() - started))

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
            job = phone_streams.stream_start(sid, arg(q, "text"), mark)
            wav = phone_streams.stream_piece(job, STREAM_WAIT_S + 20)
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
        with phone_streams.lock:
            job = phone_streams.streams.get(sid)
        wav = phone_streams.stream_piece(job, STREAM_WAIT_S) if job else None
        if wav:
            return self.send(200, wav, "audio/wav")
        with phone_streams.lock:
            if phone_streams.streams.get(sid) is job and job and job["done"]:
                phone_streams.streams.pop(sid, None)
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
