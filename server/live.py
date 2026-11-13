#!/usr/bin/env python3
"""What is true right now, kept fresh in the background, so Sunday can answer most "what's",
"is" and "when's" questions without stopping to look anything up.

A lookup costs seconds the voice can't spare: Sunday should start answering within two and a
half. So the server starts `run()` as a task, and once a minute it reads each source of a fact
that changes during the day and writes what it found to DATA/live.json (DATA is $VOICE_DATA,
by default ~/voice-assistant/data). `text()` turns that file into a short block for the front
of the voice model's prompt, and instant.py answers straight from the file.

    weather    Open-Meteo's forecast for his town (the profile's home.place, home.lat and
               home.lon, else Springfield, the town car/briefing.py reads), every five minutes; the
               current reading only changes every fifteen. No key, and the request carries the
               town's centre rounded to two decimals, nothing finer.
    truck      what the car gateway already keeps in ~/sunday-car/state: its last status read,
               the remote commands the truck confirmed, and the drive briefing's times. Files
               only, so nothing here asks Uconnect anything or wakes the truck.
    sites      open browser-error tickets (label auto-report, the ones the error reporter files
               and the public status page counts) in the errors repository, from GitHub every
               five minutes.
    uptime     which sites the uptime monitor has down, from the state file it writes every
               minute.
    calendar   the Mac's push, DATA/live-mac.json, written every minute by clients/mac_live.py:
    mail       his next day and a half of events, unread mail in Apple Mail, the app in front
               and how long since he touched the Mac.
    presence   what the server itself knows (presence_fn: which computer he is at, whether he
               is home, which computers are playing sound), with the Mac's push filling in what
               it doesn't know.

Every source stands alone. One that fails is logged once, keeps what it had along with the time
that was true, and is tried again the next minute; nothing waits on it. Each section carries its
own "at", so a reader can tell a reading five seconds old from one five hours old, and `text()`
leaves out whatever is too old to say as current. No model is asked anything here.

    live.py now        the block text() gives, as the voice model would see it
    live.py refresh    read every source once, and say what each gave and how long it took
    live.py selftest   the schema, the staleness rules, text() and the atomic write, all from
                       fixtures, with no network
"""

import asyncio
import importlib.util
import inspect
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
try:
    import mtoa_config  # the owner's names and hosts; see mtoa_config.py
except ImportError:  # run from another directory
    _spec = importlib.util.spec_from_file_location("mtoa_config", str(HERE / "mtoa_config.py"))
    mtoa_config = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(mtoa_config)

log = logging.getLogger("voice")

HOME = Path.home()
DATA = Path(os.environ.get("VOICE_DATA", HOME / "voice-assistant" / "data"))
CAR_STATE = Path(os.environ.get("SUNDAY_CAR_STATE", HOME / "sunday-car" / "state"))
UPTIME = Path(os.environ.get("SUNDAY_UPTIME_DIR", HOME / "uptime-monitor"))
REPORTER = Path(os.environ.get("SUNDAY_ERROR_REPORTER", HOME / "error-reporter" / "config.json"))
MACHINE_ENV = HOME / ".claude" / "machine.env"
CT = ZoneInfo("America/Chicago")
USER_AGENT = "sunday-live/1.0"

# The town car/briefing.py already reads the weather for, used where the profile names none.
DEFAULT_TOWN = ("Springfield", 29.7355, -94.9774)

TICK = 60
# How often each source is read once it has succeeded; one that failed is tried every tick.
EVERY = {"weather": 300, "sites": 300, "uptime": 60, "truck": 60}
# How long each blocking read may take before this minute gives up on it.
TIMEOUT = {"weather": 15, "sites": 20, "uptime": 5, "truck": 5}
# Past this a section is not said as current. The truck has no limit: it is always said with
# the time it last reported, because "it last reported at six" is still worth saying.
STALE = {"weather": 20 * 60, "calendar": 10 * 60, "mail": 10 * 60, "presence": 5 * 60,
         "sites": 15 * 60, "uptime": 5 * 60}
