#!/usr/bin/env python3
"""What is true right now, kept fresh in the background, so Sunday can answer most "what's",
"is" and "when's" questions without stopping to look anything up.

A lookup costs seconds the voice can't spare: Sunday should start answering within two and a
half. So the server starts `run()` as a task, and once a minute it reads each source of a fact
that changes during the day and writes what it found to DATA/live.json (DATA is $VOICE_DATA,
by default ~/voice-assistant/data). `text()` turns that file into a short block for the front
of the voice model's prompt, and InstantAnswerService.py answers straight from the file.

    weather    Open-Meteo's forecast for the owner's town (the profile's home.place, home.lat
               and home.lon, else Houston, as in the car's BriefingConfig.py), every five minutes;
               the current reading only changes every fifteen. No key, and the request carries the
               town's centre rounded to two decimals, nothing finer.
    truck      what the car gateway already keeps in ~/sunday-phone/state: its last status read,
               the remote commands the truck confirmed, and the drive briefing's times. Files
               only, so nothing here asks Uconnect anything or wakes the truck.
    sites      open browser-error tickets (label auto-report, the ones the error reporter files
               and the public status page counts) in the errors repository, from GitHub every
               five minutes.
    watch      the Garmin watch's figures for today and last night's sleep, from Garmin every ten
               minutes (GarminService.py).
    uptime     which sites the uptime monitor has down, from the state file it writes every
               minute.
    calendar   the Mac's push, DATA/live-mac.json, written every minute by clients/MacLive.py:
    mail       the next day and a half of events, unread mail in Apple Mail, the app in front
               and how long since the Mac was touched.
    presence   what the server itself knows (presence_fn: which computer the owner is at, whether
               the owner is home, which computers are playing sound), with the Mac's push filling
               in what it doesn't know.

Every source stands alone. One that fails is logged once, keeps what it had along with the time
that was true, and is tried again the next minute; nothing waits on it. Each section carries its
own "at", so a reader can tell a reading five seconds old from one five hours old, and `text()`
leaves out whatever is too old to say as current. No model is asked anything here.

    LivePictureService.py now        the block text() gives, as the voice model would see it
    LivePictureService.py refresh    read every source once, and say what each gave and how long it took
"""

import asyncio
import inspect
import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from utils.files.FileUtility import read_json, write_json
from services.pictures.LiveSourceService import (  # noqa: F401
    TIMEOUT, fetch_sites, fetch_truck, fetch_uptime, fetch_weather, home_town, parse_issues, parse_weather,
    truck_section, uptime_section, weather_url)
from services.watches import GarminService as garmin
from utils.pictures.LivePictureTextUtility import CAPS, _render
from utils.pictures.LivePictureUtility import CT, STALE, _epoch, _fresh, _iso, _num, _when  # noqa: F401

log = logging.getLogger("voice")

HOME = Path.home()
DATA = Path(os.environ.get("VOICE_DATA", HOME / "voice-assistant" / "data"))

TICK = 60
# The age of the Mac's push at each pass, newest last, for the routine watchdog on this Pi to count
# how often it was over a minute old (intelligence: RoutineWatchdogService.py). Two hours of passes.
AGES_FILE, AGES_KEEP = "live-mac-ages.json", 120
# How often each source is read once it has succeeded; one that failed is tried every tick.
EVERY = {"weather": 300, "sites": 300, "uptime": 60, "truck": 60, "watch": 600}

LIMIT = 1200
# Typing or pointing at a computer this recently counts as being at it (the server's
# AT_COMPUTER, the same five minutes).
AT_COMPUTER = 300


def read(data_dir=None) -> dict:
    """live.json as it stands, or {} where there is none yet."""
    return read_json(Path(data_dir or DATA) / "live.json")


def write_atomic(path, doc):
    """Write the whole file or nothing, so a reader never sees half of one. The temp name carries the
    pid, so a hand-run `refresh` beside the server's loop can't write into the server's temp file."""
    write_json(path, doc, fsync=True, parents=True, encoding="utf-8", separators=(",", ":"), ensure_ascii=False)


def _valid_calendar(sec) -> bool:
    return isinstance(sec, dict) and _num(sec.get("at")) is not None and isinstance(sec.get("events"), list) \
        and all(isinstance(e, dict) and isinstance(e.get("title"), str) and _epoch(e.get("start")) is not None
                for e in sec["events"])


def _valid_mail(sec) -> bool:
    return isinstance(sec, dict) and _num(sec.get("at")) is not None and isinstance(sec.get("unread"), int) \
        and isinstance(sec.get("recent", []), list)


