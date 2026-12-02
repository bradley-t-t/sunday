#!/usr/bin/env python3
"""The live feed behind the Sunday app's Home tab: what Sunday is working on and thinking about
now, what finished, and what needs his attention, already shaped for the app to draw.

Sources (nothing here asks the truck anything, and no model is involved):
    voice and tools   the voice server's popup websocket (ws://127.0.0.1:8794/events): each turn as
                      it is heard, thought about and answered, the tool work under it, and the mind
    jobs              the voice server's job list, every few seconds
    weather, sites    ~/voice-assistant/data/live.json and the uptime monitor's state
    truck             the gateway's cached status (files only), for low tires
    calendar, mail    the Mac, over ssh, every few minutes (briefing.py)
    actions           what the truck routine did lately

A source that fails keeps what it had. The result is data["home"], pushed over server-sent events
the moment it changes. Times are epoch seconds, so the app words them itself and a copy it kept
from its last visit still reads right.
"""
import datetime
import json
import queue
import re
import threading
import time
import traceback

from car_common import HOME, VOICE_DATA, clock, read_json

UPTIME = HOME / "uptime-monitor"
VOICE_WS = "ws://127.0.0.1:8794/events"


def _clip(text, n=140):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


class Feed:
    def __init__(self, status_fn, jobs_fn, routine_fn, calendar_fn, mail_fn, log=print):
        self.status_fn, self.jobs_fn, self.routine_fn = status_fn, jobs_fn, routine_fn
        self.calendar_fn, self.mail_fn = calendar_fn, mail_fn
        self.log = log
        self.lock = threading.Lock()
        self.src = {"turns": {}, "tasks": {}, "mind": None, "jobs": [], "live": {}, "uptime": {}, "truck": None,
                    "calendar": [], "mail": [], "routine": []}
        self.rev = 0
        self.data = {}
        self.subs = set()
        self._last_json = ""
        self._dirty = threading.Event()

    # ------------------------------------------------------------------ running

    def start(self):
        for fn in (self._ws_loop, self._poll_loop, self._slow_loop, self._push_loop):
            threading.Thread(target=fn, daemon=True).start()

    def _safe(self, name, fn):
        try:
            return fn()
        except Exception as e:
            self._failed("%s failed" % name, e)
            return None

    def _failed(self, what, e):
        """Log the error: a lost connection in one line, anything else with its traceback."""
        lost = isinstance(e, OSError) or type(e).__module__.startswith("websockets")
        self.log("home feed: %s: %s: %s" % (what, type(e).__name__, e)
                 + ("" if lost else "\n" + traceback.format_exc()))

    # ------------------------------------------------------------------ sources

    def _ws_loop(self):
        """The voice server's popup socket: turns, tool work and the mind, as they happen."""
        while True:
            try:
                from websockets.sync.client import connect
                with connect(VOICE_WS, open_timeout=10, max_size=8_000_000) as ws:
                    for raw in ws:
                        try:
                            self._event(json.loads(raw))
                        except ValueError:
                            continue
            except Exception as e:
                self._failed("voice socket", e)
            time.sleep(4)

    def _event(self, e):
        t = e.get("type")
        now = time.time()
        with self.lock:
            turns, tasks = self.src["turns"], self.src["tasks"]
            if t == "hello":
                tasks.clear()
                for a in e.get("active") or []:
                    tasks[a.get("id")] = a
                self.src["mind"] = e.get("mind")
            elif t == "mind":
                self.src["mind"] = e.get("mind")
            elif t == "task":
                tid = e.get("id")
                if e.get("state") == "start":
                    tasks[tid] = e
                elif e.get("state") == "update" and tid in tasks:
                    tasks[tid] = {**tasks[tid], "status": e.get("status")}
                elif e.get("state") == "end":
                    tasks.pop(tid, None)
            elif t in ("heard", "status", "reply", "done", "speaking", "listening", "idle", "partial"):
                qid = e.get("id")
                if not qid:
                    return
                turn = turns.setdefault(qid, {"id": qid, "heard": "", "said": "", "state": "heard", "at": now})
                turn["at"] = now
                if t == "heard":
                    turn["heard"] = e.get("text") or turn["heard"]
                elif t == "status":
                    turn["state"] = (e.get("text") or "Thinking")
                elif t == "reply":
                    turn["said"] = e.get("text") or ""
                    turn["state"] = "Answered"
                elif t == "speaking":
                    turn["state"] = "Speaking"
                elif t == "done" or t == "idle":
                    turn["state"] = "Done" if turn["said"] or t == "done" else turn["state"]
                    turn["ended"] = now
                elif t == "listening":
                    turn["state"] = "Listening"
                for k in sorted(turns, key=lambda k: turns[k]["at"])[:-12]:
                    turns.pop(k)
            else:
                return
        self._dirty.set()

    def _poll_loop(self):
        """Fast sources: jobs, truck, files. Every few seconds."""
        n = 0
        while True:
            jobs = self._safe("jobs", self.jobs_fn)
            truck = self._safe("truck", self.status_fn)
            live = read_json(VOICE_DATA / "live.json")
            up = self._uptime() if n % 6 == 0 else None
            routine = self._safe("routine", self.routine_fn) if n % 6 == 0 else None
            with self.lock:
                if isinstance(jobs, dict) and isinstance(jobs.get("jobs"), list):
                    self.src["jobs"] = jobs["jobs"]
                if truck:
                    self.src["truck"] = truck
                if live:
                    self.src["live"] = live
                if up is not None:
                    self.src["uptime"] = up
                if routine:
                    self.src["routine"] = routine.get("runs") or []
            self._dirty.set()
            n += 1
            time.sleep(5)

    def _uptime(self):
        cfg = read_json(UPTIME / "config.json")
        state = read_json(UPTIME / "state.json")
        names, alias = {}, set()
        for s in cfg.get("sites") or []:
            names[s.get("url")] = s.get("name")
            if s.get("alias_of"):
                alias.add(s.get("url"))
        real = [u for u in state if u not in alias]
        down = [names.get(u) or u for u in real if (state.get(u) or {}).get("down")]
        return {"total": len(real), "down": down}

    def _slow_loop(self):
        """The Mac's calendar and mail: ssh, so every few minutes."""
        n = 0
        while True:
            cal = self._safe("calendar", self.calendar_fn)
            mail = self._safe("mail", self.mail_fn) if n % 2 == 0 else None
            with self.lock:
                if cal is not None:
                    self.src["calendar"] = cal
                if mail is not None:
                    self.src["mail"] = mail
            self._dirty.set()
            n += 1
            time.sleep(150)

    # ------------------------------------------------------------------ shaping

    def build(self):
        """`data["home"]`: every source as what the page shows."""
        now = time.time()
        with self.lock:
            s = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in self.src.items()}

        # voice turns and tool work
        turns = sorted(s["turns"].values(), key=lambda t: t["at"], reverse=True)
        live_turn = next((t for t in turns if t["state"] not in ("Done", "Answered") and now - t["at"] < 180), None)
        tasks = sorted(s["tasks"].values(), key=lambda t: t.get("started") or 0, reverse=True)
        running, working, ended, finished = _job_lists(s["jobs"])

        # mind
        mind = s["mind"] or {}
        thinking = _thoughts(mind)
        doing = _clip(mind.get("doing"), 140)

        # the headline: the most live thing there is
        state, headline, detail = _headline(live_turn, tasks, running, working, thinking, doing, mind)

        # what needs him
        events = _events(s["calendar"], now)
        attention = _attention(s, ended, events, now)

        # the day, in a glance
        today = _today(s["live"].get("weather") or {}, events, now)
        return {"now": now, "home": {"state": state, "headline": headline, "detail": detail, "working": working,
                                     "thinking": thinking, "doing": doing, "finished": finished, "attention": attention, "today": today}}

    # ------------------------------------------------------------------ pushing

    def _push_loop(self):
        last_push = 0.0
        while True:
            self._dirty.wait(timeout=5)
            self._dirty.clear()
            time.sleep(max(0, 0.4 - (time.time() - last_push)))
            data = self._safe("build", self.build)
            if not data:
                continue
            body = json.dumps({k: v for k, v in data.items() if k != "now"}, sort_keys=True)
            if body != self._last_json:
                self._last_json = body
                with self.lock:
                    self.data = data
                    self.rev += 1
                self._send("feed")
                last_push = time.time()
            elif not self.data:
                with self.lock:
                    self.data = data

    def snapshot(self):
        if not self.data:
            data = self._safe("build", self.build)    # asked before the first poll came in: answer with what there is
            if data:
                with self.lock:
                    if not self.data:
                        self.data = data
                        self.rev += 1
        with self.lock:
            return {"rev": self.rev, "data": self.data}

    def subscribe(self):
        q = queue.Queue(maxsize=50)
        with self.lock:
            self.subs.add(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subs.discard(q)

    def _send(self, kind):
        snap = self.snapshot()
        snap["event"] = kind
        for q in list(self.subs):
            try:
                q.put_nowait(snap)
            except queue.Full:
                pass


def _job_lists(jobs):
    """The jobs (running, what's being worked on, those ended newest first, the finished ones to show)."""
    running = [j for j in jobs if j.get("status") == "running"]
    queued = [j for j in jobs if j.get("status") == "queued"]
    ended = sorted([j for j in jobs if j.get("status") in ("done", "failed", "stopped") and j.get("ended")],
                   key=lambda j: j["ended"], reverse=True)
    working = [{"id": str(j.get("id")), "title": _title(j), "detail": _activity(j.get("progress")),
                "at": j.get("started") or j.get("created"), "state": "running"} for j in running]
    working += [{"id": str(j.get("id")), "title": _title(j), "detail": "Waiting its turn", "at": j.get("created"), "state": "queued"}
                for j in queued]
    finished = [{"id": str(j.get("id")), "title": _title(j), "state": j.get("status"), "at": j["ended"],
                 "detail": _clip(_plain(j.get("error") if j.get("status") == "failed" else j.get("result")), 150)}
                for j in ended[:8]]
    return running, working, ended, finished


def _thoughts(mind):
    """What's on its mind lately."""
    # a thought is one short sentence, the newest of each kind, what's notable first, three at most
    thinking, kinds = [], set()
    for l in sorted(mind.get("lately") or [], key=lambda l: (not l.get("notable"), -(l.get("at") or 0))):
        said = _sentence(l.get("said"))
        kind = l.get("kind") or said
        if said and kind not in kinds:
            kinds.add(kind)
            thinking.append({"id": str(l.get("id") or len(thinking)), "text": said, "at": (l.get("at") or 0) / 1000,
                             "notable": bool(l.get("notable"))})
    return sorted(thinking[:3], key=lambda t: -t["at"])


def _headline(live_turn, tasks, running, working, thinking, doing, mind):
    """The most live thing there is: (state, headline, detail)."""
    task_line = _activity(tasks[0].get("status") or tasks[0].get("label")) if tasks else ""
    if live_turn:
        state, headline = "live", live_turn["state"] if live_turn["state"] != "heard" else "Heard you"
        detail = _clip(live_turn["heard"] or task_line, 140)
    elif working:
        n = len(running) or len(working)
        state = "busy"
        headline = "Working on %s" % ("one thing" if n == 1 else "%d things" % n)
        detail = (working[0]["title"] + (" · " + working[0]["detail"] if working[0]["detail"] else "")) if n == 1 else task_line or working[0]["title"]
    elif tasks:
        state, headline, detail = "busy", "Working", task_line
    else:
        state = "calm"
        headline = mind.get("mood") or "Keeping watch"
        detail = doing or (thinking[0]["text"] if thinking else "Nothing needs me right now.")
    return state, headline, detail


def _attention(s, ended, events, now):
    """What needs him, the pressing first."""
    attention = []
    for j in ended:
        if j.get("status") == "failed" and now - j["ended"] < 6 * 3600:
            attention.append({"id": "job-" + str(j.get("id")), "symbol": "exclamationmark.triangle.fill", "level": "high",
                              "title": "Job failed: " + _title(j), "detail": _clip(_plain(j.get("error")), 150), "at": j["ended"]})
    up = s["uptime"] or {}
    down = up.get("down") or []
    if down:
        attention.append({"id": "sites", "symbol": "network.slash", "level": "high",
                          "title": ("%d sites aren't answering" % len(down)) if len(down) > 1 else "A site isn't answering",
                          "detail": ", ".join(down[:3]) + (" and %d more" % (len(down) - 3) if len(down) > 3 else ""), "at": None})
    low = ((s["truck"] or {}).get("truck") or {}).get("low_tires") or []
    if low:
        attention.append({"id": "tires", "symbol": "gauge.with.dots.needle.33percent", "level": "normal",
                          "title": "The truck has low tires", "detail": ", ".join(map(str, low)), "at": None})
    for r in (s["routine"] or [])[:4]:
        if r.get("outcome") in ("failed", "unconfirmed") and r.get("finished") and now - r["finished"] < 12 * 3600:
            attention.append({"id": "routine-%d" % int(r["finished"]), "symbol": "truck.pickup.side", "level": "normal",
                              "title": r.get("title") or "The truck routine hit a snag", "detail": _clip(r.get("body"), 150), "at": r["finished"]})
            break
    soon = next((e for e in events if not e["allday"] and e["start"] - now < 45 * 60), None)
    if soon:
        attention.append({"id": "event", "symbol": "calendar", "level": "normal", "title": _clip(soon["title"], 70),
                          "detail": "Starts soon", "at": soon["start"]})
    mail = s["mail"] or []
    if mail:
        m = mail[0]
        attention.append({"id": "mail", "symbol": "envelope.fill", "level": "normal",
                          "title": ("%d emails to look at" % len(mail)) if len(mail) > 1 else "An email to look at",
                          "detail": _clip("%s: %s" % (m.get("name") or m.get("email") or "Someone", m.get("subject") or ""), 110), "at": None})
    attention.sort(key=lambda a: a["level"] != "high")
    return attention


def _today(w, events, now):
    """The weather and the next few events."""
    today = []
    wn, wt = w.get("now") or {}, w.get("today") or {}
    if wn.get("temp_f") is not None:
        today.append({"id": "weather", "symbol": _weather_symbol(wn.get("desc")), "title": "%d° and %s" % (wn["temp_f"], wn.get("desc") or "clear"),
                      "detail": "High %s, low %s, %s%% chance of rain" % (wt.get("high_f"), wt.get("low_f"), wt.get("rain_chance", 0))})
    for e in [e for e in events if not e["allday"]][:3]:
        today.append({"id": "e%d" % e["start"], "symbol": "calendar", "title": _clip(e["title"], 60),
                      "detail": "%s · %s" % (clock(e["start"]), _day(e["start"], now)), "at": e["start"]})
    return today


def _title(job):
    return _clip(job.get("label") or job.get("asked") or job.get("id"), 80)


def _sentence(text, n=110):
    """The first sentence of a thought, short enough to read at a glance."""
    text = " ".join(str(text or "").split())
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return _clip(first, n)


def _plain(text):
    """A report's first lines without Markdown."""
    text = re.sub(r"[`*#>_]|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or "", str(text or ""))
    return " ".join(text.split())


def _activity(raw):
    """What a tool line like "Bash: ssh sunday ..." means, in words a person would say."""
    raw = str(raw or "").strip()
    if not raw:
        return ""
    head = raw.split(":", 1)[0].strip()
    words = {"Bash": "Running commands", "Edit": "Editing code", "Write": "Writing code", "MultiEdit": "Editing code",
             "Read": "Reading code", "Grep": "Searching code", "Glob": "Searching code", "WebSearch": "Looking things up",
             "WebFetch": "Reading a page", "Task": "Working with helpers", "Agent": "Working with helpers"}
    if head in words:
        return words[head]
    if re.fullmatch(r"[A-Za-z_]+", head) and ":" in raw and head[:1].isupper():
        return "Working"
    return _clip(raw, 80)


def _events(calendar, now):
    out = []
    for e in calendar or []:
        start = e["start"].timestamp() if hasattr(e.get("start"), "timestamp") else e.get("start")
        if start is None:
            continue
        out.append({"title": e.get("title"), "start": start, "allday": bool(e.get("allday"))})
    out = [e for e in out if e["allday"] or e["start"] >= now - 20 * 60]
    out.sort(key=lambda e: (e["allday"], e["start"]))
    return out


def _day(t, now):
    d = datetime.datetime.fromtimestamp(t).date()
    today = datetime.datetime.fromtimestamp(now).date()
    return "today" if d == today else "tomorrow" if d == today + datetime.timedelta(days=1) else d.strftime("%A")


def _weather_symbol(desc):
    d = (desc or "").lower()
    for word, sym in (("thunder", "cloud.bolt.rain.fill"), ("storm", "cloud.bolt.rain.fill"), ("snow", "snowflake"), ("rain", "cloud.rain.fill"),
                      ("shower", "cloud.rain.fill"), ("drizzle", "cloud.drizzle.fill"), ("fog", "cloud.fog.fill"), ("overcast", "cloud.fill"),
                      ("cloud", "cloud.sun.fill"), ("clear", "sun.max.fill"), ("sunny", "sun.max.fill")):
        if word in d:
            return sym
    return "cloud.sun.fill"
