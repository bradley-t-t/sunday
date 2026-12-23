#!/usr/bin/env python3
"""The owner's Garmin watch, read through Garmin's Personal API: steps, heart rate, Body Battery,
stress, sleep and workouts. It only reads.

The API key stays in the credential store. A child process under with-credential.py trades it for a
token that lasts a day, and the token is kept in this process's memory and written nowhere. The
watch reaches Garmin through the phone, so every figure carries the time the watch last synced.

LivePictureService.py calls section() every ten minutes for what is true now. By hand:

    GarminService.py now             today's figures, read from Garmin now
    GarminService.py days [n]        a line for each of the last n days (7, at most 28)
    GarminService.py sleep [n]       a line for each of the last n nights
    GarminService.py workouts [n]    the last n recorded workouts (5)
"""

import base64
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the import below
from constants.servers.ServerConstants import WITH_CREDENTIAL

API = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
CREDENTIAL, KEY_VAR = "garmin-gcdc-api-key", "GARMIN_API_KEY"
CT = ZoneInfo("America/Chicago")
# Seconds for one request, and for the credential store and the token request together.
CALL_TIMEOUT, TOKEN_TIMEOUT = 8, 20
# A token this close to its end is replaced.
TOKEN_SPARE = 3600
# How far back the newest day with figures is looked for, when the watch has been off.
LOOK_BACK = 7
MOST_DAYS = 28

_token, _token_ends, _token_lock = "", 0.0, threading.Lock()


class GarminError(RuntimeError):
    """Garmin or the credential store refused or didn't answer, said without the key or the token."""


def _request(method, path, authorization) -> str:
    # The token address answers 406 to a request that accepts only JSON.
    req = urllib.request.Request(API + path, method=method, headers={
        "Authorization": authorization, "Accept": "*/*", "User-Agent": "sunday-watch/1.0"})
    with urllib.request.urlopen(req, timeout=CALL_TIMEOUT) as r:
        return r.read().decode()


def print_token() -> int:
    """The child's half of token(): the key comes in by the environment and the token goes out by the pipe."""
    if sys.stdout.isatty():
        print("this runs only as a child of GarminService.py", file=sys.stderr)
        return 64
    key = os.environ.get(KEY_VAR)
    if not key:
        print("the credential store gave no Garmin key", file=sys.stderr)
        return 1
    try:
        print(_request("POST", TOKEN_PATH, "ApiKey " + key).strip())
    except urllib.error.HTTPError as e:
        refused = "; the key has expired or was deleted, and a new one is made in Garmin Connect" if e.code in (401, 403) else ""
        print("Garmin refused the key (%d)%s" % (e.code, refused), file=sys.stderr)
        return 1
    except OSError as e:
        print("Garmin's sign-in didn't answer: %s" % e, file=sys.stderr)
        return 1
    return 0