def build_presence(told, mac, now) -> dict:
    """Presence from the server (`told`), gaps filled by the Mac's report: used within five minutes and
    unlocked means at the Mac, and the Mac on the home network then means home."""
    p = {"at": now, "home": None, "at_computer": None, "front_app": None, "playing": []}
    told = told if isinstance(told, dict) else {}
    if isinstance(told.get("home"), bool):
        p["home"] = told["home"]
    if told.get("at_computer"):
        p["at_computer"] = str(told["at_computer"])
    if isinstance(told.get("playing"), (list, tuple, set)):
        p["playing"] = sorted({str(m) for m in told["playing"] if m})
    if told.get("front_app"):
        p["front_app"] = str(told["front_app"])
    if _fresh(mac, "presence", now):
        mac_at = _num(mac["at"])
        idle = _num(mac.get("idle_s"))
        if idle is not None:
            p["mac_idle_s"] = int(idle + max(0.0, now - mac_at))
        here = idle is not None and p["mac_idle_s"] <= AT_COMPUTER and not mac.get("locked")
        if p["at_computer"] is None and here:
            p["at_computer"] = "mac"
        if p["front_app"] is None and mac.get("front_app") and not mac.get("locked"):
            p["front_app"] = str(mac["front_app"])
        if p["home"] is None and here and isinstance(mac.get("home"), bool):
            p["home"] = mac["home"]
    return p


SOURCES = {"weather": fetch_weather, "truck": fetch_truck, "sites": fetch_sites, "uptime": fetch_uptime,
           "watch": garmin.section}


def summary(name, sec, now) -> str:
    """One line on what a source gave, for `LivePictureService.py refresh`."""
    sec = sec or {}
    if name == "weather":
        n = sec.get("now") or {}
        return "%s°F, %s in %s" % (n.get("temp_f"), n.get("desc"), sec.get("place"))
    if name == "truck":
        bits = ["last reported %s" % _when(sec["at"], now) if sec.get("at") else "no report time"]
        if sec.get("range_mi") is not None:
            bits.append("%d mi range" % sec["range_mi"])
        bits.append("locked=%s running=%s" % (sec.get("locked"), sec.get("running")))
        return ", ".join(bits)
    if name == "sites":
        return "%d open site errors" % sec.get("open_errors", 0)
    if name == "uptime":
        return "%d checked, %d down" % (sec.get("checked", 0), len(sec.get("down") or []))
    if name == "watch":
        return "last synced %s" % _when(sec["at"], now) if sec.get("at") else "nothing from the watch"
    if name == "mac":
        return sec.get("summary", "")
    if name == "presence":
        return "home=%s at_computer=%s front_app=%s playing=%s" % (
            sec.get("home"), sec.get("at_computer"), sec.get("front_app"), sec.get("playing"))
    return ""


