#!/usr/bin/env python3
"""Start then unlock the truck by cron: weekday mornings when parked at home (not on holidays), evenings
when parked at work. Each slot runs once a day; home and work live only in state/places.json on the Pi."""
import datetime
import json
import math
import os
import runpy
import sys
import threading
import time
import traceback
import uuid

from constants.cars.CarConfig import CT, HOME, STATE
from services.files.CarFileService import log as _log, read_json
from services.trucks.TruckCommandService import ask_truck
from services.trucks.TruckRetryService import start_again
from services.trucks.TruckRunService import keep_run, kept_runs, put_run, runs_locked, take_slot, wait_slot
from services.voices.PhoneVoiceService import voice_request
from utils.clocks.ClockUtility import clock

USAGE = """    CarRoutine.py run morning|evening                     a run on the Pi's clock
    CarRoutine.py status                                  what the app's Truck screen is shown
    CarRoutine.py plan morning|evening [lat lon] [--when "YYYY-MM-DD HH:MM"]
                                                       what a run would decide, without Ram's service"""
PLACES = STATE / "places.json"
# The one list of the owner's holidays, which the work routines read too.
WORKDAYS = HOME / ".config/owner/intelligence/error-reporting/services/srm/WorkdayService.py"
NO_LIST = "I couldn't read the holiday list, so I counted today as a workday."

SLOTS = ("morning", "evening")
RADIUS_M = 400            # this close to home or work counts as there
START_CONFIRM_S = 75      # how long a start waits for the truck to say it's running
UNLOCK_CONFIRM_S = 45
TRIES = 3                 # Ram's service failing: this many tries ...
TRY_GAP_S = 30            # ... this far apart, about two minutes in all
WHERE_TRIES = 2
WAIT_MAX_S = 25           # the longest one request is held open
FOLLOWUP_AFTER_S = 20     # a result not collected this long after it's ready goes to the follow-ups
RUN_MAX_S = 30 * 60       # longer than every try of a whole run takes: another run is waited for this long

_cond = threading.Condition()
jobs: dict = {}           # id -> the run, while this process is up
watched: set = set()      # the slots whose run, in another process, this one is waiting out

GOING = {"title": "Truck routine already running", "body": "You'll hear how it went once it's finished."}
CUT_OFF = {               # the last command a run sent before it died -> what is known of the truck
    "start": "It stopped while asking the truck to start, so the truck may be off. I didn't ask again.",
    "unlock": "The truck started, but it stopped while asking for the unlock, so the truck may be locked. "
              "I didn't ask again.",
}


def log(text):
    _log("routine: %s" % text)


def _holiday_rule():
    """The shared list's own holiday(day), read fresh each time, or None when it can't be read."""
    try:
        rule = runpy.run_path(str(WORKDAYS))["holiday"]
        rule(datetime.date.today())
        return rule
    except Exception as e:  # whatever is wrong with that file, the truck still starts on a workday
        log("the holiday list can't be read, so every weekday counts as a workday: %s: %s" % (type(e).__name__, e))
        return None


def holidays(year) -> dict | None:
    """{date: name} of the days in `year` the shared list calls a holiday, or None when it can't be read."""
    rule = _holiday_rule()
    if rule is None:
        return None
    first = datetime.date(year, 1, 1)
    days = (first + datetime.timedelta(days=n) for n in range((datetime.date(year + 1, 1, 1) - first).days))
    return {d: name for d in days if (name := rule(d))}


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
    return read_json(PLACES)


