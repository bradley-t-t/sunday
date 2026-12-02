"""The job list's command line (JobService.py start, list, stop and the rest) and the Mac jobs' helpers,
which run in a process of their own. JobService.py's main calls this; it imports nothing from JobService.py."""

import json
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from utils.jobs.JobUtility import FINAL, PORT, render
from utils.environments.EnvironmentUtility import env_float


# ---------------------------------------------------------------- Mac helpers (own process)

def _relay(here: str):
    """RelayService.py, imported here in a helper process of its own: on import it takes over SIGTERM,
    which the voice server must keep."""
    sys.path.insert(0, here)
    from services.relays import RelayService as relay
    return relay


def _emit(**ev):
    print(json.dumps(ev), flush=True)


def mac_helper(spec: dict):
    """Start a Mac job by RelayService.py's new path: map the folder and check it, then hand the brief to
    the live desk, or say the desk isn't open so the runner runs it headless. One JSON event per
    line on stdout: folder (ok or why not), then desk or not_live."""
    relay = _relay(spec["here"])
    folder = relay.on_mac(spec["folder"])
    try:
        p = relay.on("mac", f"test -d {shlex.quote(folder)}", 20)
    except subprocess.TimeoutExpired:
        p = None
    if p is None or p.returncode not in (0, 1):
        _emit(event="folder", ok=False, folder=folder, why="unreachable",
              detail="the Mac can't be reached " + ((p.stderr or "").strip()[-200:] if p else "(timed out)"))
        return
    if p.returncode == 1:
        _emit(event="folder", ok=False, folder=folder, why="no_folder",
              detail=f"there is no folder {folder} on the Mac. The projects are under "
                     f"{relay.mtoa_config.get('desk.home', '~')}/Development; list it with ssh {relay.MAC} ls and "
                     "pass the absolute path")
        return
    _emit(event="folder", ok=True, folder=folder)
    jid = spec["id"]

    def post(verb: str) -> str:
        return (f"ssh {relay.HOST} \"VOICE_PORT={spec['port']} {spec['python']} {spec['jobs']} {verb} {jid}\" "
                f"<<'EOF'\n<{'the answer' if verb != 'news' else 'that one sentence'}>\nEOF")

    news = (f"If, before it's finished, you need {{his}} decision or find something {{he}}'d want to know right now, "
            f"post it once, in one plain sentence, by running:\n{post('news')}\nThe job keeps running.")
    brief = (relay._render("New task from {user} by voice.") + f" Work it in {folder}.\n\n{spec['task']}"
             f"{relay.NEW_SUFFIX}\n\n" + render(
                 f"(This is job {jid} on {{assistant}}'s job list. Run it in a background agent with a complete brief, "
                 "as you do for every task here, and keep taking messages. Whatever is said by voice about this work "
                 "later reaches you here: pass it to that agent before anything else, or stop the agent and brief a "
                 "new one.)"))
    back = render(f"\n\n(Sent by voice through the {{assistant}} speaker. The answer is read aloud from "
                  f"{{assistant}}'s job list, not by you: never send it to /say. When the job is finished, post the "
                  f"final answer, two or three plain sentences, by running:\n{post('done')}\nIf it can't be "
                  f"finished, post why the same way, with failed in place of done. {news})") + relay.VOICE
    if relay.deliver_live(relay.desk_title(), brief, back):
        _emit(event="desk")
        return
    prompt = (f"{spec['task']}{relay.NEW_SUFFIX}\n\n" + render(
        f"(This is job {jid} on {{assistant}}'s job list; your final reply is read aloud from it, so never send "
        f"anything to /say yourself. {news})"))
    _emit(event="not_live", folder=folder, ssh=relay.MAC, prompt=prompt)


def mac_tell(spec: dict):
    """Put a message in front of the live desk with nothing read aloud for it: he already knows."""
    relay = _relay(spec["here"])
    back = render("\n\n(Sent by voice through the {assistant} speaker. {He} has already been told, so don't read "
                  "anything aloud for this.)")
    _emit(delivered=relay.deliver_live(relay.desk_title(), spec["message"] + relay.ADAPT, back))


# ---------------------------------------------------------------- the command line

def _call(path: str, timeout: float = 15, **q) -> dict:
    url = f"http://127.0.0.1:{PORT}{path}?" + urllib.parse.urlencode({k: v for k, v in q.items() if v not in (None, "")})
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            return {"ok": False, "error": f"the job list answered {e.code}"}
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"the job list isn't reachable ({e})", "unreachable": True}


def _line(j: dict) -> str:
    took = ""
    if j["status"] == "running" and j.get("started"):
        took = f" {int((time.time() - j['started']) // 60)}m"
    tail = f" - {j['progress']}" if j["status"] == "running" and j.get("progress") else ""
    if j["status"] in FINAL:
        tail = f" - {(j.get('result') or j.get('error') or '')[:160]}"
    return f"{j['id']} {j['status']}{took} {j['where']}: {j['label']}{tail}"


