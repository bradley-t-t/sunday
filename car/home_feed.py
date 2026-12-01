#!/usr/bin/env python3
"""The live feed behind the Sunday app's Home tab.

Home is about what Sunday is thinking and working on right now. This module keeps one picture of
that, in real time, and lets the model decide how to show it.

Collecting (all of it already exists on the Pi; nothing here asks the truck anything):
    voice and tools   the voice server's popup websocket (ws://127.0.0.1:8794/events): each turn as
                      it is heard, thought about and answered, and the tool work under it
    mind              what Sunday has been looking into on its own (that same socket)
    jobs              the voice server's job list, every few seconds
    weather, sites    ~/voice-assistant/data/live.json and the uptime monitor's state
    truck             the gateway's cached status (files only)
    calendar, mail    the Mac, over ssh, every few minutes (briefing.py)
    presence          the phone's last fix (the app sends it), else where the truck is parked
    actions           what Sunday did lately: truck commands, truck routine runs, jobs that ended

Every source stands alone: one that fails keeps what it had. The result is `data`, already shaped
for display (cards, metrics, rings, tickers, timelines, charts), and it is pushed to the app over
server-sent events the moment it changes.

Composing: the model gets a fixed catalogue of components (card, stat, ring, ticker, timeline, chart,
text, controls, actions) and four layouts (focus, grid, stack, briefing), and replies with a layout
spec, which blocks to show, in what order and how big. The spec never carries numbers: each block
names a source in `data`, so values move live while the arrangement changes only when what matters
changes. A reply that isn't valid, or no model, falls back to a layout made by plain rules, so Home
is never empty.
"""
import datetime
import json
import math
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

HOME = Path.home()
VOICE_DATA = Path(os.environ.get("VOICE_DATA", str(HOME / "voice-assistant" / "data")))
UPTIME = HOME / "uptime-monitor"
VOICE_WS = os.environ.get("SUNDAY_VOICE_WS", "ws://127.0.0.1:8794/events")
CLAUDE = os.environ.get("SUNDAY_CLAUDE", "/usr/bin/claude")
COMPOSE_MODEL = os.environ.get("SUNDAY_HOME_MODEL", "claude-haiku-4-5")
COMPOSE_GAP_S = 40          # the arrangement changes at most this often
COMPOSE_TIMEOUT_S = 60
PHONE_FRESH_S = 45 * 60

LAYOUTS = {
    "focus": "one large hero block on top, then the rest in a two-column grid",
    "grid": "everything in a two-column grid; large blocks span both columns",
    "stack": "one column, top to bottom in order; best when a few things are urgent",
    "briefing": "the headline and summary lead, then a ticker, then the blocks as one column",
}
SOURCES = ("mind", "voice", "tasks", "jobs", "weather", "calendar", "truck", "presence", "sites", "mail", "actions")
TYPES = {
    "card": "a summary card of one source (any source)",
    "stat": "one big number: metric temp, range, jobs, sites_down, mail, next_event",
    "ring": "a status ring: metric sites, range, rain",
    "ticker": "a live scrolling list of short lines: source tasks, actions, voice, mind, jobs",
    "timeline": "a vertical timeline: source calendar, actions, jobs",
    "chart": "a small chart over the next hours: metric temp or rain",
    "text": "a short paragraph you write in the `text` field (what matters, in plain words)",
    "controls": "the truck's lock, unlock, start and stop buttons (source truck)",
    "actions": "quick actions: talk to Sunday, open the truck, open the routines",
}
METRICS = {
    "stat": ("temp", "range", "jobs", "sites_down", "mail", "next_event"),
    "ring": ("sites", "range", "rain"),
    "chart": ("temp", "rain"),
}
TICKERS = ("tasks", "actions", "voice", "mind", "jobs")
TIMELINES = ("calendar", "actions", "jobs")


def _read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default if default is not None else {}