def plan(slot, phone, when, where_truck, known=None) -> dict:
    """{"go", "why"} for this run, and "blind" when it skips only because nobody could say where the truck is. phone is
    (lat, lon) or None, when an aware datetime, and where_truck() where the truck last parked, or None."""
    p = places() if known is None else known
    radius = float(p.get("radius_m") or RADIUS_M)
    day = when.astimezone(CT).date()
    if slot == "morning":
        if day.weekday() >= 5:
            return {"go": False, "why": "It's the weekend."}
        listed = holidays(day.year)
        name = (listed or {}).get(day)
        if name:
            return {"go": False, "why": "It's %s." % name}
        workday = "it isn't a holiday." if listed is not None else "it's a weekday. " + NO_LIST
        home = _point(p.get("home"))
        if home is None:
            return {"go": False, "why": "Sunday doesn't know where home is."}
        if phone is None:
            truck = where_truck()
            if truck is None:
                return {"go": False, "blind": True, "why": "Ram's service couldn't say where the truck is."}
            away = meters(truck, home)
            if away > radius:
                return {"go": False, "why": "The truck isn't parked at the house. It's %s away." % far(away)}
            return {"go": True, "why": "The truck is parked at home and " + workday}
        away = meters(phone, home)
        if away > radius:
            return {"go": False, "why": "Your phone isn't at the house. It's %s away." % far(away)}
        return {"go": True, "why": "You're home and " + workday}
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
        return {"go": False, "blind": True, "why": "Sunday couldn't tell where the truck or your phone is."}
    if meters(phone, work) <= radius:
        return {"go": True, "why": "Ram's service couldn't say where the truck is, but your phone is at work."}
    return {"go": False, "blind": True,
            "why": "Ram's service couldn't say where the truck is, and your phone isn't at work."}


def truck(action, confirm_s=45, tries=TRIES) -> dict:
    """Run one TruckService.py command, retrying only service errors. A wrong PIN is never retried, and a refused
    start only by start_again()."""
    env = dict(os.environ, SUNDAY_TRUCK_CONFIRM_S=str(confirm_s))
    out = {}
    for i in range(tries):
        out = ask_truck(action, confirm_s + 90, env) or {"ok": False, "say": "I couldn't reach the truck.",
                                                         "error": "no-answer"}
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


def _sending(job, action):
    """Written down before the command goes out, so a run that takes over from this one never sends it twice."""
    job["sent"] = action
    keep_run(_claim(job))


def start_then_unlock(job) -> tuple:
    """(outcome, title, body) for starting the truck and, once it's running, unlocking it."""
    _sending(job, "start")
    start = start_again(truck("start", START_CONFIRM_S), job["asked"], truck, START_CONFIRM_S, lambda seen: plan(
        job["slot"], None, datetime.datetime.now(CT), lambda: _point(seen)))
    if not start.get("ok"):
        job["refused"] = start.get("reason")
        why = start.get("say") or "It didn't answer."
        if start.get("error"):
            why += " I tried for about two minutes."
        return "failed", "Truck didn't start", why
    if not start.get("confirmed"):
        return ("unconfirmed", "Truck may not be running",
                "I asked it to start, but it never confirmed, so I left it locked.")
    started = clock(time.time(), CT)
    _sending(job, "unlock")
    unlock = truck("unlock", UNLOCK_CONFIRM_S)
    if unlock.get("ok") and unlock.get("confirmed"):
        return "done", "Truck's running and unlocked", "It started at %s, then unlocked." % started
    if unlock.get("ok"):
        return ("unlock-unconfirmed", "Truck's running",
                "It started at %s. I asked it to unlock, but it hasn't confirmed." % started)
    return ("unlock-failed", "Truck's running but locked",
            "It started at %s, but the unlock didn't go through. %s" % (started, unlock.get("say") or ""))


def _runs() -> list:
    return [r for r in kept_runs() if r.get("finished")]


def _claim(job) -> dict:
    """What RUNS says of a run that isn't finished: that it is at its slot, and the last command it sent."""
    return {k: job.get(k) for k in ("id", "slot", "day", "test", "asked", "sent")}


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


def _kept_view(run) -> dict:
    """The same about a run read back from RUNS."""
    return {"ok": True, "id": run.get("id"), "slot": run.get("slot"), "test": run.get("test"),
            "stage": "done", "done": True, "outcome": run.get("outcome"), "title": run.get("title") or "",
            "body": run.get("body") or "", "repeat": False}


