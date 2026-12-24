#!/usr/bin/env python3
"""What is true right now, kept fresh in the background, so Sunday can answer most "what's",
"is" and "when's" questions without stopping to look anything up.

A lookup costs seconds the voice can't spare: Sunday should start answering within two and a
half. So the server starts `run()` as a task, and once a minute it reads each source of a fact
that changes during the day and writes what it found to DATA/live.json (DATA is $VOICE_DATA,
by default ~/voice-assistant/data). `text()` turns that file into a short block for the front
of the voice model's prompt, and InstantAnswerService.py answers straight from the file.

    weather    Open-Meteo's forecast for his town (the profile's home.place, home.lat and
               home.lon, else Houston, as in the car's BriefingService.py), every five minutes; the
               current reading only changes every fifteen. No key, and the request carries the
               town's centre rounded to two decimals, nothing finer.
    truck      what the car gateway already keeps in ~/sunday-phone/state: its last status read,
               the remote commands the truck confirmed, and the drive briefing's times. Files
               only, so nothing here asks Uconnect anything or wakes the truck.
    sites      open browser-error tickets (label auto-report, the ones the error reporter files
               and the public status page counts) in the errors repository, from GitHub every
               five minutes.
    watch      his Garmin watch's figures for today and last night's sleep, from Garmin every ten
               minutes (GarminService.py).
    uptime     which sites the uptime monitor has down, from the state file it writes every
               minute.
    calendar   the Mac's push, DATA/live-mac.json, written every minute by clients/MacLive.py:
    mail       his next day and a half of events, unread mail in Apple Mail, the app in front
               and how long since he touched the Mac.
    presence   what the server itself knows (presence_fn: which computer he is at, whether he
               is home, which computers are playing sound), with the Mac's push filling in what
               it doesn't know.

Every source stands alone. One that fails is logged once, keeps what it had along with the time
that was true, and is tried again the next minute; nothing waits on it. Each section carries its
own "at", so a reader can tell a reading five seconds old from one five hours old, and `text()`
leaves out whatever is too old to say as current. No model is asked anything here.

    LivePictureService.py now        the block text() gives, as the voice model would see it
    LivePictureService.py refresh    read every source once, and say what each gave and how long it took
"""

import asyncio
import inspect
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from constants.profiles import OwnerConfig as owner_config  # the owner's names and hosts; see OwnerConfig.py
from utils.files.FileUtility import read_json, write_json
from utils.environments.EnvironmentUtility import machine_env
from services.watches import GarminService as garmin

log = logging.getLogger("voice")

HOME = Path.home()
DATA = Path(os.environ.get("VOICE_DATA", HOME / "voice-assistant" / "data"))
CAR_STATE = Path(os.environ.get("SUNDAY_CAR_STATE", HOME / "sunday-phone" / "state"))
UPTIME = Path(os.environ.get("SUNDAY_UPTIME_DIR", HOME / "uptime-monitor"))
REPORTER = Path(os.environ.get("SUNDAY_ERROR_REPORTER", HOME / "error-reporter" / "config.json"))
CT = ZoneInfo("America/Chicago")
USER_AGENT = "sunday-live/1.0"

# The town the car's BriefingService.py already reads the weather for, used where the profile names none.
DEFAULT_TOWN = ("Houston", 29.7604, -95.3698)

TICK = 60
# The age of the Mac's push at each pass, newest last, for the routine watchdog on this Pi to count
# how often it was over a minute old (intelligence: RoutineWatchdogService.py). Two hours of passes.
AGES_FILE, AGES_KEEP = "live-mac-ages.json", 120
# How often each source is read once it has succeeded; one that failed is tried every tick.
EVERY = {"weather": 300, "sites": 300, "uptime": 60, "truck": 60, "watch": 600}
# How long each blocking read may take before this minute gives up on it.
TIMEOUT = {"weather": 15, "sites": 20, "uptime": 5, "truck": 5, "watch": 45}
# Past this a section is not said as current. The truck has no limit: it is always said with
# the time it last reported, because "it last reported at six" is still worth saying. The watch is
# said the same way, with the time it last synced.
STALE = {"weather": 20 * 60, "calendar": 10 * 60, "mail": 10 * 60, "presence": 5 * 60,
         "sites": 15 * 60, "uptime": 5 * 60}