def _clip(text, n=140):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _ago(t, now=None):
    s = max(0, (now or time.time()) - float(t or 0))
    if s < 45:
        return "just now"
    if s < 3600:
        return "%d min ago" % round(s / 60)
    if s < 86400:
        return "%d hr ago" % round(s / 3600)
    return "%d days ago" % round(s / 86400)


def _meters(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


class Feed:
    def __init__(self, status_fn, jobs_fn, routine_fn, places_fn, calendar_fn, mail_fn, log=print):
        self.status_fn, self.jobs_fn, self.routine_fn = status_fn, jobs_fn, routine_fn
        self.places_fn, self.calendar_fn, self.mail_fn = places_fn, calendar_fn, mail_fn
        self.log = log
        self.lock = threading.Lock()
        self.src = {"turns": {}, "tasks": {}, "mind": None, "jobs": [], "live": {}, "uptime": {}, "truck": None,
                    "calendar": [], "mail": [], "routine": [], "phone": None, "model_out": None}
        self.layout = None
        self.layout_sig = None
        self.composed_at = 0.0
        self.composing = False
        self.rev = 0
        self.data = {}
        self.subs = set()
        self._last_json = ""
        self._dirty = threading.Event()
        self.layout = self.fallback_layout({})

    # ------------------------------------------------------------------ running

    def start(self):
        for fn in (self._ws_loop, self._poll_loop, self._slow_loop, self._push_loop):
            threading.Thread(target=fn, daemon=True).start()

    def _safe(self, name, fn):
        try:
            return fn()
        except Exception as e:
            self.log("home feed: %s failed: %s: %s" % (name, type(e).__name__, e))
            return None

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
                self.log("home feed: voice socket: %s" % type(e).__name__)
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
            live = _read_json(VOICE_DATA / "live.json")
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
        cfg = _read_json(UPTIME / "config.json")
        state = _read_json(UPTIME / "state.json")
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

    def phone_fix(self, lat, lon):
        with self.lock:
            self.src["phone"] = {"lat": lat, "lon": lon, "at": time.time()}
        self._dirty.set()

    # ------------------------------------------------------------------ shaping

    def build(self):
        """`data`: every source as what the components show."""
        now = time.time()
        with self.lock:
            s = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in self.src.items()}
        cards, metrics, rings, tickers, timelines, charts = {}, {}, {}, {}, {}, {}

        # voice turns and tool work
        turns = sorted(s["turns"].values(), key=lambda t: t["at"], reverse=True)
        live_turns = [t for t in turns if t["state"] not in ("Done", "Answered") and now - t["at"] < 180]
        tasks = sorted(s["tasks"].values(), key=lambda t: t.get("started") or 0, reverse=True)
        tasks = [t for t in tasks if not str(t.get("id", "")).startswith("q-") or True]
        if live_turns:
            t = live_turns[0]
            cards["voice"] = {"title": "Voice", "headline": t["state"], "detail": _clip(t["heard"], 120),
                              "symbol": "waveform", "status": "live"}
        elif turns:
            t = turns[0]
            cards["voice"] = {"title": "Voice", "headline": "Idle", "detail": _clip(("You: " + t["heard"]) if t["heard"] else t["said"], 120)
                              + (" · " + _ago(t["at"], now) if t["heard"] else ""), "symbol": "waveform", "status": "ok"}
        else:
            cards["voice"] = {"title": "Voice", "headline": "Idle", "detail": "Nothing asked lately.", "symbol": "waveform", "status": "ok"}
        tickers["voice"] = [_clip("%s: %s" % (t["state"], t["heard"] or t["said"]), 90) for t in turns[:5]]
        tickers["tasks"] = [_clip("%s — %s" % (t.get("label") or t.get("kind") or "Working", t.get("status") or "Working"), 90) for t in tasks[:6]]
        cards["tasks"] = {"title": "Tool activity", "headline": ("%d in motion" % len(tasks)) if tasks else "Quiet",
                          "detail": tickers["tasks"][0] if tasks else "No tools running right now.",
                          "symbol": "gearshape.2", "status": "live" if tasks else "ok"}

        # mind
        mind = s["mind"] or {}
        thought = (mind.get("thought") or {}).get("said") or ""
        cards["mind"] = {"title": "On Sunday's mind", "headline": mind.get("mood") or "Keeping watch",
                         "detail": _clip(mind.get("doing") or thought or "Nothing in particular.", 160),
                         "symbol": "sparkles", "status": "live" if mind.get("doing") else "ok"}
        tickers["mind"] = [_clip(l.get("said"), 100) for l in (mind.get("lately") or [])[:5] if l.get("said")]

        # jobs
        jobs = s["jobs"]
        running = [j for j in jobs if j.get("status") == "running"]
        queued = [j for j in jobs if j.get("status") == "queued"]
        ended = sorted([j for j in jobs if j.get("status") in ("done", "failed", "stopped") and j.get("ended")],
                       key=lambda j: j["ended"], reverse=True)
        cards["jobs"] = {"title": "Jobs", "symbol": "list.bullet.rectangle",
                         "headline": ("%d running" % len(running)) if running else "None running",
                         "detail": (_clip(running[0].get("label"), 80) + (" + %d waiting" % len(queued) if queued else "")) if running
                         else ("Last: %s, %s" % (_clip(ended[0].get("label"), 60), _ago(ended[0]["ended"], now)) if ended else "Nothing yet."),
                         "status": "live" if running else ("watch" if ended and ended[0].get("status") == "failed" and now - ended[0]["ended"] < 7200 else "ok")}
        tickers["jobs"] = [_clip("%s: %s" % (j.get("label") or j.get("id"), j.get("status")), 90) for j in (running + queued + ended)[:6]]
        timelines["jobs"] = [{"id": str(j.get("id")), "time": "now" if j.get("status") == "running" else j.get("status"),
                              "title": _clip(j.get("label") or j.get("asked"), 70), "detail": j.get("status"), "state": "now" if j.get("status") == "running" else "past"}
                             for j in (running + queued + ended)[:6]]
        metrics["jobs"] = {"value": str(len(running)), "label": "Jobs running", "symbol": "list.bullet.rectangle"}

        # weather
        w = s["live"].get("weather") or {}
        wn, wt = w.get("now") or {}, w.get("today") or {}
        if wn.get("temp_f") is not None:
            cards["weather"] = {"title": "Weather", "symbol": _weather_symbol(wn.get("desc")), "status": "ok",
                                "headline": "%d° and %s" % (wn["temp_f"], wn.get("desc") or "clear"),
                                "detail": "High %s, low %s. Rain chance %s%%.%s" % (wt.get("high_f"), wt.get("low_f"), wt.get("rain_chance", 0),
                                                                                   (" Sunset " + w["sunset"] + ".") if w.get("sunset") else "")}
            if (wt.get("rain_chance") or 0) >= 50:
                cards["weather"]["status"] = "watch"
            metrics["temp"] = {"value": "%d°" % wn["temp_f"], "label": "Outside", "symbol": _weather_symbol(wn.get("desc"))}
            rings["rain"] = {"fraction": (wt.get("rain_chance") or 0) / 100, "value": "%s%%" % (wt.get("rain_chance") or 0), "label": "Chance of rain"}
            hours = [h for h in (w.get("hours") or []) if h.get("at", 0) >= now - 3600][:12]
            charts["temp"] = {"label": "Temperature", "unit": "°", "points": [{"t": h["at"], "v": h.get("temp_f")} for h in hours]}
            charts["rain"] = {"label": "Chance of rain", "unit": "%", "points": [{"t": h["at"], "v": h.get("rain_chance") or 0} for h in hours]}
        else:
            cards["weather"] = {"title": "Weather", "headline": "No reading", "detail": "The forecast hasn't come in.", "symbol": "cloud", "status": "ok"}

        # calendar
        events = []
        for e in s["calendar"]:
            start = e["start"].timestamp() if hasattr(e.get("start"), "timestamp") else e.get("start")
            if start is None:
                continue
            events.append({"title": e.get("title"), "start": start, "allday": bool(e.get("allday")), "calendar": e.get("calendar")})
        events = [e for e in events if e["allday"] or e["start"] >= now - 20 * 60]
        events.sort(key=lambda e: (e["allday"], e["start"]))
        timed = [e for e in events if not e["allday"]]
        if timed:
            nx = timed[0]
            mins = (nx["start"] - now) / 60
            when = "now" if mins <= 0 else ("in %d min" % round(mins) if mins < 90 else _clock(nx["start"]))
            cards["calendar"] = {"title": "Next up", "headline": _clip(nx["title"], 60), "detail": "%s · %s" % (when, _day(nx["start"], now)),
                                 "symbol": "calendar", "status": "watch" if mins < 30 else "ok"}
            metrics["next_event"] = {"value": when, "label": _clip(nx["title"], 28), "symbol": "calendar"}
        else:
            cards["calendar"] = {"title": "Next up", "headline": "Nothing booked", "detail": "No more events today or tomorrow.", "symbol": "calendar", "status": "ok"}
            metrics["next_event"] = {"value": "None", "label": "Calendar clear", "symbol": "calendar"}
        timelines["calendar"] = [{"id": "c%d" % i, "time": "All day" if e["allday"] else _clock(e["start"]), "title": _clip(e["title"], 60),
                                  "detail": e.get("calendar") or "", "state": "now" if (not e["allday"] and e["start"] <= now) else "next" if i == 0 else "later"}
                                 for i, e in enumerate((timed + [e for e in events if e["allday"]])[:6])]

        # truck
        t = s["truck"] or {}
        tr = t.get("truck") or {}
        state = "Unknown"
        if tr.get("ignition_on"):
            state = "Running"
        elif tr.get("locked") is True:
            state = "Locked"
        elif tr.get("locked") is False:
            state = "Unlocked"
        elif tr:
            state = "Off"
        rng = tr.get("range_miles")
        low = tr.get("low_tires") or []
        cmd = t.get("last_command") or {}
        cards["truck"] = {"title": "Truck", "symbol": {"Running": "engine.combustion.fill", "Locked": "lock.fill", "Unlocked": "lock.open.fill", "Off": "power"}.get(state, "questionmark"),
                          "headline": state + (" · %d mi" % rng if rng is not None else ""),
                          "detail": ("Low tires: %s. " % ", ".join(map(str, low)) if low else "") + (("Last read " + _ago(tr["at"], now) + ".") if tr.get("at") else "No report yet."),
                          "status": "alert" if low else ("live" if state == "Running" else "ok")}
        metrics["range"] = {"value": "%d mi" % rng if rng is not None else "—", "label": "Truck range", "symbol": "fuelpump"}
        rings["range"] = {"fraction": min(1.0, (rng or 0) / 400), "value": "%d mi" % rng if rng is not None else "—", "label": "Range"}
        truck = {"state": state, "locked": tr.get("locked"), "running": bool(tr.get("ignition_on")), "range": rng, "lowTires": low,
                 "at": tr.get("at"), "last": cmd.get("action")}

        # presence
        pres = self._presence(s, now)
        cards["presence"] = {"title": "Where you are", "headline": pres["headline"], "detail": pres["detail"],
                             "symbol": {"home": "house.fill", "work": "building.2.fill", "away": "location.fill"}.get(pres["where"], "location.slash"),
                             "status": "ok"}

        # sites
        up = s["uptime"] or {}
        total, down = up.get("total") or 0, up.get("down") or []
        cards["sites"] = {"title": "Sites", "symbol": "network", "status": "alert" if down else "ok",
                          "headline": ("%d of %d up" % (total - len(down), total)) if total else "No report",
                          "detail": ("Down: " + ", ".join(down[:3]) + (" +%d" % (len(down) - 3) if len(down) > 3 else "")) if down else "Every site is answering."}
        metrics["sites_down"] = {"value": str(len(down)), "label": "Sites down", "symbol": "exclamationmark.triangle" if down else "checkmark.seal"}
        rings["sites"] = {"fraction": ((total - len(down)) / total) if total else 1.0, "value": "%d/%d" % (total - len(down), total) if total else "—", "label": "Sites up"}

        # mail
        mail = s["mail"] or []
        cards["mail"] = {"title": "Mail", "symbol": "envelope", "status": "watch" if mail else "ok",
                         "headline": ("%d to look at" % len(mail)) if mail else "Inbox is quiet",
                         "detail": _clip("%s: %s" % (mail[0].get("name") or mail[0].get("email") or "Someone", mail[0].get("subject") or ""), 100) if mail else "Nothing unread that matters."}
        metrics["mail"] = {"value": str(len(mail)), "label": "Mail to read", "symbol": "envelope"}

        # recent actions
        acts = []
        for r in (s["routine"] or [])[:6]:
            if r.get("finished"):
                acts.append({"at": r["finished"], "text": r.get("title") or "Truck routine", "detail": _clip(r.get("body"), 80),
                             "bad": r.get("outcome") in ("failed", "unconfirmed")})
        for j in ended[:6]:
            acts.append({"at": j["ended"], "text": "Job: " + _clip(j.get("label"), 60), "detail": j.get("status"), "bad": j.get("status") == "failed"})
        if cmd.get("at"):
            acts.append({"at": cmd["at"], "text": "Truck: " + str(cmd.get("action") or "command"), "detail": "", "bad": cmd.get("ok") is False})
        acts.sort(key=lambda a: a["at"], reverse=True)
        acts = acts[:8]
        timelines["actions"] = [{"id": "a%d" % i, "time": _ago(a["at"], now), "title": a["text"], "detail": a["detail"] or "",
                                 "state": "bad" if a["bad"] else "past"} for i, a in enumerate(acts)]
        tickers["actions"] = [_clip("%s — %s" % (a["text"], _ago(a["at"], now)), 90) for a in acts[:6]]
        cards["actions"] = {"title": "Recent actions", "symbol": "clock.arrow.circlepath",
                            "headline": acts[0]["text"] if acts else "Nothing lately",
                            "detail": (_ago(acts[0]["at"], now) + (" · " + acts[0]["detail"] if acts[0]["detail"] else "")) if acts else "",
                            "status": "watch" if acts and acts[0]["bad"] else "ok"}

        return {"now": now, "cards": cards, "metrics": metrics, "rings": rings, "tickers": tickers,
                "timelines": timelines, "charts": charts, "truck": truck, "presence": pres,
                "claude_out": bool((s["truck"] or {}).get("claude_out"))}

    def _presence(self, s, now):
        places = self.places_fn() or {}
        radius = float(places.get("radius_m") or 400)

        def point(p):
            try:
                return float(p["lat"]), float(p["lon"])
            except (KeyError, TypeError, ValueError):
                return None
        home, work = point(places.get("home")), point(places.get("work"))
        phone = s["phone"]
        if phone and now - phone["at"] < PHONE_FRESH_S:
            here = (phone["lat"], phone["lon"])
            for name, p in (("home", home), ("work", work)):
                if p and _meters(here, p) <= radius:
                    return {"where": name, "headline": "You're home" if name == "home" else "You're at work",
                            "detail": "Your phone says so, %s." % _ago(phone["at"], now)}
            far = min([_meters(here, p) for p in (home, work) if p] or [0]) / 1609.34
            return {"where": "away", "headline": "Away from home", "detail": "About %d mile%s from the nearest of home and work." % (max(1, round(far)), "" if round(far) <= 1 else "s")}
        if home and s["live"].get("presence", {}).get("home") is True:
            return {"where": "home", "headline": "You're home", "detail": "Sunday at the house sees you."}
        return {"where": "unknown", "headline": "Not sure", "detail": "Open the app with location on and I'll know."}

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
                self._maybe_compose(data)
            elif not self.data:
                with self.lock:
                    self.data = data

    def snapshot(self):
        with self.lock:
            return {"rev": self.rev, "data": self.data, "layout": self.layout}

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

    # ------------------------------------------------------------------ composing

    def _signature(self, data):
        """What matters enough to rearrange the page: coarse, so a changing number doesn't."""
        c = data["cards"]
        return json.dumps([c["voice"]["status"], c["tasks"]["status"], c["jobs"]["status"], c["jobs"]["headline"], c["sites"]["status"],
                           c["truck"]["status"], c["truck"]["headline"].split(" ")[0], c["calendar"]["status"], c["calendar"]["headline"],
                           c["mail"]["status"], c["weather"]["status"], c["presence"]["headline"], c["actions"]["status"], c["mind"]["status"]])

    def _maybe_compose(self, data):
        sig = self._signature(data)
        with self.lock:
            if self.composing or sig == self.layout_sig:
                return
            if self.layout_sig is not None and time.time() - self.composed_at < COMPOSE_GAP_S:
                return
            self.composing = True
        threading.Thread(target=self._compose, args=(data, sig), daemon=True).start()

    def _compose(self, data, sig):
        try:
            layout = self._ask_model(data) or self.fallback_layout(data)
        except Exception as e:
            self.log("home feed: compose failed: %s: %s" % (type(e).__name__, e))
            layout = self.fallback_layout(data)
        with self.lock:
            self.layout, self.layout_sig, self.composed_at, self.composing = layout, sig, time.time(), False
            self.rev += 1
        self._send("layout")

    def compose_now(self):
        """For a test: compose with the model and push it."""
        data = self.build()
        self._compose(data, self._signature(data))
        return self.layout

    def _ask_model(self, data):
        brief = {k: data["cards"][k] for k in SOURCES if k in data["cards"]}
        brief["now"] = datetime.datetime.now().strftime("%A %-I:%M %p")
        prompt = COMPOSE_PROMPT % (
            "\n".join("  %s: %s" % kv for kv in LAYOUTS.items()),
            "\n".join("  %s: %s" % kv for kv in TYPES.items()),
            json.dumps({k: list(v) for k, v in METRICS.items()}),
            ", ".join(SOURCES), json.dumps(brief, indent=1))
        p = subprocess.run([CLAUDE, "-p", "--model", COMPOSE_MODEL, "--tools", "", "--setting-sources", "", prompt],
                           capture_output=True, text=True, timeout=COMPOSE_TIMEOUT_S, cwd=str(HOME), stdin=subprocess.DEVNULL)
        if p.returncode:
            self.log("home feed: model said no (%s)" % (p.stderr or p.stdout)[:120].replace("\n", " "))
            return None
        return validate(p.stdout, data)

    def fallback_layout(self, data):
        """A sensible page by plain rules, for when the model isn't there."""
        c = (data or {}).get("cards") or {}
        hot = []
        if c.get("voice", {}).get("status") == "live":
            hot.append(("voice", "card", "l"))
        if c.get("tasks", {}).get("status") == "live":
            hot.append(("tasks", "ticker", "m"))
        if c.get("jobs", {}).get("status") in ("live", "watch"):
            hot.append(("jobs", "timeline", "m"))
        if c.get("sites", {}).get("status") == "alert":
            hot.append(("sites", "ring", "s"))
        blocks = [{"id": "h%d" % i, "type": t, "source": s, "size": z, **({"metric": "sites"} if t == "ring" else {})} for i, (s, t, z) in enumerate(hot)]
        if not blocks:
            blocks.append({"id": "mind", "type": "card", "source": "mind", "size": "l"})
        blocks += [
            {"id": "cal", "type": "card", "source": "calendar", "size": "m"},
            {"id": "wx", "type": "card", "source": "weather", "size": "s"},
            {"id": "trk", "type": "controls", "source": "truck", "size": "m"},
            {"id": "pres", "type": "card", "source": "presence", "size": "s"},
            {"id": "act", "type": "timeline", "source": "actions", "size": "m"},
            {"id": "qa", "type": "actions", "source": "truck", "size": "l"},
        ]
        seen, out = set(), []
        for b in blocks:
            if b["id"] not in seen:
                seen.add(b["id"])
                out.append(b)
        return {"layout": "focus", "headline": c.get("mind", {}).get("headline") or "Keeping watch",
                "summary": c.get("mind", {}).get("detail") or "", "blocks": out, "by": "rules"}