def _going(run) -> dict:
    """The same to whoever asks for a run that is still going."""
    return dict({"ok": True, "id": run.get("id") or "", "slot": run["slot"], "test": False, "stage": "checking",
                 "done": False, "outcome": None, "repeat": True}, **GOING)


def _finish(job, outcome, title, body):
    with _cond:
        job.update(done=True, stage="done", outcome=outcome, title=title, body=body, finished=time.time())
        _cond.notify_all()
    log("%s%s %s: %s / %s" % (job["slot"], " test" if job["test"] else "", outcome, title, body))
    keep_run({k: job.get(k) for k in ("id", "slot", "day", "test", "asked", "finished", "outcome", "title", "body",
                                    "why", "phone_m", "refused")})
    if job.get("lock"):
        job["lock"].close()     # after the result is kept: whoever waited for the slot reads it next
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
    q = {"about": job["title"], "text": job["body"], "asked": "%.3f" % job["asked"], "from": "phone"}
    try:
        voice_request("/late", q, timeout=10)
        log("%s result sent to the phone's follow-ups" % job["slot"])
    except OSError as e:
        log("%s result not passed on: %s" % (job["slot"], e))


def _work(job):
    try:
        if job["sent"]:         # by a run that died: the truck may have done it, so it is told and not sent again
            return _finish(job, "unknown", "Truck routine stopped partway", CUT_OFF[job["sent"]])
        decided = plan(job["slot"], job["phone"], datetime.datetime.fromtimestamp(job["asked"], CT), where_truck)
        job["why"] = decided["why"]
        if not decided["go"]:
            if job["test"]:
                return _finish(job, "test-skip", "Truck routine test", "Sunday would skip this one. " + decided["why"])
            if decided.get("blind"):
                # Not knowing where the truck is isn't a reason to stay quiet: it goes to the phone and
                # the ledger like a failed start, so a cold, locked truck is never found by surprise.
                return _finish(job, "unknown", "Truck not started",
                               decided["why"] + " I didn't start it or unlock it.")
            return _finish(job, "skipped", "Truck not started", decided["why"])
        if job["test"]:
            return _finish(job, "test-go", "Truck routine test",
                           "Sunday would start your truck now, then unlock it once it's running. " + decided["why"])
        with _cond:
            job["stage"] = "starting"
            _cond.notify_all()
        outcome, title, body = start_then_unlock(job)
        _finish(job, outcome, title, body + (" " + NO_LIST if NO_LIST in job["why"] else ""))
    except Exception as e:  # a run always ends with something to tell the owner
        log("%s failed: %s: %s\n%s" % (job["slot"], type(e).__name__, e, traceback.format_exc()))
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
        return view(job)


def ask(slot, phone=None, test=False, wait=20.0, now=None, scheduled=False) -> dict:
    """Start (or find) today's run for slot and return it once decided or finished."""
    if slot not in SLOTS:
        return {"ok": False, "error": "slot is morning or evening"}
    now = now or time.time()
    day = datetime.datetime.fromtimestamp(now, CT).date().isoformat()
    held = sent = None
    with _cond, runs_locked():
        if not test:
            for job in jobs.values():
                if job["slot"] == slot and job["day"] == day and not job["test"]:
                    return dict(view(job), repeat=True) if job["done"] else _going(job)
            today = [r for r in reversed(kept_runs())
                     if r.get("slot") == slot and r.get("day") == day and not r.get("test")]
            for run in today:
                if run.get("finished"):
                    return dict(_kept_view(run), test=False, repeat=True)
            last = today[0] if today else {"slot": slot}
            try:
                held = take_slot(slot)
            except BlockingIOError:
                if not scheduled and slot not in watched:
                    watched.add(slot)
                    threading.Thread(target=_watch, args=(slot, phone), daemon=True).start()
                return _going(last)
            sent = last.get("sent")
        home = _point(places().get("home"))
        job = {"id": uuid.uuid4().hex[:12], "slot": slot, "day": day, "test": bool(test), "asked": now,
               "phone": phone, "stage": "checking", "done": False, "why": "", "scheduled": scheduled,
               "lock": held, "sent": sent, "phone_m": round(meters(phone, home)) if phone and home else None}
        jobs[job["id"]] = job
        if not test:
            put_run(_claim(job))
        for old in [k for k, v in jobs.items() if v.get("done") and now - v.get("finished", now) > 86400]:
            jobs.pop(old, None)
    log("%s%s %s, phone %s" % (slot, " test" if test else "", "on the Pi's clock" if scheduled else "asked",
                                  "%s m from home" % job["phone_m"] if job["phone_m"] is not None else
                                  ("given" if phone else "not given")))
    threading.Thread(target=_work, args=(job,), daemon=True).start()
    return _held(job, wait, until_stage=True)