class Live:
    """The live picture and the bookkeeping that keeps it: what each source last gave, when it
    was last tried and last succeeded, and the last error it was logged with."""

    def __init__(self, data_dir=None, presence_fn=None):
        self.dir = Path(data_dir or DATA)
        self.path = self.dir / "live.json"
        self.mac_path = self.dir / "live-mac.json"
        self.ages_path = self.dir / AGES_FILE
        self.presence_fn = presence_fn
        # What was there before a restart is kept, each section with its own old "at".
        self.doc = read(self.dir)
        self.doc.pop("at", None)
        self.tried, self.done, self.errors = {}, {}, {}
        # A read that overran its timeout goes on in its thread until its own socket timeout
        # ends it; until then the source isn't started a second time beside it.
        self.busy = set()

    def due(self, name, now) -> bool:
        if name in self.busy or now - self.tried.get(name, 0) < TICK - 1:
            return False
        return now - self.done.get(name, 0) >= EVERY[name] - 1

    def failed(self, name, err):
        msg = str(err) or type(err).__name__
        if self.errors.get(name) != msg:
            log.warning("live: %s failed, keeping what it had: %s", name, msg, exc_info=err)
        self.errors[name] = msg

    def worked(self, name):
        if self.errors.pop(name, None) is not None:
            log.info("live: %s is back", name)

    async def _blocking(self, name, now):
        began = time.monotonic()
        fn, old = SOURCES[name], self.doc.get(name)

        def call():
            try:
                return fn(now, old)
            finally:
                self.busy.discard(name)

        self.busy.add(name)
        try:
            sec = await asyncio.wait_for(asyncio.to_thread(call), TIMEOUT[name])
            return name, sec, None, time.monotonic() - began
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            return name, None, TimeoutError("no answer in %d s" % TIMEOUT[name]), time.monotonic() - began
        except Exception as e:  # any source's failure is its own and nobody else's
            return name, None, e, time.monotonic() - began

    def merge_mac(self, now) -> dict:
        """Take the calendar and mail from the Mac's push where they are newer than what is here,
        and hand back its presence report. A malformed section is refused and the old one kept."""
        push = read_json(self.mac_path)
        if not push:
            raise LookupError("no push from the Mac at %s" % self.mac_path)
        took = []
        for key, valid in (("calendar", _valid_calendar), ("mail", _valid_mail)):
            sec = push.get(key)
            if sec is None:
                continue
            if not valid(sec):
                raise ValueError("the Mac's %s section is malformed" % key)
            if _num(sec["at"]) > (_num((self.doc.get(key) or {}).get("at")) or 0):
                self.doc[key] = sec
                took.append(key)
        at = _num(push.get("at"))
        if at is None or now - at > STALE["calendar"]:
            raise LookupError("the Mac hasn't pushed for over %d minutes" % (STALE["calendar"] // 60))
        cal, mail = self.doc.get("calendar") or {}, self.doc.get("mail") or {}
        return {"presence": push.get("presence"),
                "summary": "pushed %d s ago: %d events, %s unread%s" % (
                    now - at, len(cal.get("events") or []), mail.get("unread", "?"),
                    "" if took else " (nothing newer)")}

    def note_mac_age(self, now):
        """Add this pass's age of the Mac's push, in whole seconds (-1 when there is no file), to the
        samples the watchdog counts. A failure here is logged and costs nothing else."""
        try:
            age = int(now - self.mac_path.stat().st_mtime)
        except OSError:
            age = -1
        try:
            samples = (read_json(self.ages_path) or {}).get("samples") or []
            write_atomic(self.ages_path, {"samples": (samples + [[int(now), age]])[-AGES_KEEP:]})
            self.worked("ages")
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.failed("ages", e)

    async def refresh(self, force=False) -> dict:
        """One pass: every source that is due, the blocking ones side by side in threads, then
        live.json written whole. Returns {source: {"ok", "took", "summary" or "error"}}."""
        now = time.time()
        report = {}
        names = [n for n in SOURCES if force or self.due(n, now)]
        for n in names:
            self.tried[n] = now
        jobs = [asyncio.ensure_future(self._blocking(n, now)) for n in names]

        # The Mac's push and presence are quick reads of a file and of the server's own state,
        # done here on the loop: presence_fn reads the server's globals, so not from a thread.
        began = time.monotonic()
        mac = None
        self.note_mac_age(now)
        try:
            mac = self.merge_mac(now)
            self.worked("mac")
            report["mac"] = {"ok": True, "took": time.monotonic() - began, "summary": mac["summary"]}
        except Exception as e:
            self.failed("mac", e)
            report["mac"] = {"ok": False, "took": time.monotonic() - began, "error": str(e)}
        began = time.monotonic()
        told = None
        if self.presence_fn is not None:
            try:
                told = self.presence_fn()
                if inspect.isawaitable(told):
                    told = await asyncio.wait_for(told, 2)
                self.worked("presence")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.failed("presence", e)
        mac_presence = (mac or {}).get("presence")
        if mac_presence is None:
            # A push too old to merge still carries a presence report, which build_presence dates.
            mac_presence = read_json(self.mac_path).get("presence")
        self.doc["presence"] = build_presence(told, mac_presence, now)
        report["presence"] = {"ok": True, "took": time.monotonic() - began,
                              "summary": summary("presence", self.doc["presence"], now)}

        for name, sec, err, took in await asyncio.gather(*jobs):
            if err is None and isinstance(sec, dict):
                self.doc[name] = sec
                self.done[name] = now
                self.worked(name)
                report[name] = {"ok": True, "took": took, "summary": summary(name, sec, now)}
            else:
                err = err or ValueError("gave nothing")
                self.failed(name, err)
                report[name] = {"ok": False, "took": took, "error": str(err)}
        try:
            write_atomic(self.path, {"at": now, **self.doc})
        except OSError as e:
            self.failed("write", e)
        else:
            self.worked("write")
        return report


async def run(data_dir=None, presence_fn=None):
    """Refresh DATA/live.json every minute until cancelled; run as a task on the server's loop. presence_fn
    returns (or awaits to) a dict of home, at_computer ("mac"/"pc"/None), playing, front_app."""
    live = Live(data_dir, presence_fn)
    town = home_town()[0]
    log.info("live: keeping %s fresh every %d s (weather for %s)", live.path, TICK, town)
    while True:
        began = time.monotonic()
        try:
            await live.refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("live: a refresh failed; the next one is in a minute")
        await asyncio.sleep(max(1.0, TICK - (time.monotonic() - began)))


def text(data_dir=None, now=None) -> str:
    """What's true right now, for the front of the voice model's prompt: at most LIMIT
    characters, stale sections left out, "" when there is nothing fresh to say."""
    doc = read(data_dir)
    if not doc:
        return ""
    now = time.time() if now is None else float(now)
    out = ""
    for caps in CAPS:   # roomiest first; tighter until it fits
        out = _render(doc, now, caps)
        if len(out) <= LIMIT:
            return out
    lines = out.split("\n")
    while len("\n".join(lines)) > LIMIT and len(lines) > 2:
        lines.pop()
    return "\n".join(lines)[:LIMIT]


def main(argv) -> int:
    verb = argv[0] if argv else "now"
    if verb == "now":
        print(text(DATA) or "(nothing fresh in %s)" % (DATA / "live.json"))
        return 0
    if verb == "refresh":
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        live = Live(DATA)
        report = asyncio.run(live.refresh(force=True))
        for name in ("weather", "truck", "sites", "uptime", "watch", "mac", "presence"):
            r = report.get(name)
            if r:
                print("%-9s %-6s %5.2f s  %s" % (name, "ok" if r["ok"] else "FAILED", r["took"], r.get("summary") or r.get("error")))
        print("\nwrote %s\n" % live.path)
        print(text(DATA))
        return 0 if any(r["ok"] for r in report.values()) else 1
    print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
