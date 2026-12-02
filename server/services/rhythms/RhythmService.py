#!/usr/bin/env python3
"""Sunday's own rhythm: the small things it does on its own between exchanges.

Every few minutes Sunday picks something to look into (the sky, the day ahead, the
conversations, the truck, the sites, the mail, the operations it is running, itself), does
it, and keeps the thought it came away with. Nothing here asks a model or reaches out: each
pursuit reads what is already on hand (the live picture in DATA/live.json, the conversation
list, the operations, the machine's own temperature, load, memory and disk), so it costs the
voice nothing.

What it picks is chance, weighed by the moment:
  - the hour: the day ahead and the sky in the morning, the sites and the mail through the
    working day, the truck in the evening, rest and a look at itself at night, when it also
    looks less often;
  - what is going on: a conversation waiting pulls it to the conversations, an unlocked or
    running truck to the truck, a site down to the sites, rain on the way to the sky, an
    event within the hour to the day ahead, operations running to them, him being away to
    keeping watch; a pursuit with nothing to look at is not a candidate at all;
  - what it did lately: it seldom does the same thing twice running;
  - how he reacts: each thought can be answered "more" or "less". More raises that
    pursuit's pull and less lowers it; a pursuit that keeps finding something worth saying
    slowly gains pull and one that keeps finding nothing slowly loses it, and every pull
    drifts back toward even over weeks. The pulls live in DATA/rhythm.json with the last
    thoughts, so what Sunday attends to changes with him and survives a restart.

A new conversation waiting on him wakes the rhythm early, straight to the conversations.

The popups get {"type": "mind", "mind": view()} on every change, and the snapshot carries it:
    {"mood", "doing", "thought": {"id", "kind", "said", "at", "notable", "open", "reaction"} | None,
     "lately": [thought, ...], "attention": {kind: pull}}
"open" is the page of the app the thought belongs to ("conversations", "truck", "activity" or
"").

    RhythmService.py          think once from this machine's DATA and print the view
    RhythmService.py pulls    print the pulls as they stand
"""

import asyncio
import json
import os
import random
import shutil
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]  # the top of server/
sys.path.insert(0, str(HERE))
from utils.spoken_forms.SpokenFormUtility import cap  # noqa: E402
from utils.files.FileUtility import read_json, write_json  # noqa: E402
from utils.texts.TextUtility import clock  # noqa: E402

try:
    from services.pictures import LivePictureService as live_mod
except ImportError:        # the rhythm still runs on the conversations and itself
    live_mod = None
except Exception:          # a bug in LivePictureService.py: the same, but said (there is no logger yet)
    traceback.print_exc()
    live_mod = None

KEEP = 12                  # thoughts kept
SHOWN = 8                  # thoughts sent to the popups
DAY_GAP = (240, 600)       # seconds between pursuits by day
NIGHT_GAP = (1200, 2400)   # and at night
DOING_FOR = (3.0, 8.0)     # how long a pursuit shows as under way
PULL_RANGE = (0.15, 4.0)

DOING = {
    "conversations": "Looking over the conversations",
    "sky": "Watching the sky",
    "day": "Reading the day ahead",
    "truck": "Checking on the truck",
    "sites": "Sweeping the sites",
    "mail": "Sorting the mail",
    "operations": "Checking on operations",
    "self": "Running a self-check",
    "rest": "Resting",
}
OPENS = {"conversations": "conversations", "truck": "truck", "operations": "activity"}
BASE = {"conversations": 1.0, "sky": 0.6, "day": 0.6, "truck": 0.5, "sites": 0.7, "mail": 0.5,
        "operations": 0.8, "self": 0.45, "rest": 0.0}
CALM = ["Calm", "Curious", "Content", "Thoughtful", "At ease"]