LIMIT = 1200
# Typing or pointing at a computer this recently counts as being at it (the server's
# AT_COMPUTER, the same five minutes).
AT_COMPUTER = 300
# The car gateway's own windows (TruckService.py), in seconds: a confirmed command, a remote-start
# cycle, a briefing play meaning still driving, and a reading from the truck itself.
COMMAND_FRESH = 15 * 60
REMOTE_START = 15 * 60
DRIVE_RECENT = 5 * 60
REPORT_FRESH = 2 * 3600

WMO = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail",
}
# By day a clear sky is said as sun.
SUNNY = {0: "sunny", 1: "mostly sunny"}


def _num(v):
    """A number, or None for anything that isn't one (a bool is not a number here)."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v):
    n = _num(v)
    return None if n is None else int(round(n))


def _get_json(url, headers=None, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _local(t) -> datetime:
    return datetime.fromtimestamp(float(t), CT)


def _clock(t) -> str:
    return _local(t).strftime("%-I:%M %p")


def _iso(t) -> str:
    return _local(t).isoformat(timespec="seconds")


def _epoch(iso):
    """An ISO 8601 time (with an offset, or Z) as epoch seconds, or None."""
    if not isinstance(iso, str) or not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CT)
    return dt.timestamp()


def _when(t, now) -> str:
    """A past or coming moment the way it is said aloud: "6:25 PM", "6:25 PM yesterday", "Tue 6:25 PM"."""
    d, today = _local(t).date(), _local(now).date()
    clock = _clock(t)
    if d == today:
        return clock
    if d == today - timedelta(days=1):
        return clock + " yesterday"
    if d == today + timedelta(days=1):
        return clock + " tomorrow"
    if abs((d - today).days) < 7:
        return _local(t).strftime("%a ") + clock
    return _local(t).strftime("%b %-d ") + clock


def _fresh(section, kind, now) -> bool:
    """The section exists and was true recently enough to say as current. A clock a little ahead
    (the Mac's against the Pi's) still counts."""
    at = _num((section or {}).get("at")) if isinstance(section, dict) else None
    return at is not None and -120 <= now - at <= STALE[kind]


def _cut(s, n) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def read(data_dir=None) -> dict:
    """live.json as it stands, or {} where there is none yet."""
    return read_json(Path(data_dir or DATA) / "live.json")


def write_atomic(path, doc):
    """Write the whole file or nothing, so a reader never sees half of one. The temp name carries the
    pid, so a hand-run `refresh` beside the server's loop can't write into the server's temp file."""
    write_json(path, doc, fsync=True, parents=True, encoding="utf-8", separators=(",", ":"), ensure_ascii=False)


def home_town():
    """(place, lat, lon): the profile's home.place, home.lat and home.lon where all three are
    set, else the town the truck's briefing reads."""
    place, lat, lon = owner_config.get("home.place"), _num(owner_config.get("home.lat")), \
        _num(owner_config.get("home.lon"))
    if place and lat is not None and lon is not None:
        return str(place), lat, lon
    return DEFAULT_TOWN


def weather_url(lat, lon) -> str:
    # Two decimals is about a kilometre: the town, never the house.
    q = {"latitude": "%.2f" % lat, "longitude": "%.2f" % lon,
         "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
                    "wind_speed_10m,is_day",
         "hourly": "temperature_2m,precipitation_probability,weather_code",
         "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                  "sunrise,sunset",
         "temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "timezone": "America/Chicago",
         "timeformat": "unixtime", "forecast_days": 3}
    return "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q, safe=",/")


def describe(code, day=True) -> str:
    code = _int(code)
    if code is None:
        return ""
    if day and code in SUNNY:
        return SUNNY[code]
    return WMO.get(code, "")