def _ends(token) -> float:
    part = token.split(".")[1]
    return float(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"])


def token(renew=False) -> str:
    global _token, _token_ends
    with _token_lock:
        if _token and not renew and time.time() < _token_ends - TOKEN_SPARE:
            return _token
        env = dict(os.environ, VAULT_START_BUDGET=str(TOKEN_TIMEOUT - CALL_TIMEOUT))
        try:
            p = subprocess.run([sys.executable, str(WITH_CREDENTIAL), CREDENTIAL + "=" + KEY_VAR, "--",
                                sys.executable, str(Path(__file__).resolve()), "token"],
                               capture_output=True, text=True, timeout=TOKEN_TIMEOUT, env=env)
        except subprocess.TimeoutExpired:
            raise GarminError("no Garmin token in %d s" % TOKEN_TIMEOUT) from None
        got = p.stdout.strip()
        if p.returncode or not got:
            raise GarminError((p.stderr.strip().splitlines() or ["no Garmin token"])[-1])
        try:
            _token_ends = _ends(got)
        except (IndexError, KeyError, ValueError):
            raise GarminError("Garmin's token is not in the form it was") from None
        _token = got
        return _token


def get(path, **params):
    """One read from the API, as parsed JSON, or None when Garmin holds nothing for it."""
    if params:
        path += "?" + urllib.parse.urlencode(params)
    for renewed in (False, True):
        try:
            body = _request("GET", path, "Bearer " + token(renew=renewed))
            return json.loads(body) if body.strip() else None
        except urllib.error.HTTPError as e:
            if e.code == 401 and not renewed:
                continue
            raise GarminError("Garmin answered %d for %s" % (e.code, path.split("?")[0])) from None


def _int(v):
    return int(round(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _dig(raw, *keys):
    for k in keys:
        raw = raw.get(k) if isinstance(raw, dict) else None
    return raw


def _gmt(iso):
    """Garmin's GMT time, "2026-01-02T14:07:00.0", as epoch seconds, or None."""
    try:
        return datetime.fromisoformat(str(iso).split(".")[0]).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _span(now, n) -> tuple:
    """The first and last day of the n days ending today, as Garmin writes a date."""
    today = datetime.fromtimestamp(now, CT).date()
    return (today - timedelta(days=n - 1)).isoformat(), today.isoformat()


def parse_day(raw) -> dict:
    """One of Garmin's daily summaries, as the figures kept here."""
    return {"date": raw.get("calendarDate"), "at": _gmt(_dig(raw, "wellnessChronology", "endTimestampGmt")),
            "steps": _int(_dig(raw, "movement", "steps", "value")),
            "step_goal": _int(_dig(raw, "movement", "steps", "goal")),
            "floors": _int(_dig(raw, "movement", "floorsAscended", "value")),
            "calories": _int(_dig(raw, "calories", "burnedTotal")),
            "resting_hr": _int(_dig(raw, "heartRate", "restingValue")),
            "low_hr": _int(_dig(raw, "heartRate", "minValue")), "high_hr": _int(_dig(raw, "heartRate", "maxValue")),
            "body_battery": _int(_dig(raw, "bodyBattery", "latestValue")),
            "stress": _int(_dig(raw, "stress", "avgLevel"))}


def parse_night(raw):
    """One night's sleep, or None for a night the watch recorded none."""
    if not isinstance(raw, dict) or not raw.get("sleepTimeSeconds"):
        return None
    ended = raw.get("sleepEndTimestampGMT")
    quality = _dig(raw, "sleepScores", "overall", "qualifierKey")
    return {"date": raw.get("calendarDate"), "asleep_s": _int(raw["sleepTimeSeconds"]),
            "score": _int(_dig(raw, "sleepScores", "overall", "value")),
            "quality": quality.lower() if isinstance(quality, str) else None,
            "ended": ended / 1000 if isinstance(ended, (int, float)) else None,
            "deep_s": _int(raw.get("deepSleepSeconds")), "rem_s": _int(raw.get("remSleepSeconds")),
            "light_s": _int(raw.get("lightSleepSeconds")), "awake_s": _int(raw.get("awakeSleepSeconds"))}


def days(now, n) -> list:
    first, last = _span(now, n)
    raw = get("/usersummary-service/v2/dailysummaries", startDate=first, endDate=last) or {}
    return sorted((parse_day(d) for d in raw.get("data") or []), key=lambda d: d["date"] or "")


def nights(now, n) -> list:
    first, last = _span(now, n)
    raw = get("/sleep-service/sleep/dailySleepSummariesByDate", startDate=first, endDate=last) or []
    return sorted((x for x in map(parse_night, raw) if x), key=lambda x: x["date"] or "")


def workouts(n) -> list:
    raw = get("/activitylist-service/activities/search/activities", start=0, limit=n) or []
    return [a for a in raw if isinstance(a, dict)]


def section(now, old=None) -> dict:
    """The watch as live.json holds it. "at" is when the watch last synced and "read_at" is when
    Garmin last answered: a watch left on the dresser ages the first and not the second."""
    found = days(now, LOOK_BACK)
    if not found:
        return {"at": None, "read_at": now, "date": None}
    day = found[-1]
    beats = (get("/wellness-service/wellness/dailyHeartRate", date=day["date"]) or {}).get("heartRateValues") or []
    beat = next(((t / 1000, _int(v)) for t, v in reversed(beats) if v), (None, None))
    slept = nights(now, 1)
    return dict(day, read_at=now, heart_rate=beat[1], heart_rate_at=beat[0], sleep=slept[-1] if slept else None)


def _length(seconds) -> str:
    h, m = divmod((seconds or 0) // 60, 60)
    return "%d h %d min" % (h, m) if h else "%d min" % m


def _join(*pairs) -> str:
    return ", ".join(form % value for form, value in pairs if value is not None)


def figures(day) -> str:
    return _join(("%s steps", "{:,}".format(day["steps"]) if day.get("steps") is not None else None),
                 ("Body Battery %d", day.get("body_battery")), ("resting heart rate %d", day.get("resting_hr")),
                 ("average stress %d", day.get("stress")))


def night_line(night) -> str:
    return "%s asleep" % _length(night["asleep_s"]) + "".join(
        [", score %d" % night["score"] if night.get("score") is not None else "",
         " (%s)" % night["quality"] if night.get("quality") else ""])


def _clock(t) -> str:
    return datetime.fromtimestamp(t, CT).strftime("%-I:%M %p") if t else "an unknown time"


def _day(iso, back=0) -> datetime:
    return datetime.strptime(iso, "%Y-%m-%d") - timedelta(days=back)


def _night_name(iso) -> str:
    """A night by both its days. Garmin files it under the morning, and people name it by the evening."""
    return "%s night into %s" % (_day(iso, 1).strftime("%A"), _day(iso).strftime("%A %B %-d"))


def _print_now(now):
    s = section(now)
    if not s["date"]:
        print("The watch has sent Garmin nothing in the last %d days." % LOOK_BACK)
        return
    print("%s, watch last synced %s: %s" % (_day(s["date"]).strftime("%A %B %-d"), _clock(s["at"]), figures(s)))
    if s["heart_rate"]:
        print("Heart rate %d at %s; low %s, high %s that day" % (
            s["heart_rate"], _clock(s["heart_rate_at"]), s["low_hr"], s["high_hr"]))
    print("Last night: " + (night_line(s["sleep"]) if s["sleep"] else "no sleep recorded"))


def _print_days(now, n):
    found = days(now, n)
    for d in found:
        print("%s: %s" % (_day(d["date"]).strftime("%A %B %-d"), ", ".join(x for x in (figures(d), _join(
            ("low heart rate %d", d["low_hr"]), ("high %d", d["high_hr"]), ("%d floors", d["floors"]),
            ("%d calories", d["calories"]))) if x)))
    if not found:
        print("No figures in the last %d days." % n)


def _print_nights(now, n):
    found = nights(now, n)
    for x in found:
        print("%s: %s; deep %s, REM %s, light %s, awake %s; woke %s" % (
            _night_name(x["date"]), night_line(x), _length(x["deep_s"]), _length(x["rem_s"]), _length(x["light_s"]),
            _length(x["awake_s"]), _clock(x["ended"])))
    print("Any other night of the last %d has no sleep recorded." % n)


def _print_workouts(n):
    found = workouts(n)
    for a in found:
        print("%s: %s, %s%s" % (
            a.get("startTimeLocal"), a.get("activityName") or _dig(a, "activityType", "typeKey"),
            _length(_int(a.get("duration"))),
            ", %.2f miles" % (a["distance"] / 1609.344) if a.get("distance") else ""))
    if not found:
        print("No workouts are recorded.")


def main(argv) -> int:
    verb = argv[0] if argv else "now"
    if verb == "token":
        return print_token()
    now = time.time()
    verbs = {"now": lambda n: _print_now(now), "days": lambda n: _print_days(now, n),
             "sleep": lambda n: _print_nights(now, n), "workouts": _print_workouts}
    if verb not in verbs or (len(argv) > 1 and not argv[1].isdigit()):
        print(__doc__.strip().split("By hand:\n\n")[-1], file=sys.stderr)
        return 64
    n = int(argv[1]) if len(argv) > 1 else 5 if verb == "workouts" else 7
    try:
        verbs[verb](max(1, min(n, MOST_DAYS)))
    except (GarminError, OSError, ValueError) as e:
        print("the watch couldn't be read: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
