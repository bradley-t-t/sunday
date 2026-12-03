#!/usr/bin/env python3
"""The work pickup: every two minutes, makes sure nothing Sunday was doing is left dropped.

Installed at ~/bin/work-pickup.py on the Pi and fired by cron:

    */2 * * * *   flock -n /home/sunday/routine-logs/work-pickup.lock /usr/bin/python3 /home/sunday/bin/work-pickup.py

It asks the voice server's /jobs/sweep (what `services/jobs/JobService.py pickup` calls) to pick back up any job a
restart or a crash cut off, start any that are due, and send again any finished job's answer that
never reached the listener. The server does the same on every start; this catches what goes missing between
starts. A server that doesn't answer is tried three times, twenty seconds apart.

There is no release step: Sunday has one branch, main, and a pull request merged into main is the
release. voice-autodeploy.sh puts it on the Pi and the iPhone within a minute.

Every run writes ~/routine-logs/work-pickup.status.json for the Routines list, and a run that
found something adds one line to ~/routine-logs/work-pickup.log.
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

LOGS = Path.home() / "routine-logs"
PORT = int(os.environ.get("VOICE_PORT", "8794"))
URL = f"http://127.0.0.1:{PORT}/jobs/sweep"
TRIES, GAP = 3, 20


def ask() -> dict:
    err = ""
    for i in range(TRIES):
        try:
            with urllib.request.urlopen(URL, timeout=60) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        if i + 1 < TRIES:
            time.sleep(GAP)
    return {"ok": False, "error": err}


def ids(xs) -> str:
    xs = list(xs or [])
    return ", ".join(xs[:-1]) + (" and " if len(xs) > 1 else "") + xs[-1] if xs else ""


def summary(out: dict) -> str:
    if not out.get("ok"):
        return f"The voice server didn't answer ({(out.get('error') or out.get('reason') or 'no reason given')[:160]})."
    parts = []
    if out.get("picked"):
        parts.append(f"Picked back up {ids(out['picked'])}, cut off partway.")
    if out.get("failed"):
        parts.append(f"{ids(out['failed'])} cut off too many times, so said to have failed.")
    if out.get("started"):
        parts.append(f"Started {ids(out['started'])}, which was waiting.")
    if out.get("resent"):
        parts.append(f"Sent {ids(out['resent'])} again, whose answer never reached him.")
    if out.get("held"):
        parts.append(f"{ids(out['held'])} waiting to carry on.")
    running = int(out.get("running") or 0)
    parts.append("Nothing running." if not running else f"{running} job{'s' if running != 1 else ''} running.")
    return " ".join(parts)


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    out = ask()
    ok = bool(out.get("ok"))
    said = summary(out)
    status = {"routine": "work-pickup", "exit": 0 if ok else 1, "at": time.time(), "summary": said,
              "log": "work-pickup.log"}
    tmp = LOGS / "work-pickup.status.tmp"
    tmp.write_text(json.dumps(status))
    tmp.replace(LOGS / "work-pickup.status.json")
    if not ok or any(out.get(k) for k in ("picked", "failed", "started", "resent")):
        with open(LOGS / "work-pickup.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}  {said}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