def parse_weather(raw: dict, place: str, now: float) -> dict:
    """Open-Meteo's answer (timeformat=unixtime) as live.json's weather section."""
    cur, daily, hourly = raw.get("current") or {}, raw.get("daily") or {}, raw.get("hourly") or {}
    if _num(cur.get("temperature_2m")) is None:
        raise ValueError("the forecast had no current temperature")
    today = _local(now).date()
    days = [_local(t).date() if _num(t) is not None else None for t in daily.get("time") or []]

    def at(block, name, i):
        vals = block.get(name) or []
        return vals[i] if i is not None and i < len(vals) else None

    def col(name, i):
        return at(daily, name, i)

    def day(d):
        i = days.index(d) if d in days else None
        if i is None:
            return None, None
        return {"high_f": _int(col("temperature_2m_max", i)), "low_f": _int(col("temperature_2m_min", i)),
                "rain_chance": _int(col("precipitation_probability_max", i)),
                "desc": describe(col("weather_code", i))}, i

    today_s, i0 = day(today)
    tomorrow_s, i1 = day(today + timedelta(days=1))
    sun = lambda name, i: _clock(col(name, i)) if _num(col(name, i)) is not None else None
    # The next 24 hours from the start of this one.
    start = now - now % 3600
    hours = []
    for i, t in enumerate(hourly.get("time") or []):
        t = _num(t)
        if t is None or t < start or t >= start + 24 * 3600:
            continue
        hours.append({"at": int(t), "temp_f": _int(at(hourly, "temperature_2m", i)),
                      "rain_chance": _int(at(hourly, "precipitation_probability", i)),
                      "desc": describe(at(hourly, "weather_code", i), day=False)})
    return {
        "at": now, "place": place, "date": today.isoformat(),
        "now": {"temp_f": _int(cur.get("temperature_2m")), "feels_f": _int(cur.get("apparent_temperature")),
                "desc": describe(cur.get("weather_code"), day=bool(cur.get("is_day"))),
                "wind_mph": _int(cur.get("wind_speed_10m")), "humidity": _int(cur.get("relative_humidity_2m"))},
        "today": today_s, "tomorrow": tomorrow_s,
        "sunrise": sun("sunrise", i0), "sunset": sun("sunset", i0),
        "sunrise_tomorrow": sun("sunrise", i1), "sunset_tomorrow": sun("sunset", i1),
        "hours": hours,
    }


def fetch_weather(now, old=None) -> dict:
    place, lat, lon = home_town()
    return parse_weather(_get_json(weather_url(lat, lon), timeout=TIMEOUT["weather"] - 3), place, now)


def truck_section(now, state_dir=None) -> dict:
    """The truck as the gateway last saw it, from truck-status.json, truck-events.json and briefing.json.
    Locked and running only while current by TruckService.py's windows; "at" is the truck's newest report."""
    d = Path(state_dir or CAR_STATE)
    st = read_json(d / "truck-status.json")
    events = read_json(d / "truck-events.json").get("events") or []
    brief = read_json(d / "briefing.json")
    if not st and not events:
        raise LookupError("no truck state in %s" % d)
    read_at = _num(st.get("at"))

    def back(key):
        h = _num(st.get(key))
        return read_at - h * 3600 if read_at is not None and h is not None else None

    status_at, info_at = back("hours_old"), back("hours_old_info")
    ok = sorted((e for e in events if isinstance(e, dict) and e.get("ok") and _num(e.get("at")) is not None),
                key=lambda e: _num(e["at"]))

    def last(*actions):
        return next((e for e in reversed(ok) if e.get("action") in actions), None)

    door, engine = last("lock", "unlock"), last("start", "stop")
    entered = max([_num(brief.get(k)) or 0 for k in ("last", "armed_at", "gathered_at")]) or None
    driving = _num(brief.get("last"))

    def newest(cands):
        """The newest (at, value, window) still inside its window, or None."""
        cands = [c for c in cands if c[0] is not None]
        if not cands:
            return None
        at, value, window = max(cands, key=lambda c: c[0])
        return value if -120 <= now - at <= window else None

    from_report = lambda key: str(st.get(key) or "").startswith("the truck's report")
    lock_c = []
    if st.get("locked") is not None and from_report("lock_source"):
        lock_c.append((status_at, bool(st["locked"]), REPORT_FRESH))
    if door:
        lock_c.append((_num(door["at"]), door["action"] == "lock", COMMAND_FRESH))
    # Getting in the truck after the last lock or unlock means it may have changed since.
    lock_c = [c for c in lock_c if c[0] is not None and (not entered or c[0] >= entered)]
    run_c = []
    if st.get("ignition_on") is not None and from_report("ignition_source"):
        run_c.append((status_at, bool(st["ignition_on"]), REPORT_FRESH))
    if engine:
        run_c.append((_num(engine["at"]), engine["action"] == "start",
                      REMOTE_START if engine["action"] == "start" else COMMAND_FRESH))
    if driving:
        run_c.append((driving, True, DRIVE_RECENT))

    range_mi = _int(st.get("range_miles"))
    if range_mi is None:
        # The gateway keeps an old reading only in its spoken line ("About 290 miles of range,
        # from a report at 6:25 PM"), and with the report's age beside it, so it can be dated.
        m = re.search(r"About (\d+) miles of range", str(st.get("say") or ""))
        range_mi = int(m.group(1)) if m else None
    reports = [t for t in (status_at, info_at) if t is not None] + [_num(e["at"]) for e in ok]
    newest_cmd = ok[-1] if ok else None
    return {
        "at": max(reports) if reports else read_at,
        "locked": newest(lock_c), "running": newest(run_c),
        "range_mi": range_mi, "fuel_pct": None,
        "range_at": info_at if range_mi is not None else None,
        "last_command": {"action": newest_cmd["action"], "at": _num(newest_cmd["at"])} if newest_cmd else None,
    }


