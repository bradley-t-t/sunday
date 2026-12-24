"""Where the live picture's facts come from, one reader for each: the weather, the truck, the sites' open
errors and the sites that are down. LivePictureService.py says what each reads and calls them on its clock."""

import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from datetime import timedelta
from pathlib import Path

from constants.profiles import OwnerConfig as owner_config  # the owner's names and hosts; see OwnerConfig.py
from utils.environments.EnvironmentUtility import machine_env
from utils.files.FileUtility import read_json
from utils.pictures.LivePictureUtility import _clock, _int, _iso, _local, _num

HOME = Path.home()
CAR_STATE = Path(os.environ.get("SUNDAY_CAR_STATE", HOME / "sunday-phone" / "state"))
UPTIME = Path(os.environ.get("SUNDAY_UPTIME_DIR", HOME / "uptime-monitor"))
REPORTER = Path(os.environ.get("SUNDAY_ERROR_REPORTER", HOME / "error-reporter" / "config.json"))

USER_AGENT = "sunday-live/1.0"

# The town the car's BriefingConfig.py already names for the weather, used where the profile names none.
DEFAULT_TOWN = ("Houston", 29.7604, -95.3698)

# How long each blocking read may take before this minute gives up on it.
TIMEOUT = {"weather": 15, "sites": 20, "uptime": 5, "truck": 5, "watch": 45}

# The car gateway's own windows (TruckStatusUtility.py and CarUtility.py), in seconds: a confirmed command, a remote-start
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


def _get_json(url, headers=None, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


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
    Locked and running only while current by the gateway's own windows; "at" is the truck's newest report."""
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