COMPOSE_PROMPT = """You compose the Home screen of Sunday, an iPhone app. Home shows what Sunday is thinking and working on right now, then what matters about Trenton's day. You choose a layout and which components to show, in what order. You don't write numbers: each block points at a source, and the app fills it in live.

Layouts:
%s

Components (block "type"):
%s

Metrics per type: %s
Sources: %s

Rules:
- 5 to 9 blocks. Put what is live or urgent first: a voice turn in progress, tools running, jobs running, a site down, a failing job, an event in the next half hour, low tires. Put calm things lower, or leave them out.
- Always include one "controls" block (source truck) and one "actions" block, unless the truck is the only thing happening, in which case still include actions.
- Use a mix of types so the page isn't a wall of cards: a ring or stat for a number, a ticker for activity, a timeline for a sequence, a chart only when weather matters.
- Don't repeat the same source and type twice. Sizes: "s" half width, "m" half or full, "l" full width.
- headline: at most 7 words, about what Sunday is doing or what matters now. summary: at most 25 words, plain words, no numbers you can't see below.
- Reply with JSON only, no fences, this shape:
{"layout":"focus","headline":"...","summary":"...","blocks":[{"id":"short-unique","type":"card","source":"calendar","size":"m"},{"id":"x","type":"ring","source":"sites","metric":"sites","size":"s"},{"id":"y","type":"text","text":"..."}]}
For ring, stat and chart blocks also give "metric". For text blocks give "text" and omit source.

What is happening now (these are the live cards, for you to judge what matters):
%s
"""