def _ago(ms, now) -> str:
    mins = max(0, int((now - (ms or 0) / 1000) // 60))
    if mins < 1:
        return "a moment"
    if mins < 60:
        return f"{mins} minute{'s' if mins != 1 else ''}"
    hours = mins // 60
    return f"{hours} hour{'s' if hours != 1 else ''}"


def _plural(n, one, many) -> str:
    return f"{n} {one if n == 1 else many}"


def _clock(t) -> str:
    return clock(t).replace(":00 ", " ")


def _night(hour: int) -> bool:
    return hour >= 23 or hour < 6


def _presence(ctx) -> dict:
    sec = ctx["live"].get("presence")
    return sec if isinstance(sec, dict) else {}


def _in_range(pull) -> float:
    return min(max(pull, PULL_RANGE[0]), PULL_RANGE[1])


def _fresh(doc, kind, now) -> bool:
    sec = doc.get(kind)
    if live_mod is None or not isinstance(sec, dict):
        return False
    try:
        return live_mod._fresh(sec, kind, now)
    except (KeyError, TypeError, ValueError):      # a malformed section
        return False


# ------------------------------------------------------------------ the pursuits
# Each reads what it needs and returns (said, notable, pull) or None when there is nothing for
# it to look at. pull multiplies its weight this round: what the moment makes urgent.

def look_conversations(ctx, now):
    rows = [r for r in ctx["chats"] if isinstance(r, dict)]
    waiting = [r for r in rows if r.get("status") == "waiting"]
    failed = [r for r in rows if r.get("status") == "error"]
    working = [r for r in rows if r.get("status") == "working"]
    if waiting:
        first = min(waiting, key=lambda r: r.get("since") or 0)
        if len(waiting) == 1:
            said = f"“{first.get('title')}” has been waiting on you for {_ago(first.get('since'), now)}."
        else:
            said = (f"{_plural(len(waiting), 'conversation is', 'conversations are')} waiting on you. "
                    f"“{first.get('title')}” has waited longest, {_ago(first.get('since'), now)}.")
        return said, True, 4.0
    if failed:
        return f"“{failed[0].get('title')}” stopped on an error.", True, 2.0
    if working:
        return f"{_plural(len(working), 'conversation is', 'conversations are')} moving along on {'its' if len(working) == 1 else 'their'} own.", False, 1.2
    if rows:
        return f"All {_plural(len(rows), 'conversation', 'conversations')} at rest. Nothing needs you.", False, 0.8
    return "No conversations open. It's quiet.", False, 0.5


def look_sky(ctx, now):
    doc = ctx["live"]
    if not _fresh(doc, "weather", now):
        return None
    w = doc["weather"]
    n = w.get("now") or {}
    if n.get("temp_f") is None:
        return None
    said = f"{n['temp_f']}° and {n.get('desc') or 'steady'} out."
    pull, notable = 1.0, False
    soon = [h for h in w.get("hours") or [] if isinstance(h, dict) and now < (h.get("at") or 0) <= now + 6 * 3600]
    rain = next((h for h in soon if (h.get("rain_chance") or 0) >= 40), None)
    if rain:
        said += f" Rain likely around {_clock(rain['at'])}."
        pull, notable = 1.8, True
    elif soon:
        temps = [h.get("temp_f") for h in soon if h.get("temp_f") is not None]
        if temps and max(temps) - min(temps) >= 10:
            said += f" Swinging to {temps[-1]}° by {_clock(soon[-1]['at'])}."
        else:
            said += " Holding steady for the next few hours."
    return said, notable, pull


def look_day(ctx, now):
    doc = ctx["live"]
    if not _fresh(doc, "calendar", now):
        return None
    events = []
    for e in doc["calendar"].get("events") or []:
        start = live_mod._epoch(e.get("start")) if live_mod else None
        if start and not e.get("all_day") and start > now:
            events.append((start, " ".join(str(e.get("title") or "Something").split())[:60]))
    events.sort()
    today = datetime.fromtimestamp(now).date()
    later = [(s, t) for s, t in events if datetime.fromtimestamp(s).date() == today]
    if later:
        s, t = later[0]
        mins = int((s - now) // 60)
        if mins <= 60:
            return f"“{t}” starts in {_plural(max(mins, 1), 'minute', 'minutes')}.", True, 2.5
        more = f" {_plural(len(later) - 1, 'more thing', 'more things')} after." if len(later) > 1 else ""
        return f"Next today: “{t}” at {_clock(s)}.{more}", False, 1.0
    if events:
        s, t = events[0]
        return f"Nothing more today. Tomorrow starts with “{t}” at {_clock(s)}.", False, 0.8
    return "The calendar is clear.", False, 0.6


def look_truck(ctx, now):
    t = ctx["live"].get("truck")
    if not isinstance(t, dict) or not (t.get("at") or t.get("range_mi") is not None):
        return None
    if t.get("running"):
        return "The truck is running.", True, 3.0
    if t.get("locked") is False:
        return "The truck is unlocked.", True, 3.0
    has = []
    if t.get("range_mi") is not None:
        has.append(f"about {t['range_mi']} miles of range")
    if t.get("fuel_pct") is not None:
        has.append(f"{t['fuel_pct']}% fuel")
    if not has and not t.get("locked"):
        return None
    said = "The truck is locked" if t.get("locked") else "The truck has"
    if has:
        said += (" with " if t.get("locked") else " ") + " and ".join(has)
    low = t.get("range_mi") is not None and t["range_mi"] < 60
    return said + "." + (" Running low." if low else ""), low, 2.0 if low else 1.0


def look_sites(ctx, now):
    doc = ctx["live"]
    up = doc.get("uptime") if _fresh(doc, "uptime", now) else None
    errs = doc.get("sites") if _fresh(doc, "sites", now) else None
    if up is None and errs is None:
        return None
    down = [d for d in (up or {}).get("down") or [] if isinstance(d, dict)]
    if down:
        names = [str(d.get("site") or "a site") for d in down]
        lead = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"{lead} {'isn’t' if len(names) == 1 else 'aren’t'} answering.", True, 2.5
    n = (errs or {}).get("open_errors") or 0
    if n:
        return f"{_plural(n, 'site error is', 'site errors are')} open.", True, 1.5
    checked = (up or {}).get("checked")
    return (f"All {checked} sites answering." if checked else "Every site is answering."), False, 1.0


def look_mail(ctx, now):
    doc = ctx["live"]
    if not _fresh(doc, "mail", now):
        return None
    m = doc["mail"]
    n = m.get("unread") or 0
    if not n:
        return "The inbox is clear.", False, 0.7
    recent = [r for r in m.get("recent") or [] if isinstance(r, dict)]
    who = f", newest from {' '.join(str(recent[0].get('from') or 'someone').split())[:40]}" if recent else ""
    return f"{_plural(n, 'unread message', 'unread messages')}{who}.", n >= 5, 1.2


def look_operations(ctx, now):
    jobs = [j for j in ctx["jobs"] if isinstance(j, dict)]
    going = [j for j in jobs if j.get("status") == "running"]
    queued = [j for j in jobs if j.get("status") == "queued"]
    done = [j for j in jobs if j.get("status") not in ("running", "queued")]
    def name(j):
        return " ".join(str(j.get("label") or j.get("asked") or j.get("task") or "an operation").split())[:60]
    if going:
        extra = f" {_plural(len(queued), 'more is', 'more are')} lined up." if queued else ""
        if len(going) == 1:
            return f"Still working on “{name(going[0])}”.{extra}", False, 2.0
        return f"{_plural(len(going), 'operation', 'operations')} underway, “{name(going[0])}” among them.{extra}", False, 2.0
    if queued:
        return f"“{name(queued[0])}” is lined up next.", False, 1.5
    if done:
        failed = [j for j in done if j.get("status") in ("failed", "error")]
        if failed:
            return f"“{name(failed[0])}” didn’t finish.", True, 1.2
        return f"Finished “{name(done[0])}” a while ago. Nothing else underway.", False, 0.6
    return None


def body():
    """The machine Sunday runs on, read from the system: temperature, load, memory, disk, uptime."""
    out = {}
    try:
        out["temp"] = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text().strip()) / 1000
    except (OSError, ValueError):
        pass
    try:
        out["load"] = os.getloadavg()[0] / (os.cpu_count() or 1)
    except (OSError, AttributeError):
        pass
    try:
        info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        total = int(info["MemTotal"].split()[0])
        free = int(info["MemAvailable"].split()[0])
        out["mem_free"] = free / total
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        pass
    try:
        du = shutil.disk_usage(str(Path.home()))
        out["disk"] = du.used / du.total
    except OSError:
        pass
    try:
        out["up"] = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return out


def look_self(ctx, now):
    b = body()
    if not b:
        return None
    bits, notable = [], False
    if "temp" in b:
        bits.append(f"core at {round(b['temp'])}°")
        notable |= b["temp"] >= 75
    if "load" in b:
        bits.append("running light" if b["load"] < 0.5 else "working hard" if b["load"] >= 1 else "busy")
    if "mem_free" in b:
        bits.append(f"{round(b['mem_free'] * 100)}% of memory free")
        notable |= b["mem_free"] < 0.1
    if "disk" in b and b["disk"] >= 0.85:
        bits.append(f"storage {round(b['disk'] * 100)}% full")
        notable = True
    said = (cap(", ".join(bits)) + ".") if bits else ""
    if "up" in b:
        days = int(b["up"] // 86400)
        said += f" Awake {days} day{'s' if days != 1 else ''}." if days else " Awake since earlier today."
    return said.strip(), notable, 2.0 if notable else 1.0


def look_rest(ctx, now):
    return random.choice([
        "Quiet hours. Keeping an ear open.",
        "Resting. Everything is steady.",
        "Low and slow for the night.",
        "Dimmed down. Still listening.",
    ]), False, 1.0


LOOKS = {"conversations": look_conversations, "sky": look_sky, "day": look_day, "truck": look_truck,
         "sites": look_sites, "mail": look_mail, "operations": look_operations, "self": look_self,
         "rest": look_rest}


def hour_weights(hour: int) -> dict:
    w = dict(BASE)
    if _night(hour):
        for k in w:
            w[k] *= 0.3
        w.update(rest=3.0, self=w["self"] * 5, sites=w["sites"] * 2)
    elif hour < 10:
        w.update(sky=w["sky"] * 2, day=w["day"] * 2.2)
    elif hour < 18:
        w.update(conversations=w["conversations"] * 1.6, sites=w["sites"] * 1.4, mail=w["mail"] * 1.3)
    else:
        w.update(truck=w["truck"] * 1.5, sky=w["sky"] * 1.2)
    return w


class Rhythm:
    def __init__(self, data_dir, chats=None, jobs=None, on_change=None, log=None):
        self.data = Path(data_dir)
        self.path = self.data / "rhythm.json"
        self.chats = chats or (lambda: [])
        self.jobs = jobs or (lambda: [])
        self.on_change = on_change
        self.log = log
        self.doing = ""
        self.pulls = {k: 1.0 for k in LOOKS}
        self.lately = []
        self.last_kinds = []
        self.reacted = None      # (how, when) of the last reaction
        self.waiting_seen = set()
        self._wake = asyncio.Event()
        self._next = None
        self._load()

    # -------------------------------------------------------------- state

    def _load(self):
        doc = read_json(self.path)
        for k, v in (doc.get("pulls") or {}).items():
            if k in self.pulls and isinstance(v, (int, float)):
                self.pulls[k] = _in_range(float(v))
        self.lately = [t for t in doc.get("lately") or [] if isinstance(t, dict) and t.get("id")][:KEEP]
        self.last_kinds = [t.get("kind") for t in self.lately[:3]]

    def _save(self):
        try:
            write_json(self.path, {"pulls": self.pulls, "lately": self.lately})
        except OSError:
            if self.log:
                self.log.warning("rhythm: could not keep its state in %s", self.path)

    def context(self) -> dict:
        try:
            chats = list(self.chats() or [])
        except Exception:
            if self.log:
                self.log.exception("rhythm: the conversations could not be read")
            chats = []
        try:
            jobs = list(self.jobs() or [])
        except Exception:
            if self.log:
                self.log.exception("rhythm: the jobs could not be read")
            jobs = []
        doc = {}
        if live_mod is not None:
            try:
                doc = live_mod.read(self.data) or {}
            except (OSError, ValueError):
                doc = {}
            except Exception:
                if self.log:
                    self.log.exception("rhythm: live.json could not be read")
                doc = {}
        return {"chats": chats, "jobs": jobs, "live": doc}

    def mood(self, ctx=None, now=None) -> str:
        ctx = ctx or self.context()
        now = now or time.time()
        hour = datetime.fromtimestamp(now).hour
        if any(r.get("status") == "waiting" for r in ctx["chats"] if isinstance(r, dict)):
            return "Attentive"
        presence = _presence(ctx)
        if presence.get("home") is False:
            return "Keeping watch"
        if _night(hour):
            return "Resting"
        busy = sum(1 for r in ctx["chats"] if isinstance(r, dict) and r.get("status") == "working")
        busy += sum(1 for j in ctx["jobs"] if isinstance(j, dict) and j.get("status") == "running")
        if busy >= 2:
            return "Busy"
        if self.reacted and now - self.reacted[1] < 1800:
            return "Pleased" if self.reacted[0] == "more" else "Reflective"
        return random.Random(datetime.fromtimestamp(now).strftime("%Y%m%d%H")).choice(CALM)

    def view(self) -> dict:
        lately = self.lately[:SHOWN]
        return {"mood": self.mood(), "doing": self.doing, "thought": lately[0] if lately else None, "lately": lately,
                "attention": {k: round(v, 2) for k, v in self.pulls.items() if k != "rest"}}

    def _changed(self):
        if self.on_change:
            try:
                self.on_change(self.view())
            except Exception:
                if self.log:
                    self.log.exception("rhythm: the popups could not be told")

    # -------------------------------------------------------------- choosing and thinking

    def choose(self, ctx, now, prefer=None):
        found = {}
        for kind, look in LOOKS.items():
            if kind == "rest" and not _night(datetime.fromtimestamp(now).hour):
                continue
            try:
                got = look(ctx, now)
            except Exception:
                if self.log:
                    self.log.exception("rhythm: %s could not look", kind)
                got = None
            if got and got[0]:
                found[kind] = got
        if not found:
            return None, None
        if prefer in found:
            return prefer, found[prefer]
        base = hour_weights(datetime.fromtimestamp(now).hour)
        presence = _presence(ctx)
        weights = {}
        for kind, (_, _, pull) in found.items():
            w = base.get(kind, 0.5) * pull * self.pulls.get(kind, 1.0)
            if presence.get("home") is False and kind in ("truck", "sites"):
                w *= 1.6
            if self.last_kinds[:1] == [kind]:
                w *= 0.1
            elif kind in self.last_kinds:
                w *= 0.5
            weights[kind] = max(w, 0.001)
        kind = random.choices(list(weights), weights=list(weights.values()))[0]
        return kind, found[kind]

    async def think(self, prefer=None, linger=True):
        now = time.time()
        ctx = self.context()
        kind, got = self.choose(ctx, now, prefer)
        if kind is None:
            return None
        self.doing = DOING[kind]
        self._changed()
        if linger:
            await asyncio.sleep(random.uniform(*DOING_FOR))
        # Read again after the pause: what it says is what is true when it says it.
        ctx = self.context()
        try:
            again = LOOKS[kind](ctx, time.time())
        except Exception:
            if self.log:
                self.log.exception("rhythm: %s could not look again", kind)
            again = None
        said, notable, _ = again or got
        thought = {"id": f"{int(now * 1000):x}{random.randrange(4096):03x}", "kind": kind, "said": said,
                   "at": int(time.time() * 1000), "notable": bool(notable), "open": OPENS.get(kind, ""),
                   "reaction": None}
        # What keeps finding something gains pull; what keeps finding nothing loses a little.
        p = self.pulls.get(kind, 1.0) * (1.04 if notable else 0.985)
        self.pulls = {k: 1 + (v - 1) * 0.998 for k, v in self.pulls.items()}
        self.pulls[kind] = _in_range(p)
        self.lately = [thought, *self.lately][:KEEP]
        self.last_kinds = [kind, *self.last_kinds][:3]
        self.doing = ""
        self._save()
        self._changed()
        if self.log:
            self.log.info("rhythm: %s -> %s", kind, said)
        return thought

    def react(self, tid: str, how: str) -> bool:
        if how not in ("more", "less"):
            return False
        for t in self.lately:
            if t.get("id") == tid:
                if t.get("reaction") == how:
                    return False
                t["reaction"] = how
                kind = t.get("kind")
                if kind in self.pulls:
                    p = self.pulls[kind] * (1.35 if how == "more" else 0.6)
                    self.pulls[kind] = _in_range(p)
                self.reacted = (how, time.time())
                self._save()
                self._changed()
                if self.log:
                    self.log.info("rhythm: he wants %s %s (pull %.2f)", how, kind, self.pulls.get(kind, 1))
                return True
        return False

    def saw_chats(self, rows):
        """A conversation that has just begun waiting on him wakes the rhythm, to look at it now."""
        waiting = {r.get("id") for r in rows or [] if isinstance(r, dict) and r.get("status") == "waiting"}
        new = waiting - self.waiting_seen
        self.waiting_seen = waiting
        if new:
            self._next = "conversations"
            self._wake.set()
        else:
            self._changed()   # the mood can turn on the list alone

    async def keep(self):
        await asyncio.sleep(random.uniform(20, 60))
        while True:
            prefer, self._next = self._next, None
            try:
                await self.think(prefer)
            except asyncio.CancelledError:
                raise
            except Exception:
                if self.log:
                    self.log.exception("rhythm: a pursuit failed")
                self.doing = ""
            gap = random.uniform(*(NIGHT_GAP if _night(datetime.now().hour) else DAY_GAP))
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), gap)
            except asyncio.TimeoutError:
                pass


if __name__ == "__main__":
    data = Path(os.environ.get("VOICE_DATA", HERE / "data"))
    r = Rhythm(data)
    if sys.argv[1:] == ["pulls"]:
        print(json.dumps(r.pulls, indent=2))
        sys.exit(0)
    asyncio.run(r.think(linger=False))
    print(json.dumps(r.view(), indent=2))
