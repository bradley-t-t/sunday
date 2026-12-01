#!/usr/bin/env python3
"""The truck routine: the truck started, then unlocked, at set times. The Pi runs it on its own
clock (cron: `routine.py run morning` weekdays at 6:25, `routine.py run evening` every day at
4:55pm), deciding by where the truck is parked, and the result goes to the Sunday app as a
follow-up, a notification. Nothing on the phone has to fire: he has no automations, and on
2026-12-01 he said the truck must not rely on any. The app's Run Truck Routine action still
asks the same way with where the phone is, for a run by hand.

    morning   Monday to Friday at 6:25. Not on a holiday (holidays() below, plus the weekday
              one is observed on when it falls on a weekend), and only with the truck parked
              at home (or, asked from the app, the phone at home).
    evening   Every day at 4:55pm, only when the truck last parked at work, by Ram's service's
              last-known location, or by where the phone is when Ram's service can't say.
              No holiday check: a truck parked at work means he's working.

The start goes first, and the unlock only once the truck has confirmed it's running. Ram's
service failing (it answered HTTP 504 at sign-in for a whole evening on 2026-11-19) is tried
again for about two minutes before the run reports a failure. Each slot runs once a day: a
second ask the same day gets the first run's result, marked repeat, and nothing goes to the truck.

The two places live on the Pi only, never in the repo: state/places.json,
{"home": {"lat", "lon"}, "work": {"lat", "lon"}, "radius_m": 400}. Runs are kept in
state/routine.json.

    GET /car/routine?slot=morning|evening&wait=20[&test=1]   headers X-Sunday-Lat, X-Sunday-Lon
    GET /car/routine/result?id=..&wait=20

A run takes 20 to 80 seconds once it starts the truck (each command waits for the truck to
confirm), likely longer than iOS lets the app's action wait in the background. /car/routine
answers as soon as the run is decided ("starting", which the app shows at once) or finished;
the app then waits on /car/routine/result. A result the app hasn't collected FOLLOWUP_AFTER_S
after it's ready goes to the voice server's follow-ups for the phone alone (never said in the
house), which the app shows the next time it looks.

test=1 makes every check the same way and sends nothing to the truck.

    GET /car/routine/status   the slots with when each runs next, the latest runs, the next
                              holidays skipped (the app's Truck screen)

    routine.py run morning|evening                                         a run on the Pi's clock
    routine.py status                                                      what the app is shown
    routine.py plan morning|evening [lat lon] [--when "YYYY-MM-DD HH:MM"]   what a run would decide,
                                                                          without Ram's service
"""
import datetime
import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
CT = ZoneInfo("America/Chicago")
STATE = Path(os.environ.get("SUNDAY_CAR_STATE", str(HERE / "state")))
PLACES = STATE / "places.json"
RUNS = STATE / "routine.json"
LOG = Path(os.environ.get("SUNDAY_CAR_LOG", str(HERE / "car-gateway.log")))
TRUCK = [sys.executable, str(HERE / "truck.py")]
VOICE = os.environ.get("SUNDAY_VOICE_URL", "http://127.0.0.1:8794")

SLOTS = ("morning", "evening")
RADIUS_M = 400            # this close to home or work counts as there
START_CONFIRM_S = 75      # how long a start waits for the truck to say it's running
UNLOCK_CONFIRM_S = 45
TRIES = 3                 # Ram's service failing: this many tries ...
TRY_GAP_S = 30            # ... this far apart, about two minutes in all
WHERE_TRIES = 2
WAIT_MAX_S = 25           # the longest one request is held open
FOLLOWUP_AFTER_S = 20     # a result not collected this long after it's ready goes to the follow-ups
KEEP_RUNS = 100

_cond = threading.Condition()
jobs: dict = {}           # id -> the run, while this process is up