def _outlast(slot, phone=None, scheduled=False) -> dict:
    """Wait for another process's run to end, then ask again, since it may have died. A run still going after
    RUN_MAX_S is left alone, and the owner is told."""
    end = time.monotonic() + RUN_MAX_S
    while wait_slot(slot, end - time.monotonic()):
        got = ask(slot, phone, wait=0, scheduled=scheduled)
        if got["done"] or not got["repeat"]:
            return got
    out = {"ok": True, "slot": slot, "outcome": "unknown", "title": "Truck routine is stuck",
           "body": "It hasn't finished after half an hour, so I can't say whether the truck is running or unlocked."}
    _follow_up(dict(out, scheduled=True, asked=time.time()))
    return out


def _watch(slot, phone):
    """For someone told the slot's run was already going. That run tells the phone how it went, except a skip, which is
    told here. When it died, the run that takes over tells."""
    try:
        got = _outlast(slot, phone)
        if got.get("repeat") and got["outcome"] == "skipped":
            _follow_up(dict(got, scheduled=True, asked=time.time()))
    finally:
        with _cond:
            watched.discard(slot)


def result(run_id, wait=20.0) -> dict:
    with _cond:
        job = jobs.get(run_id)
    if job is None:
        for run in reversed(_runs()):
            if run.get("id") == run_id:
                return _kept_view(run)
        return {"ok": False, "error": "no such run"}
    return _held(job, wait, until_stage=False)


def collected(run_id):
    """The app has this run's result, so it gets no follow-up. Called once the answer is written out."""
    with _cond:
        if run_id in jobs:
            jobs[run_id]["collected"] = True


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
    off = {} if slot == "evening" else {**(holidays(day.year) or {}), **(holidays(day.year + 1) or {})}
    for _ in range(400):
        at = datetime.datetime.combine(day, datetime.time(h, m), CT)
        if at > now and (slot == "evening" or (day.weekday() < 5 and day not in off)):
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
               for year in (now.year, now.year + 1) for d, name in sorted((holidays(year) or {}).items())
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
    if got["repeat"] and not got["done"]:
        got = _outlast(slot, scheduled=True)
    job = jobs.get(got.get("id"))
    if job is None:
        return got                      # already ran today
    with _cond:
        while not job.get("reported"):
            _cond.wait(5)
    return view(job)


def main(argv):
    if len(argv) == 2 and argv[0] == "run" and argv[1] in SLOTS:
        result = run_now(argv[1])
        print(json.dumps(result))
        # A truck that didn't start or unlock is not a code fault: `decision` tells routine-run.py
        # to send no repair agent, which would start the truck again to test a fix.
        outcome = result.get("outcome")
        if NO_LIST in (result.get("body") or ""):
            print("ROUTINE-STATUS: decision %s %s: the holiday list %s can't be read" % (argv[1], outcome, WORKDAYS))
        elif outcome in ("done", "skipped") or result.get("repeat"):
            print("ROUTINE-STATUS: ok %s %s" % (argv[1], outcome or "already ran today"))
        else:
            print("ROUTINE-STATUS: decision %s %s: %s %s" % (
                argv[1], outcome, result.get("title") or "", result.get("body") or ""))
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
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
