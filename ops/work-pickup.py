#!/usr/bin/env python3
"""The work pickup: every two minutes, makes sure nothing Sunday was doing is left dropped.

Installed at ~/bin/work-pickup.py on the Pi and fired by cron:

    # The work pickup. Every two minutes, picks back up any of Sunday's jobs that a restart or
    # a crash cut off, starts any that are due, sends again any job's answer that never reached
    # him, and releases saved work.
    */2 * * * *   flock -n /home/sunday/routine-logs/work-pickup.lock /usr/bin/python3 /home/sunday/bin/work-pickup.py

It asks the voice server, which holds the job list (/jobs/sweep on 127.0.0.1, what
`jobs.py pickup` calls). The server also picks its cut-off jobs back up every time it starts;
this catches what goes missing between starts: a job whose session died with no word, one
held for the usage limit whose time has come, and a finished job's answer that was never
said. A server that doesn't answer is tried three times, twenty seconds apart (it may be
starting), then the run is marked failed; systemd restarts a server that died, and its start
picks the work back up.

It also puts Sunday's saved work live. Work landed on develop and never released was the other
way requests went unfinished: the Pi runs main, so a fix parked on develop never reached him.
When develop holds work main doesn't, nothing is already on its way into main, and develop has
been still for two minutes (so a session landing several pieces finishes first), develop is
released into main; the autodeploy picks it up within a minute.

Every run writes ~/routine-logs/work-pickup.status.json for the Routines list, and a run that
found something adds one line to ~/routine-logs/work-pickup.log.
"""
import calendar
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

LOGS = Path.home() / "routine-logs"
PORT = int(os.environ.get("VOICE_PORT", "8794"))
URL = f"http://127.0.0.1:{PORT}/jobs/sweep"
TRIES, GAP = 3, 20
CHECKOUT = Path.home() / "voice-src" / "Sunday"     # the autodeploy's checkout, read only for its remote
SETTLE_S = 120


def gh(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)


def release() -> tuple:
    """(ok, what happened): develop released into main when it holds work main doesn't."""
    try:
        url = subprocess.run(["git", "-C", str(CHECKOUT), "remote", "get-url", "origin"], capture_output=True,
                             text=True, timeout=20).stdout.strip()
        repo = url.split("github.com", 1)[1].lstrip(":/").removesuffix(".git")
        cmp = gh("api", f"repos/{repo}/compare/main...develop")
        if cmp.returncode:
            return False, f"couldn't compare develop with main ({cmp.stderr.strip()[:120]})"
        cmp = json.loads(cmp.stdout)
        work = [c for c in cmp.get("commits") or [] if len(c.get("parents") or []) == 1]
        if not cmp.get("ahead_by") or not work:
            return True, ""
        head = gh("api", f"repos/{repo}/commits/develop", "--jq", ".commit.committer.date")
        stamp = calendar.timegm(time.strptime(head.stdout.strip(), "%Y-%m-%dT%H:%M:%SZ"))
        if time.time() - stamp < SETTLE_S:
            return True, f"{len(work)} change{'s' if len(work) != 1 else ''} saved, released once develop is still."
        open_ = gh("pr", "list", "--repo", repo, "--base", "main", "--state", "open",
                   "--json", "number,headRefName,createdAt")
        if open_.returncode:
            return False, f"couldn't list the releases on their way ({open_.stderr.strip()[:120]})"
        if waiting := json.loads(open_.stdout or "[]"):
            # One already on its way is left to whoever opened it, unless it has sat for fifteen
            # minutes: then nobody is coming back for it, and it is merged here.
            stale = [p for p in waiting if p.get("headRefName") == "develop" and time.time() - calendar.timegm(
                time.strptime(p["createdAt"], "%Y-%m-%dT%H:%M:%SZ")) > 900]
            if not stale:
                return True, "a release is already on its way."
            merged = gh("pr", "merge", str(stale[0]["number"]), "--repo", repo, "--merge")
            if merged.returncode:
                return False, f"the release left open couldn't be merged ({merged.stderr.strip()[:120]})"
            return True, f"Released {len(work)} saved change{'s' if len(work) != 1 else ''} to the Pi."
        subjects = [c["commit"]["message"].splitlines()[0] for c in work]
        title = "Release: " + (subjects[-1] if len(subjects) == 1 else f"{len(subjects)} saved changes")
        body = "Released by the work pickup, so saved work reaches the Pi:\n\n" + "\n".join(f"- {s}" for s in subjects)
        pr = gh("pr", "create", "--repo", repo, "--base", "main", "--head", "develop", "--title", title[:120],
                "--body", body)
        if pr.returncode:
            return False, f"couldn't open the release ({pr.stderr.strip()[:120]})"
        merged = gh("pr", "merge", pr.stdout.strip().splitlines()[-1], "--repo", repo, "--merge")
        if merged.returncode:
            return False, f"the release couldn't be merged ({merged.stderr.strip()[:120]})"
        return True, f"Released {len(work)} saved change{'s' if len(work) != 1 else ''} to the Pi."
    except Exception as e:
        return False, f"the release check failed ({type(e).__name__}: {str(e)[:120]})"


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
    released_ok, released = release()
    if released:
        said = f"{said} {released}"
    ok = ok and released_ok
    status = {"routine": "work-pickup", "exit": 0 if ok else 1, "at": time.time(), "summary": said,
              "log": "work-pickup.log"}
    tmp = LOGS / "work-pickup.status.tmp"
    tmp.write_text(json.dumps(status))
    tmp.replace(LOGS / "work-pickup.status.json")
    if not ok or released.startswith("Released") or any(out.get(k) for k in ("picked", "failed", "started", "resent")):
        with open(LOGS / "work-pickup.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}  {said}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