def log(text):
    try:
        with open(LOG, "a") as f:
            f.write("%s  routine: %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), text))
    except OSError:
        pass


# --- Holidays --------------------------------------------------------------------------------

def _nth_weekday(year, month, weekday, n):
    """The nth (from 1) given weekday (Monday 0) of a month, or the last one for n=-1."""
    if n > 0:
        first = datetime.date(year, month, 1)
        return first + datetime.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = datetime.date(year + (month == 12), month % 12 + 1, 1) - datetime.timedelta(days=1)
    return last - datetime.timedelta(days=(last.weekday() - weekday) % 7)


def holidays(year) -> dict:
    """{date: name} for the mornings skipped in `year`. One that falls on a Saturday is also
    observed on the Friday before, and one on a Sunday on the Monday after, except Christmas
    Eve, which goes back to the Friday because the Monday is Christmas."""
    out = {}

    def add(d, name, back=False):
        out[d] = name
        if d.weekday() == 5:
            out.setdefault(d - datetime.timedelta(days=1), name)
        elif d.weekday() == 6:
            out.setdefault(d - datetime.timedelta(days=2) if back else d + datetime.timedelta(days=1), name)

    add(datetime.date(year, 1, 1), "New Year's Day")
    add(datetime.date(year + 1, 1, 1), "New Year's Day")     # a Saturday one is off on December 31
    add(_nth_weekday(year, 5, 0, -1), "Memorial Day")
    add(datetime.date(year, 7, 4), "the Fourth of July")
    add(_nth_weekday(year, 9, 0, 1), "Labor Day")
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    add(thanksgiving, "Thanksgiving")
    add(thanksgiving + datetime.timedelta(days=1), "the day after Thanksgiving")
    add(datetime.date(year, 12, 24), "Christmas Eve", back=True)
    add(datetime.date(year, 12, 25), "Christmas")
    return {d: n for d, n in out.items() if d.year == year}


# --- Places ----------------------------------------------------------------------------------

def meters(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def far(m) -> str:
    miles = m / 1609.34
    if miles < 0.95:
        return "under a mile"
    return "about %d mile%s" % (round(miles), "" if round(miles) == 1 else "s")


def _point(p):
    try:
        return float(p["lat"]), float(p["lon"])
    except (KeyError, TypeError, ValueError):
        return None


def places() -> dict:
    try:
        got = json.loads(PLACES.read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


# --- Deciding --------------------------------------------------------------------------------

def plan(slot, phone, when, where_truck, known=None) -> dict:
    """{"go": bool, "why": str}: whether this run starts the truck, and why in words. phone is
    (lat, lon) or None; when is an aware datetime; where_truck() asks Ram's service where the
    truck last parked, (lat, lon) or None: for the evening, and for a morning run with no phone
    (the Pi's own clock)."""
    p = places() if known is None else known
    radius = float(p.get("radius_m") or RADIUS_M)
    day = when.astimezone(CT).date()
    if slot == "morning":
        if day.weekday() >= 5:
            return {"go": False, "why": "It's the weekend."}
        name = holidays(day.year).get(day)
        if name:
            return {"go": False, "why": "It's %s." % name}
        home = _point(p.get("home"))
        if home is None:
            return {"go": False, "why": "Sunday doesn't know where home is."}
        if phone is None:
            truck = where_truck()
            if truck is None:
                return {"go": False, "why": "Ram's service couldn't say where the truck is."}
            away = meters(truck, home)
            if away > radius:
                return {"go": False, "why": "The truck isn't parked at the house. It's %s away." % far(away)}
            return {"go": True, "why": "The truck is parked at home and it isn't a holiday."}
        away = meters(phone, home)
        if away > radius:
            return {"go": False, "why": "Your phone isn't at the house. It's %s away." % far(away)}
        return {"go": True, "why": "You're home and it isn't a holiday."}
    work = _point(p.get("work"))
    if work is None:
        return {"go": False, "why": "Sunday doesn't know where work is."}
    truck = where_truck()
    if truck is not None:
        away = meters(truck, work)
        if away <= radius:
            return {"go": True, "why": "The truck is parked at work."}
        return {"go": False, "why": "The truck isn't parked at work. It's %s away." % far(away)}
    if phone is None:
        return {"go": False, "why": "Sunday couldn't tell where the truck or your phone is."}
    if meters(phone, work) <= radius:
        return {"go": True, "why": "Ram's service couldn't say where the truck is, but your phone is at work."}
    return {"go": False, "why": "Ram's service couldn't say where the truck is, and your phone isn't at work."}


# --- The truck -------------------------------------------------------------------------------

def truck(action, confirm_s=45, tries=TRIES) -> dict:
    """truck.py's answer for one command, tried again while Ram's service is failing. Only a
    failure truck.py marks with an error is tried again (the service, not the truck refusing
    or a wrong PIN)."""
    env = dict(os.environ, SUNDAY_TRUCK_CONFIRM_S=str(confirm_s))
    out = {}
    for i in range(tries):
        try:
            p = subprocess.run(TRUCK + [action], capture_output=True, text=True, timeout=confirm_s + 90, env=env)
            out = json.loads(p.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
            out = {"ok": False, "say": "I couldn't reach the truck.", "error": "no-answer"}
        log("truck %s try %d -> ok=%s confirmed=%s %s" % (action, i + 1, out.get("ok"), out.get("confirmed"),
                                                           out.get("error", "")))
        if out.get("ok") or not out.get("error") or i == tries - 1:
            return out
        time.sleep(TRY_GAP_S)
    return out


def where_truck():
    out = truck("where", 30, tries=WHERE_TRIES)
    if out.get("ok") and out.get("lat") is not None:
        return float(out["lat"]), float(out["lon"])
    return None


def clock(t) -> str:
    return datetime.datetime.fromtimestamp(t, CT).strftime("%-I:%M %p")


def start_then_unlock() -> tuple:
    """(outcome, title, body) for starting the truck and, once it's running, unlocking it."""
    start = truck("start", START_CONFIRM_S)
    if not start.get("ok"):
        why = start.get("say") or "It didn't answer."
        if start.get("error"):
            why += " I tried for about two minutes."
        return "failed", "Truck didn't start", why
    if not start.get("confirmed"):
        return ("unconfirmed", "Truck may not be running",
                "I asked it to start, but it never confirmed, so I left it locked.")
    started = clock(time.time())
    unlock = truck("unlock", UNLOCK_CONFIRM_S)
    if unlock.get("ok") and unlock.get("confirmed"):
        return "done", "Truck's running and unlocked", "It started at %s, then unlocked." % started
    if unlock.get("ok"):
        return ("unlock-unconfirmed", "Truck's running",
                "It started at %s. I asked it to unlock, but it hasn't confirmed." % started)
    return ("unlock-failed", "Truck's running but locked",
            "It started at %s, but the unlock didn't go through. %s" % (started, unlock.get("say") or ""))


# --- Runs ------------------------------------------------------------------------------------

def _runs() -> list:
    try:
        got = json.loads(RUNS.read_text()).get("runs") or []
        return [r for r in got if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def _keep(run):
    runs = (_runs() + [run])[-KEEP_RUNS:]
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        tmp = RUNS.with_name(RUNS.name + ".tmp")
        tmp.write_text(json.dumps({"runs": runs}, indent=1))
        tmp.replace(RUNS)
    except OSError as e:
        log("run not kept: %s" % e)


def view(job, repeat=False) -> dict:
    """What the app is told about a run."""
    if job.get("done"):
        title, body = job["title"], job["body"]
    elif job.get("stage") == "starting":
        title, body = "Starting your truck", job["why"] + " You'll hear once it's running and unlocked."
    else:
        title, body = "", ""
    return {"ok": True, "id": job["id"], "slot": job["slot"], "test": job["test"], "stage": job.get("stage"),
            "done": bool(job.get("done")), "outcome": job.get("outcome"), "title": title, "body": body,
            "repeat": repeat}


def _finish(job, outcome, title, body):
    with _cond:
        job.update(done=True, stage="done", outcome=outcome, title=title, body=body, finished=time.time())
        _cond.notify_all()
    log("%s%s %s: %s / %s" % (job["slot"], " test" if job["test"] else "", outcome, title, body))
    _keep({k: job.get(k) for k in ("id", "slot", "day", "test", "asked", "finished", "outcome", "title", "body",
                                    "why", "phone_m")})
    if job.get("scheduled"):
        # Nobody is waiting on a run the Pi's clock started: what it did goes to the phone now.
        # A skip (a day off, the truck elsewhere) is only in the Truck screen's list.
        if outcome != "skipped":
            _follow_up(job)
        with _cond:
            job["reported"] = True
            _cond.notify_all()
    elif not job["test"]:
        threading.Thread(target=_follow_up, args=(job,), daemon=True).start()


def _follow_up(job):
    """A result the app never collected goes to the phone through the voice server's follow-ups."""
    if not job.get("scheduled"):
        time.sleep(FOLLOWUP_AFTER_S)
    if job.get("collected"):
        return
    q = urllib.parse.urlencode({"about": job["title"], "text": job["body"], "asked": "%.3f" % job["asked"],
                                "from": "phone"})
    try:
        with urllib.request.urlopen(VOICE + "/late?" + q, timeout=10) as r:
            r.read()
        log("%s result sent to the phone's follow-ups" % job["slot"])
    except OSError as e:
        log("%s result not passed on: %s" % (job["slot"], e))


def _work(job):
    try:
        decided = plan(job["slot"], job["phone"], datetime.datetime.fromtimestamp(job["asked"], CT), where_truck)
        job["why"] = decided["why"]
        if not decided["go"]:
            if job["test"]:
                return _finish(job, "test-skip", "Truck routine test", "Sunday would skip this one. " + decided["why"])
            return _finish(job, "skipped", "Truck not started", decided["why"])
        if job["test"]:
            return _finish(job, "test-go", "Truck routine test",
                           "Sunday would start your truck now, then unlock it once it's running. " + decided["why"])
        with _cond:
            job["stage"] = "starting"
            _cond.notify_all()
        _finish(job, *start_then_unlock())
    except Exception as e:  # a run always ends with something to tell him
        log("%s failed: %s: %s" % (job["slot"], type(e).__name__, e))
        _finish(job, "error", "Truck routine failed", "Something went wrong before the truck was asked anything.")


def _held(job, wait, until_stage):
    """The run once it's finished, or (until_stage) once it has decided to start, waiting up to wait s."""
    end = time.time() + max(0.0, min(float(wait or 0), WAIT_MAX_S))
    with _cond:
        while not job.get("done") and not (until_stage and job.get("stage") == "starting"):
            left = end - time.time()
            if left <= 0:
                break
            _cond.wait(left)
        if job.get("done"):
            job["collected"] = True
        return view(job)


def ask(slot, phone=None, test=False, wait=20.0, now=None, scheduled=False) -> dict:
    """Start (or find) today's run for slot and return it once decided or finished."""
    if slot not in SLOTS:
        return {"ok": False, "error": "slot is morning or evening"}
    now = now or time.time()
    day = datetime.datetime.fromtimestamp(now, CT).date().isoformat()
    with _cond:
        if not test:
            for job in jobs.values():
                if job["slot"] == slot and job["day"] == day and not job["test"]:
                    return dict(view(job), repeat=True)
            for run in reversed(_runs()):
                if run.get("slot") == slot and run.get("day") == day and not run.get("test"):
                    return {"ok": True, "id": run.get("id"), "slot": slot, "test": False, "stage": "done", "done": True,
                            "outcome": run.get("outcome"), "title": run.get("title") or "",
                            "body": run.get("body") or "", "repeat": True}
        home = _point(places().get("home"))
        job = {"id": uuid.uuid4().hex[:12], "slot": slot, "day": day, "test": bool(test), "asked": now,
               "phone": phone, "stage": "checking", "done": False, "why": "", "scheduled": scheduled,
               "phone_m": round(meters(phone, home)) if phone and home else None}
        jobs[job["id"]] = job
        for old in [k for k, v in jobs.items() if v.get("done") and now - v.get("finished", now) > 86400]:
            jobs.pop(old, None)
    log("%s%s %s, phone %s" % (slot, " test" if test else "", "on the Pi's clock" if scheduled else "asked",
                                  "%s m from home" % job["phone_m"] if job["phone_m"] is not None else
                                  ("given" if phone else "not given")))
    threading.Thread(target=_work, args=(job,), daemon=True).start()
    return _held(job, wait, until_stage=True)


def result(run_id, wait=20.0) -> dict:
    with _cond:
        job = jobs.get(run_id)
    if job is None:
        for run in reversed(_runs()):
            if run.get("id") == run_id:
                return {"ok": True, "id": run_id, "slot": run.get("slot"), "test": run.get("test"), "stage": "done",
                        "done": True, "outcome": run.get("outcome"), "title": run.get("title") or "",
                        "body": run.get("body") or "", "repeat": False}
        return {"ok": False, "error": "no such run"}
    return _held(job, wait, until_stage=False)


# --- What the app's Truck screen shows ----------------------------------------------------------

# When the Pi runs each one on its own clock (cron).
ASKS_AT = {"morning": (6, 25), "evening": (16, 55)}
SLOT_TEXT = {
    "morning": ("Weekday mornings", "6:25 AM, Monday to Friday, when the truck is parked at home"),
    "evening": ("Evenings", "4:55 PM every day, when the truck is parked at work"),
}


def next_ask(slot, now=None) -> float:
    """When the slot next runs: the morning one on the next weekday that isn't a holiday, the
    evening one every day."""
    now = now or datetime.datetime.now(CT)
    h, m = ASKS_AT[slot]
    day = now.date()
    for _ in range(400):
        at = datetime.datetime.combine(day, datetime.time(h, m), CT)
        if at > now and (slot == "evening" or (day.weekday() < 5 and day not in holidays(day.year))):
            return at.timestamp()
        day += datetime.timedelta(days=1)
    return 0.0


def status(now=None) -> dict:
    """The two slots with when each runs next, the latest runs, and the next mornings skipped
    for a holiday."""
    now = now or datetime.datetime.now(CT)
    keep = ("id", "slot", "day", "test", "outcome", "title", "body", "asked", "finished")
    runs = sorted(_runs(), key=lambda r: r.get("asked") or 0, reverse=True)[:20]
    skipped = [{"date": d.isoformat(), "name": name}
               for year in (now.year, now.year + 1) for d, name in sorted(holidays(year).items())
               if d >= now.date() and d.weekday() < 5]
    return {
        "ok": True,
        "slots": [{"slot": s, "title": SLOT_TEXT[s][0], "detail": SLOT_TEXT[s][1], "next": next_ask(s, now)}
                  for s in SLOTS],
        "runs": [{k: r.get(k) for k in keep} for r in runs],
        "holidays": skipped[:3],
    }


def run_now(slot) -> dict:
    """A run on the Pi's clock: decided by where the truck is, waited out, and its result sent
    to the phone."""
    got = ask(slot, None, wait=0, scheduled=True)
    job = jobs.get(got.get("id"))
    if job is None:
        return got                      # already ran today
    with _cond:
        while not job.get("reported"):
            _cond.wait(5)
    return view(job)


def main(argv):
    if len(argv) == 2 and argv[0] == "run" and argv[1] in SLOTS:
        print(json.dumps(run_now(argv[1])))
        return 0
    if argv[:1] == ["status"]:
        print(json.dumps(status(), indent=1))
        return 0
    if len(argv) >= 2 and argv[0] == "plan" and argv[1] in SLOTS:
        rest = argv[2:]
        when = datetime.datetime.now(CT)
        if "--when" in rest:
            i = rest.index("--when")
            when = datetime.datetime.strptime(rest[i + 1], "%Y-%m-%d %H:%M").replace(tzinfo=CT)
            rest = rest[:i] + rest[i + 2:]
        phone = (float(rest[0]), float(rest[1])) if len(rest) >= 2 else None
        print(json.dumps(plan(argv[1], phone, when, lambda: None)))
        return 0
    print(__doc__.strip().splitlines()[-2].strip())
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