def fetch_truck(now, old=None) -> dict:
    return truck_section(now)


def github_token(reporter=None) -> str:
    """The token the routines use: the environment, ~/.claude/config/machine.env, then the error
    reporter's own, then gh's. It goes in one request header to GitHub and nowhere else."""
    for name in ("GITHUB_PERSONAL_ACCESS_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            return os.environ[name]
    token = machine_env("GITHUB_PERSONAL_ACCESS_TOKEN") or (reporter or {}).get("github_token") or ""
    if token:
        return token
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def known_sites(reporter) -> set:
    names = {s.get("name") for s in read_json(UPTIME / "config.json").get("sites") or [] if isinstance(s, dict)}
    names.update((reporter or {}).get("repo_map") or {})
    names.update((reporter or {}).get("status_exclude") or [])
    return {n for n in names if n}


def parse_issues(issues, known, infrastructure, now) -> dict:
    """Open error tickets as live.json's sites section. Titles read "<site>: <what failed> (fp:<id>)";
    a prefix naming no known site is about the setup behind the sites."""
    items = []
    for i in issues or []:
        if not isinstance(i, dict) or "pull_request" in i:
            continue
        title = str(i.get("title") or "")
        prefix, sep, rest = title.partition(":")
        prefix = prefix.strip()
        named = sep and (prefix in known or (not known and 0 < len(prefix) <= 40))
        what = re.sub(r"\s*\(fp:[0-9a-f]+\)\s*$", "", rest if named else title).strip()
        labels = {str(l.get("name")) for l in i.get("labels") or [] if isinstance(l, dict)}
        items.append({"site": prefix if named else infrastructure, "title": what,
                      "since": i.get("created_at") or "",
                      "status": "parked" if "unresolved" in labels else
                                "being fixed" if "in-progress" in labels else "open"})
    items.sort(key=lambda x: x["since"])
    return {"at": now, "open_errors": len(items), "items": items}


def fetch_sites(now, old=None) -> dict:
    reporter = read_json(REPORTER)
    repo = reporter.get("errors_repo") or owner_config.get("github.tickets")
    if not repo:
        raise LookupError("no errors repository is set")
    token = github_token(reporter)
    if not token:
        raise LookupError("no GitHub token")
    issues = _get_json("https://api.github.com/repos/%s/issues?state=open&labels=auto-report&per_page=100" % repo,
                       headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"},
                       timeout=TIMEOUT["sites"] - 5)
    return parse_issues(issues, known_sites(reporter), owner_config.get("host.status_name", "Cloud Services"), now)


def uptime_section(now, monitor_dir=None) -> dict:
    """Sites the uptime monitor has down now, one row per site; paused ones are not down. "at" is the
    monitor's last write, so a stopped monitor never reads as every site up."""
    d = Path(monitor_dir or UPTIME)
    state, config = read_json(d / "state.json"), read_json(d / "config.json")
    if not state:
        raise LookupError("no uptime monitor state in %s" % d)
    names = {s.get("url"): s.get("alias_of") or s.get("name") for s in config.get("sites") or [] if isinstance(s, dict)}
    down = {}
    for url, e in state.items():
        if isinstance(e, dict) and e.get("down") and not e.get("paused"):
            name = names.get(url) or url
            since = _num(e.get("down_since")) or now
            down[name] = min(since, down.get(name, since))
    try:
        at = (d / "state.json").stat().st_mtime
    except OSError:
        at = now
    return {"at": at, "checked": len(state),
            "down": [{"site": n, "since": _iso(t)} for n, t in sorted(down.items(), key=lambda x: x[1])]}


def fetch_uptime(now, old=None) -> dict:
    return uptime_section(now)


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


CAPS = [
    {"events": 5, "mail": 3, "sites": 3, "title": 60, "extras": True},
    {"events": 3, "mail": 2, "sites": 2, "title": 45, "extras": True},
    {"events": 2, "mail": 1, "sites": 1, "title": 32, "extras": False},
]


def _clock_on(day_iso, clock):
    """"5:24 PM" on a given day as epoch seconds, or None."""
    try:
        d = date.fromisoformat(day_iso)
        t = datetime.strptime(clock, "%I:%M %p").time()
        return datetime.combine(d, t, CT).timestamp()
    except (TypeError, ValueError):
        return None


def _weather_lines(w, now, caps) -> list:
    n = w.get("now") or {}
    lines = []
    if n.get("temp_f") is not None:
        head = "Weather in %s now: %d°F" % (w.get("place") or "town", n["temp_f"])
        if n.get("feels_f") is not None and abs(n["feels_f"] - n["temp_f"]) >= 3:
            head += " (feels like %d)" % n["feels_f"]
        head += "".join([", " + n["desc"] if n.get("desc") else "",
                         ", wind %d mph" % n["wind_mph"] if n.get("wind_mph") is not None else "",
                         ", humidity %d%%" % n["humidity"] if n.get("humidity") is not None else ""]) + "."
        lines.append(head)
    # Read just after midnight, the forecast's "today" is already yesterday.
    today, tomorrow, day_iso = w.get("today"), w.get("tomorrow"), w.get("date")
    sunrise_t = w.get("sunrise_tomorrow")
    if day_iso and _local(now).date().isoformat() != day_iso:
        today, tomorrow = tomorrow, None
        day_iso = _local(now).date().isoformat()
        sunrise, sunset, sunrise_t = w.get("sunrise_tomorrow"), w.get("sunset_tomorrow"), None
    else:
        sunrise, sunset = w.get("sunrise"), w.get("sunset")

    def day(name, d):
        if not isinstance(d, dict) or d.get("high_f") is None:
            return ""
        s = "%s: high %d, low %s" % (name, d["high_f"], d.get("low_f"))
        if d.get("rain_chance") is not None:
            s += ", %d%% chance of rain" % d["rain_chance"]
        return s + (", " + d["desc"] if d.get("desc") else "") + "."

    days = " ".join(x for x in (day("Today", today), day("Tomorrow", tomorrow)) if x)
    if days:
        lines.append(days)
    if caps["extras"]:
        rise, sets = _clock_on(day_iso, sunrise), _clock_on(day_iso, sunset)
        if rise and now < rise:
            sun = "Sunrise %s, sunset %s." % (sunrise, sunset)
        elif sets and now < sets:
            sun = "Sunset %s" % sunset + ("; sunrise tomorrow %s." % sunrise_t if sunrise_t else ".")
        elif sets:
            sun = "The sun set at %s" % sunset + ("; it rises tomorrow at %s." % sunrise_t if sunrise_t else ".")
        else:
            sun = ""
        hours = [h for h in w.get("hours") or [] if isinstance(h, dict) and _num(h.get("at")) is not None
                 and _num(h["at"]) >= now - 3600 and h.get("rain_chance") is not None]
        if hours:
            peak = max(hours, key=lambda h: h["rain_chance"])
            if peak["rain_chance"] >= 30:
                rain = "Rain chance peaks at %d%% around %s." % (peak["rain_chance"], _when(peak["at"], now))
            else:
                rain = "Rain unlikely in the next 24 hours."
        else:
            rain = ""
        if sun or rain:
            lines.append(" ".join(x for x in (sun, rain) if x))
    return lines


def _calendar_line(cal, now, caps) -> str:
    today = _local(now).date()
    tomorrow = today + timedelta(days=1)
    todays, tomorrows = [], []
    for e in cal.get("events") or []:
        start, end = _epoch(e.get("start")), _epoch(e.get("end"))
        if start is None:
            continue
        end = end if end is not None and end >= start else start
        title = _cut(e.get("title") or "(no title)", caps["title"])
        where = e.get("calendar") or ""
        tag = " (%s)" % where if where and where != "Work" else ""
        if caps["extras"] and e.get("location"):
            tag += " at " + _cut(e["location"], 30)
        if e.get("all_day"):
            # An all-day event covers its first day through the day its end falls just before.
            first, last = _local(start).date(), _local(max(start, end - 1)).date()
            if first <= today <= last:
                todays.append((start, "all day: " + title + tag))
            if first <= tomorrow <= last:
                tomorrows.append((start, "all day: " + title + tag))
            continue
        if end <= now:
            continue
        if _local(start).date() <= today:
            if start <= now:
                todays.append((start, "now until %s: %s%s" % (_clock(end), title, tag)))
            else:
                todays.append((start, "%s %s%s" % (_clock(start), title, tag)))
        elif _local(start).date() == tomorrow:
            tomorrows.append((start, "%s %s%s" % (_clock(start), title, tag)))

    def listed(items, none):
        if not items:
            return none
        items = [s for _, s in sorted(items, key=lambda x: x[0])]
        shown = items[:caps["events"]]
        more = len(items) - len(shown)
        return "; ".join(shown) + (" (and %d more)" % more if more else "")

    return "Calendar, rest of today: %s. Tomorrow (%s): %s." % (
        listed(todays, "nothing"), _local(now + 86400).strftime("%A"), listed(tomorrows, "nothing"))


def _mail_line(mail, now, caps) -> str:
    where = ", ".join(mail.get("accounts") or []) or "Apple Mail"
    scope = "%s inbox" % where
    if mail.get("not_read"):
        scope += "; %s mail not included" % " or ".join(mail["not_read"])
    s = "Mail (%s): %d unread" % (scope, mail.get("unread", 0))
    recent = [m for m in mail.get("recent") or [] if isinstance(m, dict)][:caps["mail"]]
    if recent:
        bits = []
        for m in recent:
            at = _epoch(m.get("at"))
            bits.append("%s, \"%s\"%s" % (_cut(m.get("from") or "someone", 30), _cut(m.get("subject") or "", caps["title"]),
                                          " (%s)" % _when(at, now) if at else ""))
        s += "; newest: " + "; ".join(bits)
    return s + "."


def _truck_line(t, now) -> str:
    bits = []
    at = _num(t.get("at"))
    head = "Truck: last reported %s" % _when(at, now) if at else "Truck: no report time known"
    state = []
    if t.get("running") is not None:
        state.append("running" if t["running"] else "off")
    if t.get("locked") is not None:
        state.append("locked" if t["locked"] else "unlocked")
    if state:
        bits.append(" and ".join(state) + " now")
    else:
        bits.append("whether it's locked or running isn't known now")
    if t.get("range_mi") is not None:
        r_at = _num(t.get("range_at"))
        bits.append("about %d miles of range%s" % (t["range_mi"], " as of %s" % _when(r_at, now) if r_at else ""))
    if t.get("fuel_pct") is not None:
        bits.append("%d%% fuel" % t["fuel_pct"])
    cmd = t.get("last_command")
    if isinstance(cmd, dict) and cmd.get("action") and _num(cmd.get("at")):
        bits.append("last confirmed remote %s %s" % (cmd["action"], _when(cmd["at"], now)))
    return head + "; " + "; ".join(bits) + "."


def _watch_line(w, now) -> str:
    at = _num(w.get("at"))
    if at is None:
        return "Watch: nothing synced in the last week."
    today = _local(now).date().isoformat()
    bits = [garmin.figures(w)]
    if w.get("heart_rate") and _num(w.get("heart_rate_at")):
        bits.append("heart rate %d at %s" % (w["heart_rate"], _when(w["heart_rate_at"], now)))
    night = w.get("sleep")
    if isinstance(night, dict) and night.get("date") == today:
        bits.append("last night %s" % garmin.night_line(night))
    elif w.get("date") == today:
        bits.append("no sleep recorded last night")
    day = "today" if w.get("date") == today else "on %s" % w.get("date")
    return "Watch, last synced %s; %s: %s." % (_when(at, now), day, "; ".join(b for b in bits if b))


def _sites_line(sites, up, now, caps) -> str:
    parts = []
    if sites is not None:
        items = [i for i in sites.get("items") or [] if isinstance(i, dict)]
        if not items:
            parts.append("no open site errors")
        else:
            shown = []
            for i in items[:caps["sites"]]:
                since = _epoch(i.get("since"))
                extra = ", ".join(x for x in ("since " + _when(since, now) if since else "",
                                              i.get("status") if i.get("status") in ("being fixed", "parked") else "") if x)
                shown.append("%s: %s%s" % (i.get("site"), _cut(i.get("title"), caps["title"]),
                                           " (%s)" % extra if extra else ""))
            more = len(items) - len(shown)
            parts.append("%d open site error%s: %s%s" % (len(items), "" if len(items) == 1 else "s", "; ".join(shown),
                                                       " (and %d more)" % more if more else ""))
    if up is not None:
        down = [d for d in up.get("down") or [] if isinstance(d, dict)]
        if down:
            parts.append("DOWN now: " + "; ".join("%s (since %s)" % (d.get("site"), _when(_epoch(d.get("since")) or now, now))
                                                for d in down))
        else:
            parts.append("every monitored site is up")
    return ("Sites: " + "; ".join(parts) + ".") if parts else ""


def _presence_line(p, now) -> str:
    bits = []
    where = p.get("at_computer")
    if where:
        name = {"mac": "the Mac", "pc": "the PC"}.get(str(where).lower(), str(where))
        app = " (%s in front)" % p["front_app"] if p.get("front_app") and str(where).lower() == "mac" else ""
        bits.append("at %s now%s" % (name, app))
    elif p.get("mac_idle_s") is not None:
        bits.append("not at a computer in the last 5 minutes (last at the Mac %s)" % _when(now - p["mac_idle_s"], now))
    if p.get("home") is True:
        bits.append("home")
    elif p.get("home") is False:
        bits.append("away from home")
    if p.get("playing"):
        bits.append("sound playing on " + ", ".join(p["playing"]))
    return ("Presence: " + "; ".join(bits) + ".") if bits else ""


def _render(doc, now, caps) -> str:
    at = _num(doc.get("at")) or now
    lines = ["What's true right now (read at %s):" % _local(at).strftime("%-I:%M %p, %A %B %-d")]
    w = doc.get("weather")
    if _fresh(w, "weather", now):
        lines += _weather_lines(w, now, caps)
    if _fresh(doc.get("calendar"), "calendar", now):
        lines.append(_calendar_line(doc["calendar"], now, caps))
    if _fresh(doc.get("mail"), "mail", now):
        lines.append(_mail_line(doc["mail"], now, caps))
    t = doc.get("truck")
    if isinstance(t, dict) and (t.get("at") or t.get("last_command")):
        lines.append(_truck_line(t, now))
    if isinstance(doc.get("watch"), dict):
        lines.append(_watch_line(doc["watch"], now))
    s = _sites_line(doc["sites"] if _fresh(doc.get("sites"), "sites", now) else None,
                    doc["uptime"] if _fresh(doc.get("uptime"), "uptime", now) else None, now, caps)
    if s:
        lines.append(s)
    if _fresh(doc.get("presence"), "presence", now):
        p = _presence_line(doc["presence"], now)
        if p:
            lines.append(p)
    return "\n".join(lines) if len(lines) > 1 else ""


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