def _cli_text(a) -> str:
    """The words given, or what came on stdin for a report given none."""
    text = " ".join(a.text).strip()
    if not text and a.cmd in ("done", "failed", "news") and not sys.stdin.isatty():
        text = sys.stdin.read().strip()
    return text


def _cli_not_done(out: dict) -> int:
    print(f"Not done: {out.get('error') or out.get('reason')}", file=sys.stderr)
    return 1


def _cli_start(a, thread: str) -> int:
    folder = a.folder
    if a.where == "pi":
        folder = os.path.abspath(os.path.expanduser(folder or str(Path.home())))
    wait = env_float("VOICE_JOB_START_WAIT", 12) if a.where == "mac" else 0
    out = _call("/jobs/start", timeout=wait + 15, task=" ".join(a.task), where=a.where, folder=folder,
                label=a.label, thread=thread, wait=wait or None)
    if not out.get("ok"):
        print(f"Not started: {out.get('error') or out.get('reason')}", file=sys.stderr)
        return 1
    print(out["said"] + " Its result is said on its own when it finishes.")
    return 0


def _cli_pickup(a, thread: str) -> int:
    out = _call("/jobs/sweep", timeout=60)
    if not out.get("ok"):
        print(out.get("error") or out.get("reason") or "the voice server didn't answer", file=sys.stderr)
        return 1
    print(json.dumps({k: out.get(k) for k in ("picked", "failed", "started", "resent", "held", "running")}))
    return 0


def _cli_resume(a, thread: str) -> int:
    out = _call("/jobs/resume", id=a.id, words=" ".join(a.text).strip(), thread=thread)
    if out.get("ok"):
        print(f"Picked {out['job']['id']} back up ({out['job']['label']}); it carries on where it stopped and is "
              "said when it finishes.")
        return 0
    print(f"Not picked up: {out.get('error') or out.get('reason')}", file=sys.stderr)
    return 1


def _cli_list(a, thread: str) -> int:
    out = _call("/jobs")
    if not out.get("ok"):
        print(out.get("error") or out.get("reason"), file=sys.stderr)
        return 1
    print(out["describe"])
    for j in out["jobs"]:
        print("  " + _line(j))
    return 0


def _cli_stop(a, thread: str) -> int:
    out = _call("/jobs/stop", id=a.id)
    if out.get("ok"):
        print(f"Stopped {out['job']['id']}: {out['job']['label']}." if out["job"]["status"] == "stopped"
              else f"{out['job']['id']} had already {out['job']['status'].replace('done', 'finished')}.")
        return 0
    return _cli_not_done(out)


def _cli_change(a, thread: str) -> int:
    text = _cli_text(a)
    out = _call("/jobs/change", id=a.id, words=text, thread=thread)
    if out.get("ok"):
        print(f"Passed to {out['job']['id']} ({out['job']['label']}); it carries on with the change.")
        return 0
    return _cli_not_done(out)


def _cli_news(a, thread: str) -> int:
    text = _cli_text(a)
    out = _call("/jobs/news", id=a.id, text=text)
    if out.get("ok"):
        print("Passed on. Carry on with the job.")
        return 0
    return _cli_not_done(out)


def _cli_done(a, thread: str) -> int:
    text = _cli_text(a)
    out = _call("/jobs/done", id=a.id, text=text, failed="1" if a.cmd == "failed" else None)
    if out.get("ok"):
        print(f"Recorded {out['job']['id']} as {out['job']['status']}; it will be said from the job list.")
        return 0
    return _cli_not_done(out)


_CLI = {"start": _cli_start, "pickup": _cli_pickup, "resume": _cli_resume, "list": _cli_list, "stop": _cli_stop,
        "change": _cli_change, "news": _cli_news, "done": _cli_done, "failed": _cli_done}


def cli(argv: list) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="JobService.py", description="Sunday's background jobs.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="start a job; prints its id")
    s.add_argument("--where", choices=["pi", "mac"], default="pi")
    s.add_argument("--folder", default="")
    s.add_argument("--label", default="", help="a few words for it, read well after 'running:'")
    s.add_argument("task", nargs="+")
    sub.add_parser("list", help="what is running, waiting and recently finished")
    sub.add_parser("pickup", help="pick back up what was cut off, start what waits, say again what didn't reach him")
    r = sub.add_parser("resume", help="pick a job that failed or was stopped back up where it stopped")
    r.add_argument("id", nargs="?", default="latest")
    r.add_argument("text", nargs="*")
    for name in ("stop", "change", "news", "done", "failed"):
        c = sub.add_parser(name)
        c.add_argument("id")
        if name != "stop":
            c.add_argument("text", nargs="*")
    a = p.parse_args(argv)
    return _CLI[a.cmd](a, os.environ.get("SUNDAY_THREAD", ""))
