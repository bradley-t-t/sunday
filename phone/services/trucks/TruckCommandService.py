"""One truck command, run as TruckService.py in a process of its own."""
import json
import subprocess

from constants.cars.CarConfig import TRUCK
from services.files.CarFileService import log


def ask_truck(action, timeout, env=None):
    """TruckService.py's JSON answer to one action, or None when it gave none in time."""
    try:
        p = subprocess.run(TRUCK + [action], capture_output=True, text=True, timeout=timeout, env=env)
        if p.stderr.strip():
            log("TruckService.py %s: %s" % (action, p.stderr.strip()))
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None
