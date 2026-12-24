"""The LaunchAgent that runs the live push every minute: written and loaded, removed, and how it is doing."""
import os
import plistlib
import re
import subprocess
import sys
import time
from pathlib import Path

from constants.live.LiveConstants import HOME, LABEL, SYSTEM_PYTHON
from services.live.LivePushService import last_run
from services.live.PiLinkService import PI, remote_path

PLIST = HOME / "Library" / "LaunchAgents" / (LABEL + ".plist")
LOG = HOME / "Library" / "Logs" / "sunday-live.log"
EVERY = 60


def plist(script, dest=None) -> dict:
    args = [SYSTEM_PYTHON if Path(SYSTEM_PYTHON).exists() else sys.executable, str(script), "push"]
    if dest:
        args += ["--dest", dest]
    return {"Label": LABEL, "ProgramArguments": args, "StartInterval": EVERY, "RunAtLoad": True,
            "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
            "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
            # The shared connection to the Pi is the whole point of to_pi(), and it is an ssh master
            # this run leaves behind for the next one. launchd kills a job's whole process group
            # when the job exits, master and all, so without this the socket is gone by the next
            # minute and every run dials the proxy again. Nothing else outlives a run here, so
            # abandoning the group leaves exactly that one process.
            "AbandonProcessGroup": True,
            # A run is a second or two; anything near this is ssh stuck, not work.
            "ExitTimeOut": 30}


def _launchctl(*args):
    return subprocess.run(["/bin/launchctl"] + list(args), capture_output=True, text=True)


def install(script, dest=None) -> int:
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(plist(script, dest)))
    domain = "gui/%d" % os.getuid()
    _launchctl("bootout", "%s/%s" % (domain, LABEL))   # a copy already loaded is replaced
    p = _launchctl("bootstrap", domain, str(PLIST))
    if p.returncode != 0:
        print("couldn't load %s: %s" % (PLIST, p.stderr.strip()), file=sys.stderr)
        return 1
    print("installed %s: every %d s, pushing to %s:%s; log %s" % (PLIST, EVERY, PI, remote_path(dest), LOG))
    return 0


def uninstall() -> int:
    _launchctl("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
    try:
        PLIST.unlink()
    except FileNotFoundError:
        pass
    print("removed %s" % PLIST)
    return 0


def status() -> int:
    p = _launchctl("print", "gui/%d/%s" % (os.getuid(), LABEL))
    if p.returncode != 0:
        print("%s is not loaded" % LABEL)
    else:
        # The first of each: launchctl repeats "state" for the job's sub-parts.
        keep = {}
        for k, v in re.findall(r"^\s*(state|runs|last exit code|run interval) = (.+)$", p.stdout, re.M):
            keep.setdefault(k, v)
        args = re.search(r"arguments = \{(.*?)\}", p.stdout, re.S)
        print("%s is loaded: %s" % (LABEL, ", ".join("%s %s" % kv for kv in keep.items())))
        if args:
            print("runs: " + " ".join(args.group(1).split()))
    last = last_run()
    if last:
        print("last run %s: %s in %.2f s via %s, %s events, %s unread, to %s%s" % (
            time.strftime("%H:%M:%S", time.localtime(last["at"])), "pushed" if last["ok"] else last.get("error"),
            last.get("took") or 0, last.get("via"), last.get("events"), last.get("unread"), last.get("dest"),
            ("; store errors: %s" % last["store_errors"]) if last.get("store_errors") else ""))
    return 0
