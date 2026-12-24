"""Runs a command on the Pi or, over SSH, on the house's other computers for the device check, and keeps its log."""
import datetime as dt
import json
import subprocess
from pathlib import Path

HOME = Path.home()
DIR = HOME / "sunday-device-check"
LOG = HOME / "routine-logs" / "sunday-device-check.log"
WIN = "trentons-desktop"
MAC = "trenton-mac"
MINI = "trenton-mini"
OFFLINE = "offline (asleep or off), nothing to check"
SSH = ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes"]


def now():
    return dt.datetime.now().astimezone()


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(f"{now().isoformat(timespec='seconds')} {msg}\n")


def run(cmd, timeout=60, inp=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=inp)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timed out"


def last_json(out):
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return None