def validate(text, data=None):
    """The model's reply as a clean layout, or None."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        spec = json.loads(m.group(0))
    except ValueError:
        return None
    if spec.get("layout") not in LAYOUTS:
        return None
    blocks, seen = [], set()
    for b in spec.get("blocks") or []:
        if not isinstance(b, dict):
            continue
        t, src, metric = b.get("type"), b.get("source"), b.get("metric")
        if t not in TYPES:
            continue
        if t == "text":
            if not str(b.get("text") or "").strip():
                continue
        elif t in ("controls",):
            src = "truck"
        elif t == "actions":
            src = src if src in SOURCES else "truck"
        elif src not in SOURCES:
            continue
        if t in METRICS:
            if metric not in METRICS[t]:
                continue
        if t == "ticker" and src not in TICKERS:
            continue
        if t == "timeline" and src not in TIMELINES:
            continue
        bid = re.sub(r"[^a-z0-9_-]", "", str(b.get("id") or "").lower())[:24] or "%s-%s" % (t, src)
        while bid in seen:
            bid += "x"
        seen.add(bid)
        blocks.append({"id": bid, "type": t, "source": src, "metric": metric,
                       "size": b.get("size") if b.get("size") in ("s", "m", "l") else "m",
                       "title": _clip(b.get("title"), 40) if b.get("title") else None,
                       "text": _clip(b.get("text"), 260) if t == "text" else None})
    if len(blocks) < 3:
        return None
    if not any(b["type"] == "controls" for b in blocks):
        blocks.append({"id": "controls", "type": "controls", "source": "truck", "size": "m"})
    return {"layout": spec["layout"], "headline": _clip(spec.get("headline"), 60), "summary": _clip(spec.get("summary"), 200),
            "blocks": blocks[:10], "by": "model"}


def _clock(t):
    return datetime.datetime.fromtimestamp(t).strftime("%-I:%M %p")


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
