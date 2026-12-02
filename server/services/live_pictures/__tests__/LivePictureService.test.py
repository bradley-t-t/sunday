#!/usr/bin/env python3
"""LivePictureService.py's test: live.json's schema, the staleness rules, text() and the atomic write,
all from fixtures, with no network. Run it by path:

    python3 services/live_pictures/__tests__/LivePictureService.test.py
"""
import asyncio
import json
import logging
import os
import shutil
import tempfile
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/

# ---- the schema, checked -------------------------------------------------------------------

def problems(module, doc) -> list:
    """Everything in a live.json that breaks the schema InstantAnswerService.py reads, as sentences."""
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
                if not (isinstance(e.get("title"), str) and module._epoch(e.get("start")) is not None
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

def _check_weather(module, check, now) -> dict:
    """A forecast through parse_weather, which it gives back."""
    midnight = datetime(2026, 11, 12, tzinfo=module.CT).timestamp()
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
    w = module.parse_weather(raw, "Springfield", now)
    check("weather now", w["now"] == {"temp_f": 66, "feels_f": 62, "desc": "clear", "wind_mph": 6, "humidity": 56}, w["now"])
    check("weather today and tomorrow", w["today"]["high_f"] == 77 and w["tomorrow"]["rain_chance"] == 60
          and w["tomorrow"]["desc"] == "light rain" and w["today"]["desc"] == "overcast", (w["today"], w["tomorrow"]))
    check("weather sun", w["sunset"] == "5:24 PM" and w["sunrise_tomorrow"] == "6:43 AM", (w["sunset"], w["sunrise_tomorrow"]))
    check("weather 24 hours from this one", len(w["hours"]) == 24 and w["hours"][0]["at"] == hour0, len(w["hours"]))
    check("the weather url carries the town to two decimals", "latitude=29.74&longitude=-94.98" in module.weather_url(29.7355, -94.9774))
    try:
        module.parse_weather({"current": {}}, "Springfield", now)
        check("an empty forecast is refused", False)
    except ValueError:
        pass
    return w


def _check_truck(module, check, now, tmp) -> Path:
    """The gateway's files, in the folder it gives back."""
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
    t = module.truck_section(now, car)
    check("truck at is its newest report", abs(t["at"] - (read_at - 0.75 * 3600)) < 1, t["at"])
    check("truck range from the spoken line, dated", t["range_mi"] == 290 and abs(t["range_at"] - t["at"]) < 1, t)
    check("an old lock isn't said as current", t["locked"] is None and t["running"] is None, t)
    check("the last command is the last confirmed one", t["last_command"]["action"] == "lock", t["last_command"])
    (car / "truck-events.json").write_text(json.dumps({"events": [
        {"action": "lock", "ok": True, "at": now - 5 * 60}, {"action": "start", "ok": True, "at": now - 10 * 60}]}))
    t = module.truck_section(now, car)
    check("a fresh lock and remote start are current", t["locked"] is True and t["running"] is True, t)
    (car / "truck-events.json").write_text(json.dumps({"events": [{"action": "start", "ok": True, "at": now - 20 * 60}]}))
    check("a remote start past its cycle isn't running", module.truck_section(now, car)["running"] is None)
    try:
        module.truck_section(now, tmp / "nowhere")
        check("no truck files is an error", False)
    except LookupError:
        pass
    return car


def _check_sites(module, check, now) -> list:
    """Tickets, which it gives back."""
    issues = [{"number": 1, "title": "Corner Shop: Image failed to load: hero.webp (fp:61ddd4e795a4)",
               "created_at": "2026-11-12T20:10:00Z", "labels": [{"name": "auto-report"}, {"name": "in-progress"}]},
              {"number": 2, "title": "The reporter could not reach the database", "created_at": "2026-11-11T09:00:00Z",
               "labels": [{"name": "auto-report"}, {"name": "unresolved"}]},
              {"number": 3, "title": "a pull request", "pull_request": {}, "created_at": "2026-11-12T00:00:00Z"}]
    s = module.parse_issues(issues, {"Corner Shop"}, "Cloud Services", now)
    check("site errors", s["open_errors"] == 2 and s["items"][1] == {"site": "Corner Shop", "title": "Image failed to load: hero.webp",
                                                                     "since": "2026-11-12T20:10:00Z", "status": "being fixed"}, s)
    check("a ticket about the setup reads as the setup", s["items"][0]["site"] == "Cloud Services" and s["items"][0]["status"] == "parked", s)
    return issues


def _check_uptime(module, check, now, tmp) -> Path:
    """The monitor's files, in the folder it gives back."""
    mon = tmp / "uptime"
    mon.mkdir()
    (mon / "config.json").write_text(json.dumps({"sites": [{"name": "Garden Club", "url": "https://a/"},
                                                           {"name": "Garden Club Alt", "url": "https://b/", "alias_of": "Garden Club"},
                                                           {"name": "Paused Co", "url": "https://c/"}]}))
    (mon / "state.json").write_text(json.dumps({"https://a/": {"down": False}, "https://b/": {"down": True, "down_since": now - 600},
                                                "https://c/": {"down": True, "paused": True, "down_since": now - 9000}}))
    os.utime(mon / "state.json", (now, now))   # the monitor wrote it just now
    u = module.uptime_section(now, mon)
    check("a down alias is its site, a paused site isn't down", [d["site"] for d in u["down"]] == ["Garden Club"], u)
    return mon


def _check_loop(module, check, now, tmp, w, car, issues, mon) -> tuple:
    """A refresh of every source: (the data folder, the live.json it wrote)."""
    # The loop: each source stands alone, and one failing keeps its old data and its old time.
    data = tmp / "data"
    data.mkdir()
    old_weather = dict(w, at=now - 900)
    module.write_atomic(data / "live.json", {"at": now - 900, "weather": old_weather})
    events = [{"title": "Call James Scott", "start": module._iso(now + 18.25 * 3600), "end": module._iso(now + 18.5 * 3600),
               "all_day": False, "calendar": "Work", "location": ""},
              {"title": "Standup", "start": module._iso(now - 600), "end": module._iso(now + 900), "all_day": False,
               "calendar": "Work", "location": ""},
              {"title": "Veterans Day", "start": datetime(2026, 11, 13, tzinfo=module.CT).isoformat(),
               "end": datetime(2026, 11, 13, 23, 59, 59, tzinfo=module.CT).isoformat(), "all_day": True,
               "calendar": "US Holidays", "location": ""},
              {"title": "Done earlier", "start": module._iso(now - 7200), "end": module._iso(now - 3600), "all_day": False,
               "calendar": "Work", "location": ""}]
    module.write_atomic(data / "live-mac.json", {
        "at": now - 20,
        "calendar": {"at": now - 20, "events": events},
        "mail": {"at": now - 20, "unread": 3, "accounts": ["iCloud"], "not_read": ["Outlook"],
                 "recent": [{"from": "Lisa from CoHear", "subject": "Your work on architecture", "at": module._iso(now - 300)}]},
        "presence": {"at": now - 20, "idle_s": 40, "front_app": "Cursor", "locked": False, "home": True}})

    def broken(now_, old=None):
        raise ConnectionError("the forecast didn't answer")

    saved = dict(module.SOURCES)
    module.SOURCES.update(weather=broken, truck=lambda n, o=None: module.truck_section(n, car),
                   sites=lambda n, o=None: module.parse_issues(issues, {"Corner Shop"}, "Cloud Services", n),
                   uptime=lambda n, o=None: module.uptime_section(n, mon))
    real_time = time.time
    try:
        time.time = lambda: now
        async def told():   # presence_fn may as well be a coroutine
            return {"playing": ["trentons-desktop"], "at_computer": None}

        live = module.Live(data, presence_fn=told)
        report = asyncio.run(live.refresh(force=True))
    finally:
        time.time = real_time
        module.SOURCES.clear()
        module.SOURCES.update(saved)
    doc = module.read(data)
    check("a failing source keeps its old data and old time", doc["weather"]["at"] == now - 900 and not report["weather"]["ok"], report)
    check("the others still refreshed", all(report[k]["ok"] for k in ("truck", "sites", "uptime", "mac", "presence")), report)
    check("the Mac's sections merged", doc["calendar"]["events"] == events and doc["mail"]["unread"] == 3)
    check("presence: the server's playing, the Mac's front app, at the Mac, home",
          doc["presence"]["playing"] == ["trentons-desktop"] and doc["presence"]["at_computer"] == "mac"
          and doc["presence"]["front_app"] == "Cursor" and doc["presence"]["home"] is True, doc["presence"])
    check("the written file keeps the schema", not problems(module, doc), problems(module, doc))
    check("no temporary file is left behind", not [p for p in data.iterdir() if p.name.endswith(".tmp")], list(data.iterdir()))
    return data, doc


def _check_text(module, check, now, tmp, data, doc, w):
    """text(): fresh, then each staleness rule in turn."""
    doc["weather"] = dict(w, at=now - 60)
    module.write_atomic(data / "live.json", doc)
    out = module.text(data, now)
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
    check("text fits", len(out) <= module.LIMIT, len(out))
    later = module.text(data, now + 6 * 60)
    check("presence goes stale after 5 minutes", "Presence:" not in later and "Calendar" in later and "DOWN now" not in later, later)
    later = module.text(data, now + 11 * 60)
    check("calendar and mail go stale after 10 minutes", "Calendar" not in later and "Mail" not in later and "Weather" in later, later)
    later = module.text(data, now + 16 * 60)
    check("sites go stale after 15 minutes", "Sites:" not in later and "Weather" in later, later)
    later = module.text(data, now + 21 * 60)
    check("weather goes stale after 20 minutes", "Weather" not in later and "Truck: last reported" in later, later)
    check("the truck is always said with when it reported", "Truck: last reported 6:25 PM" in later, later)
    check("no file says nothing", module.text(tmp / "empty", now) == "")

    # Too much to say still fits, by saying less.
    big = dict(doc)
    big["calendar"] = {"at": now, "events": [{"title": "Meeting number %d about something long and detailed" % i,
                                              "start": module._iso(now + 3600 * (i + 1)), "end": module._iso(now + 3600 * (i + 1.5)),
                                              "all_day": False, "calendar": "Home", "location": "1234 Long Street Name, Springfield TX"}
                                             for i in range(30)]}
    big["sites"] = dict(doc["sites"], items=doc["sites"]["items"] * 10, open_errors=20)
    module.write_atomic(data / "live.json", big)
    out = module.text(data, now)
    check("a crowded day still fits, by saying less", len(out) <= module.LIMIT and "(and " in out and "Weather" in out, len(out))


def _check_writes(module, check, now, data):
    """The written file, and the schema."""
    # The atomic write: a write that fails leaves the old file whole and no temporary behind.
    path = data / "live.json"
    before = path.read_text()
    try:
        module.write_atomic(path, {"at": now, "bad": object()})
        check("an unserializable doc is refused", False)
    except TypeError:
        pass
    check("a failed write leaves the old file whole", path.read_text() == before)
    check("a failed write leaves no temporary", not [p for p in data.iterdir() if p.name.endswith(".tmp")])
    check("a malformed push is refused", not module._valid_calendar({"at": now, "events": [{"title": 1}]}))
    check("the schema check catches a bad section", problems(module, {"at": now, "mail": {"at": now, "unread": "3"}}) != [])


def selftest(module) -> int:
    """Fixtures only, no network: a forecast, the gateway's files, tickets, the monitor's state
    and a push from the Mac go through the same code the loop runs."""
    failures = []
    # The failure a fixture causes on purpose is logged as in the server; not printed here.
    if not module.log.handlers and not logging.getLogger().handlers:
        module.log.addHandler(logging.NullHandler())

    def check(name, ok, detail=""):
        if not ok:
            failures.append(name)
            print("FAIL", name, detail)

    # Thursday 2026-11-12, 6:45 PM Central.
    now = datetime(2026, 11, 12, 18, 45, tzinfo=module.CT).timestamp()
    w = _check_weather(module, check, now)
    tmp = Path(tempfile.mkdtemp(prefix="live-selftest-"))
    car = _check_truck(module, check, now, tmp)
    issues = _check_sites(module, check, now)
    mon = _check_uptime(module, check, now, tmp)
    data, doc = _check_loop(module, check, now, tmp, w, car, issues, mon)
    _check_text(module, check, now, tmp, data, doc, w)
    _check_writes(module, check, now, data)
    shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        print("live selftest: %d failed" % len(failures))
        return 1
    print("live selftest: all checks passed")
    return 0


if __name__ == "__main__":
    from services.live_pictures import LivePictureService as live
    sys.exit(selftest(live))