LIMIT = 1200
# Typing or pointing at a computer this recently counts as being at it (the server's
# AT_COMPUTER, the same five minutes).
AT_COMPUTER = 300
# The car gateway's own windows (truck.py): a confirmed lock, unlock or stop is current for
# 15 minutes, a remote start runs a 15-minute cycle, a briefing play this recent means he is
# still driving, and a reading from the truck itself is current for two hours.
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


# ---- small helpers -------------------------------------------------------------------------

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


def _read_json(path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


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
    """A past or coming moment the way he'd say it: "6:25 PM", "6:25 PM yesterday", "Tue 6:25 PM"."""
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
    return _read_json(Path(data_dir or DATA) / "live.json")


def write_atomic(path, doc):
    """Write the whole file or nothing: a reader either sees the old file or the new one, never
    half of either. The temporary name carries the pid, so a `live.py refresh` run by hand beside
    the server's loop can't write into the server's temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    try:
        body = json.dumps(doc, separators=(",", ":"), ensure_ascii=False)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


# ---- weather -------------------------------------------------------------------------------

def home_town():
    """(place, lat, lon): the profile's home.place, home.lat and home.lon where all three are
    set, else the town the truck's briefing reads."""
    place, lat, lon = mtoa_config.get("home.place"), _num(mtoa_config.get("home.lat")), \
        _num(mtoa_config.get("home.lon"))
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

    def col(name, i):
        vals = daily.get(name) or []
        return vals[i] if i is not None and i < len(vals) else None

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
        def pick(name):
            vals = hourly.get(name) or []
            return vals[i] if i < len(vals) else None
        hours.append({"at": int(t), "temp_f": _int(pick("temperature_2m")),
                      "rain_chance": _int(pick("precipitation_probability")),
                      "desc": describe(pick("weather_code"), day=False)})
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


# ---- truck ---------------------------------------------------------------------------------

def truck_section(now, state_dir=None) -> dict:
    """The truck as the gateway last saw it, from its files alone.

    truck-status.json is the last status read (when it was read, and how old the truck's own
    reports were then); truck-events.json the remote commands Sunday sent and whether the truck
    confirmed them; briefing.json when CarPlay connected and Driving Focus came on. Locked and
    running are only given while the evidence for them is current, by the same windows truck.py
    uses, and getting in the truck after a lock makes that lock old news. "at" is the newest
    thing the truck itself reported: a status report or a confirmed command."""
    d = Path(state_dir or CAR_STATE)
    st = _read_json(d / "truck-status.json")
    events = _read_json(d / "truck-events.json").get("events") or []
    brief = _read_json(d / "briefing.json")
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


# ---- sites ---------------------------------------------------------------------------------

def _machine_env(name):
    """One value from ~/.claude/machine.env (KEY=value lines, as the routines source it)."""
    try:
        for line in MACHINE_ENV.read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                return value.strip().strip("'\"")
    except OSError:
        pass
    return ""


def github_token(reporter=None) -> str:
    """The token the routines use: the environment, ~/.claude/machine.env, then the error
    reporter's own, then gh's. It goes in one request header to GitHub and nowhere else."""
    for name in ("GITHUB_PERSONAL_ACCESS_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            return os.environ[name]
    token = _machine_env("GITHUB_PERSONAL_ACCESS_TOKEN") or (reporter or {}).get("github_token") or ""
    if token:
        return token
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def known_sites(reporter) -> set:
    names = {s.get("name") for s in _read_json(UPTIME / "config.json").get("sites") or [] if isinstance(s, dict)}
    names.update((reporter or {}).get("repo_map") or {})
    names.update((reporter or {}).get("status_exclude") or [])
    return {n for n in names if n}


def parse_issues(issues, known, infrastructure, now) -> dict:
    """Open error tickets as live.json's sites section. The reporter titles a ticket
    "<site>: <what failed> (fp:<fingerprint>)"; a prefix that names no known site is a ticket
    about the setup behind the sites, and reads as that."""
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
    reporter = _read_json(REPORTER)
    repo = reporter.get("errors_repo") or mtoa_config.get("github.tickets")
    if not repo:
        raise LookupError("no errors repository is set")
    token = github_token(reporter)
    if not token:
        raise LookupError("no GitHub token")
    issues = _get_json("https://api.github.com/repos/%s/issues?state=open&labels=auto-report&per_page=100" % repo,
                       headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"},
                       timeout=TIMEOUT["sites"] - 5)
    return parse_issues(issues, known_sites(reporter), mtoa_config.get("host.status_name", "Cloud Services"), now)


def uptime_section(now, monitor_dir=None) -> dict:
    """The sites the uptime monitor has down now, one row per site (a brand domain going down is
    the site it belongs to going down). A site paused on purpose is not down. "at" is when the
    monitor last wrote its state, so a monitor that stopped never reads as every site being up."""
    d = Path(monitor_dir or UPTIME)
    state, config = _read_json(d / "state.json"), _read_json(d / "config.json")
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


# ---- the Mac's push and presence -----------------------------------------------------------

def _valid_calendar(sec) -> bool:
    return isinstance(sec, dict) and _num(sec.get("at")) is not None and isinstance(sec.get("events"), list) \
        and all(isinstance(e, dict) and isinstance(e.get("title"), str) and _epoch(e.get("start")) is not None
                for e in sec["events"])


def _valid_mail(sec) -> bool:
    return isinstance(sec, dict) and _num(sec.get("at")) is not None and isinstance(sec.get("unread"), int) \
        and isinstance(sec.get("recent", []), list)


def build_presence(told, mac, now) -> dict:
    """Presence from what the server knows (`told`, from presence_fn) with the Mac's own report
    filling what the server doesn't know: he is at the Mac if he typed or pointed there within
    five minutes and the screen isn't locked, and the Mac on the home network while he is at it
    means he is home."""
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
    mac_at = _num((mac or {}).get("at")) if isinstance(mac, dict) else None
    if mac_at is not None and -120 <= now - mac_at <= STALE["presence"]:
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


# ---- the loop ------------------------------------------------------------------------------

SOURCES = {"weather": fetch_weather, "truck": fetch_truck, "sites": fetch_sites, "uptime": fetch_uptime}


def summary(name, sec, now) -> str:
    """One line on what a source gave, for `live.py refresh`."""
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
            log.warning("live: %s failed, keeping what it had: %s", name, msg)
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
        push = _read_json(self.mac_path)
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
            # A push too old to merge can still say nothing useful about presence.
            mac_presence = _read_json(self.mac_path).get("presence")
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
    """Keep DATA/live.json fresh, once a minute, until cancelled. Start it as a task on the
    server's loop. presence_fn, when given, is called on the loop each minute and returns (or
    resolves to) a dict with any of: home (bool), at_computer ("mac", "pc" or None), playing (the
    names of computers playing sound) and front_app."""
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


# ---- the text block ------------------------------------------------------------------------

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
    sunrise_t, sunset_t = w.get("sunrise_tomorrow"), w.get("sunset_tomorrow")
    if day_iso and _local(now).date().isoformat() != day_iso:
        today, tomorrow = tomorrow, None
        day_iso = _local(now).date().isoformat()
        sunrise, sunset, sunrise_t, sunset_t = w.get("sunrise_tomorrow"), w.get("sunset_tomorrow"), None, None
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


# ---- the schema, checked -------------------------------------------------------------------

def problems(doc) -> list:
    """Everything in a live.json that breaks the schema instant.py reads, as sentences."""
    out = []
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    opt = lambda v, kind: v is None or isinstance(v, kind) and not (kind is int and isinstance(v, bool))
    if not num(doc.get("at")):
        out.append("no top-level at")
    for key in ("weather", "truck", "calendar", "mail", "presence", "sites", "uptime"):
        sec = doc.get(key)
        if sec is None:
            continue
        if not isinstance(sec, dict) or not num(sec.get("at")):
            out.append("%s has no at" % key)
            continue
        if key == "weather":
            n = sec.get("now") or {}
            for k in ("temp_f", "feels_f", "wind_mph", "humidity"):
                if not opt(n.get(k), int):
                    out.append("weather.now.%s is not an int" % k)
            for d in ("today", "tomorrow"):
                if sec.get(d) is not None and not isinstance(sec[d], dict):
                    out.append("weather.%s is malformed" % d)
                elif sec.get(d) is not None and not all(opt(sec[d].get(k), int) for k in ("high_f", "low_f", "rain_chance")):
                    out.append("weather.%s is malformed" % d)
            if not all(isinstance(h, dict) and num(h.get("at")) for h in sec.get("hours") or []):
                out.append("weather.hours is malformed")
            for k in ("sunrise", "sunset", "sunrise_tomorrow", "sunset_tomorrow", "place"):
                if not opt(sec.get(k), str):
                    out.append("weather.%s is not a string" % k)
        elif key == "truck":
            for k in ("locked", "running"):
                if not opt(sec.get(k), bool):
                    out.append("truck.%s is not a bool or null" % k)
            for k in ("range_mi", "fuel_pct"):
                if not opt(sec.get(k), int):
                    out.append("truck.%s is not an int or null" % k)
        elif key == "calendar":
            for e in sec.get("events") or []:
                if not (isinstance(e.get("title"), str) and _epoch(e.get("start")) is not None
                        and isinstance(e.get("all_day"), bool)):
                    out.append("a calendar event is malformed: %r" % (e,))
                    break
        elif key == "mail":
            if not isinstance(sec.get("unread"), int):
                out.append("mail.unread is not an int")
            if not all(isinstance(m, dict) and "from" in m and "subject" in m for m in sec.get("recent") or []):
                out.append("mail.recent is malformed")
        elif key == "presence":
            if not opt(sec.get("home"), bool):
                out.append("presence.home is not a bool or null")
            if not opt(sec.get("at_computer"), str) or not opt(sec.get("front_app"), str):
                out.append("presence.at_computer or front_app is not a string or null")
            if not isinstance(sec.get("playing"), list):
                out.append("presence.playing is not a list")
        elif key == "sites":
            if not isinstance(sec.get("open_errors"), int) or not isinstance(sec.get("items"), list):
                out.append("sites is malformed")
            elif not all({"site", "title", "since"} <= set(i) for i in sec["items"]):
                out.append("a site error is malformed")
    return out


# ---- selftest ------------------------------------------------------------------------------

def selftest() -> int:
    """Fixtures only, no network: a forecast, the gateway's files, tickets, the monitor's state
    and a push from the Mac go through the same code the loop runs."""
    failures = []
    # The failure a fixture causes on purpose is logged as in the server; not printed here.
    if not log.handlers and not logging.getLogger().handlers:
        log.addHandler(logging.NullHandler())

    def check(name, ok, detail=""):
        if not ok:
            failures.append(name)
            print("FAIL", name, detail)

    # Thursday 2026-11-12, 6:45 PM Central.
    now = datetime(2026, 11, 12, 18, 45, tzinfo=CT).timestamp()
    midnight = datetime(2026, 11, 12, tzinfo=CT).timestamp()
    hour0 = now - now % 3600
    raw = {"current": {"time": now, "temperature_2m": 65.5, "apparent_temperature": 61.9,
                       "relative_humidity_2m": 56, "weather_code": 0, "wind_speed_10m": 5.8, "is_day": 0},
           "daily": {"time": [midnight, midnight + 86400, midnight + 2 * 86400], "weather_code": [3, 61, 0],
                     "temperature_2m_max": [76.9, 72.2, 64.6], "temperature_2m_min": [58.8, 53.5, 47.8],
                     "precipitation_probability_max": [0, 60, 3],
                     "sunrise": [midnight + 6.7 * 3600, midnight + 86400 + 6.72 * 3600, 0],
                     "sunset": [midnight + 17.4 * 3600, midnight + 86400 + 17.39 * 3600, 0]},
           "hourly": {"time": [hour0 + i * 3600 for i in range(-2, 40)],
                      "temperature_2m": [60 + (i % 10) for i in range(42)],
                      "precipitation_probability": [0] * 20 + [60] + [10] * 21,
                      "weather_code": [3] * 20 + [61] + [3] * 21}}
    w = parse_weather(raw, "Springfield", now)
    check("weather now", w["now"] == {"temp_f": 66, "feels_f": 62, "desc": "clear", "wind_mph": 6, "humidity": 56}, w["now"])
    check("weather today and tomorrow", w["today"]["high_f"] == 77 and w["tomorrow"]["rain_chance"] == 60
          and w["tomorrow"]["desc"] == "light rain" and w["today"]["desc"] == "overcast", (w["today"], w["tomorrow"]))
    check("weather sun", w["sunset"] == "5:24 PM" and w["sunrise_tomorrow"] == "6:43 AM", (w["sunset"], w["sunrise_tomorrow"]))
    check("weather 24 hours from this one", len(w["hours"]) == 24 and w["hours"][0]["at"] == hour0, len(w["hours"]))
    check("the weather url carries the town to two decimals", "latitude=29.74&longitude=-94.98" in weather_url(29.7355, -94.9774))
    try:
        parse_weather({"current": {}}, "Springfield", now)
        check("an empty forecast is refused", False)
    except ValueError:
        pass

    tmp = Path(tempfile.mkdtemp(prefix="live-selftest-"))
    car = tmp / "car"
    car.mkdir()
    read_at = now - 3600
    (car / "truck-status.json").write_text(json.dumps({
        "ok": True, "say": "I couldn't get a current reading. About 290 miles of range, from a report at 5:00 PM.",
        "locked": None, "ignition_on": None, "range_miles": None, "hours_old": 49.0, "hours_old_info": 0.75,
        "lock_source": None, "ignition_source": None, "at": read_at}))
    (car / "truck-events.json").write_text(json.dumps({"events": [
        {"action": "lock", "ok": True, "at": now - 5 * 3600, "source": "uconnect"},
        {"action": "start", "ok": False, "at": now - 2 * 3600, "source": "sunday"}]}))
    (car / "briefing.json").write_text(json.dumps({"last": now - 4 * 3600, "armed_at": now - 4.1 * 3600}))
    t = truck_section(now, car)
    check("truck at is its newest report", abs(t["at"] - (read_at - 0.75 * 3600)) < 1, t["at"])
    check("truck range from the spoken line, dated", t["range_mi"] == 290 and abs(t["range_at"] - t["at"]) < 1, t)
    check("an old lock isn't said as current", t["locked"] is None and t["running"] is None, t)
    check("the last command is the last confirmed one", t["last_command"]["action"] == "lock", t["last_command"])
    (car / "truck-events.json").write_text(json.dumps({"events": [
        {"action": "lock", "ok": True, "at": now - 5 * 60}, {"action": "start", "ok": True, "at": now - 10 * 60}]}))
    t = truck_section(now, car)
    check("a fresh lock and remote start are current", t["locked"] is True and t["running"] is True, t)
    (car / "truck-events.json").write_text(json.dumps({"events": [{"action": "start", "ok": True, "at": now - 20 * 60}]}))
    check("a remote start past its cycle isn't running", truck_section(now, car)["running"] is None)
    try:
        truck_section(now, tmp / "nowhere")
        check("no truck files is an error", False)
    except LookupError:
        pass

    issues = [{"number": 1, "title": "Corner Shop: Image failed to load: hero.webp (fp:61ddd4e795a4)",
               "created_at": "2026-11-12T20:10:00Z", "labels": [{"name": "auto-report"}, {"name": "in-progress"}]},
              {"number": 2, "title": "The reporter could not reach the database", "created_at": "2026-11-11T09:00:00Z",
               "labels": [{"name": "auto-report"}, {"name": "unresolved"}]},
              {"number": 3, "title": "a pull request", "pull_request": {}, "created_at": "2026-11-12T00:00:00Z"}]
    s = parse_issues(issues, {"Corner Shop"}, "Cloud Services", now)
    check("site errors", s["open_errors"] == 2 and s["items"][1] == {"site": "Corner Shop", "title": "Image failed to load: hero.webp",
                                                                     "since": "2026-11-12T20:10:00Z", "status": "being fixed"}, s)
    check("a ticket about the setup reads as the setup", s["items"][0]["site"] == "Cloud Services" and s["items"][0]["status"] == "parked", s)
    mon = tmp / "uptime"
    mon.mkdir()
    (mon / "config.json").write_text(json.dumps({"sites": [{"name": "Garden Club", "url": "https://a/"},
                                                           {"name": "Garden Club Alt", "url": "https://b/", "alias_of": "Garden Club"},
                                                           {"name": "Paused Co", "url": "https://c/"}]}))
    (mon / "state.json").write_text(json.dumps({"https://a/": {"down": False}, "https://b/": {"down": True, "down_since": now - 600},
                                                "https://c/": {"down": True, "paused": True, "down_since": now - 9000}}))
    os.utime(mon / "state.json", (now, now))   # the monitor wrote it just now
    u = uptime_section(now, mon)
    check("a down alias is its site, a paused site isn't down", [d["site"] for d in u["down"]] == ["Garden Club"], u)

    # The loop: each source stands alone, and one failing keeps its old data and its old time.
    data = tmp / "data"
    data.mkdir()
    old_weather = dict(w, at=now - 900)
    write_atomic(data / "live.json", {"at": now - 900, "weather": old_weather})
    events = [{"title": "Call James Scott", "start": _iso(now + 18.25 * 3600), "end": _iso(now + 18.5 * 3600),
               "all_day": False, "calendar": "Work", "location": ""},
              {"title": "Standup", "start": _iso(now - 600), "end": _iso(now + 900), "all_day": False,
               "calendar": "Work", "location": ""},
              {"title": "Veterans Day", "start": datetime(2026, 11, 13, tzinfo=CT).isoformat(),
               "end": datetime(2026, 11, 13, 23, 59, 59, tzinfo=CT).isoformat(), "all_day": True,
               "calendar": "US Holidays", "location": ""},
              {"title": "Done earlier", "start": _iso(now - 7200), "end": _iso(now - 3600), "all_day": False,
               "calendar": "Work", "location": ""}]
    write_atomic(data / "live-mac.json", {
        "at": now - 20,
        "calendar": {"at": now - 20, "events": events},
        "mail": {"at": now - 20, "unread": 3, "accounts": ["iCloud"], "not_read": ["Outlook"],
                 "recent": [{"from": "Lisa from CoHear", "subject": "Your work on architecture", "at": _iso(now - 300)}]},
        "presence": {"at": now - 20, "idle_s": 40, "front_app": "Cursor", "locked": False, "home": True}})

    def broken(now_, old=None):
        raise ConnectionError("the forecast didn't answer")

    saved = dict(SOURCES)
    SOURCES.update(weather=broken, truck=lambda n, o=None: truck_section(n, car),
                   sites=lambda n, o=None: parse_issues(issues, {"Corner Shop"}, "Cloud Services", n),
                   uptime=lambda n, o=None: uptime_section(n, mon))
    real_time = time.time
    try:
        time.time = lambda: now
        async def told():   # presence_fn may as well be a coroutine
            return {"playing": ["trentons-desktop"], "at_computer": None}

        live = Live(data, presence_fn=told)
        report = asyncio.run(live.refresh(force=True))
    finally:
        time.time = real_time
        SOURCES.clear()
        SOURCES.update(saved)
    doc = read(data)
    check("a failing source keeps its old data and old time", doc["weather"]["at"] == now - 900 and not report["weather"]["ok"], report)
    check("the others still refreshed", all(report[k]["ok"] for k in ("truck", "sites", "uptime", "mac", "presence")), report)
    check("the Mac's sections merged", doc["calendar"]["events"] == events and doc["mail"]["unread"] == 3)
    check("presence: the server's playing, the Mac's front app, at the Mac, home",
          doc["presence"]["playing"] == ["trentons-desktop"] and doc["presence"]["at_computer"] == "mac"
          and doc["presence"]["front_app"] == "Cursor" and doc["presence"]["home"] is True, doc["presence"])
    check("the written file keeps the schema", not problems(doc), problems(doc))
    check("no temporary file is left behind", not [p for p in data.iterdir() if p.name.endswith(".tmp")], list(data.iterdir()))

    # text(): fresh, then each staleness rule in turn.
    doc["weather"] = dict(w, at=now - 60)
    write_atomic(data / "live.json", doc)
    out = text(data, now)
    check("text is titled with the read time", out.startswith("What's true right now (read at 6:45 PM, Thursday November 12):"), out)
    for want in ("Weather in Springfield now: 66°F (feels like 62), clear", "Tomorrow: high 72, low 54, 60% chance of rain, light rain",
                 "The sun set at 5:24 PM; it rises tomorrow at 6:43 AM",
                 "Rain chance peaks at 60%", "now until 7:00 PM: Standup", "Tomorrow (Friday): all day: Veterans Day (US Holidays); 1:00 PM Call James Scott",
                 "Mail (iCloud inbox; Outlook mail not included): 3 unread", "Lisa from CoHear",
                 "about 290 miles of range as of 5:00 PM", "last confirmed remote start 6:25 PM",
                 "2 open site errors", "Corner Shop: Image failed to load", "DOWN now: Garden Club",
                 "at the Mac now (Cursor in front); home; sound playing on trentons-desktop"):
        check("text says: " + want, want in out, out)
    check("a finished event isn't said", "Done earlier" not in out, out)
    check("text fits", len(out) <= LIMIT, len(out))
    later = text(data, now + 6 * 60)
    check("presence goes stale after 5 minutes", "Presence:" not in later and "Calendar" in later and "DOWN now" not in later, later)
    later = text(data, now + 11 * 60)
    check("calendar and mail go stale after 10 minutes", "Calendar" not in later and "Mail" not in later and "Weather" in later, later)
    later = text(data, now + 16 * 60)
    check("sites go stale after 15 minutes", "Sites:" not in later and "Weather" in later, later)
    later = text(data, now + 21 * 60)
    check("weather goes stale after 20 minutes", "Weather" not in later and "Truck: last reported" in later, later)
    check("the truck is always said with when it reported", "Truck: last reported 6:25 PM" in later, later)
    check("no file says nothing", text(tmp / "empty", now) == "")

    # Too much to say still fits, by saying less.
    big = dict(doc)
    big["calendar"] = {"at": now, "events": [{"title": "Meeting number %d about something long and detailed" % i,
                                              "start": _iso(now + 3600 * (i + 1)), "end": _iso(now + 3600 * (i + 1.5)),
                                              "all_day": False, "calendar": "Home", "location": "1234 Long Street Name, Springfield TX"}
                                             for i in range(30)]}
    big["sites"] = dict(doc["sites"], items=doc["sites"]["items"] * 10, open_errors=20)
    write_atomic(data / "live.json", big)
    out = text(data, now)
    check("a crowded day still fits, by saying less", len(out) <= LIMIT and "(and " in out and "Weather" in out, len(out))

    # The atomic write: a write that fails leaves the old file whole and no temporary behind.
    path = data / "live.json"
    before = path.read_text()
    try:
        write_atomic(path, {"at": now, "bad": object()})
        check("an unserializable doc is refused", False)
    except TypeError:
        pass
    check("a failed write leaves the old file whole", path.read_text() == before)
    check("a failed write leaves no temporary", not [p for p in data.iterdir() if p.name.endswith(".tmp")])
    check("a malformed push is refused", not _valid_calendar({"at": now, "events": [{"title": 1}]}))
    check("the schema check catches a bad section", problems({"at": now, "mail": {"at": now, "unread": "3"}}) != [])

    shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        print("live selftest: %d failed" % len(failures))
        return 1
    print("live selftest: all checks passed")
    return 0


def main(argv) -> int:
    verb = argv[0] if argv else "now"
    if verb == "now":
        print(text(DATA) or "(nothing fresh in %s)" % (DATA / "live.json"))
        return 0
    if verb == "refresh":
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        live = Live(DATA)
        report = asyncio.run(live.refresh(force=True))
        for name in ("weather", "truck", "sites", "uptime", "mac", "presence"):
            r = report.get(name)
            if r:
                print("%-9s %-6s %5.2f s  %s" % (name, "ok" if r["ok"] else "FAILED", r["took"], r.get("summary") or r.get("error")))
        print("\nwrote %s\n" % live.path)
        print(text(DATA))
        return 0 if any(r["ok"] for r in report.values()) else 1
    if verb == "selftest":
        return selftest()
    print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
