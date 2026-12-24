"""Sunday's follow-ups for the phone, from the file the voice server keeps them in."""
import time

from constants.cars.CarConfig import VOICE_DATA
from services.files.CarFileService import read_json

FOLLOWUPS = VOICE_DATA / "followups.json"      # the voice server's FollowUpService.py writes it
FOLLOWUP_WAIT_S = 25    # the longest /followups holds a request open waiting for a new one


def followups_after(after, wait=0.0):
    """(the follow-ups newer than `after`, the newest n), waiting up to `wait` seconds for one."""
    end = time.time() + min(max(wait, 0.0), FOLLOWUP_WAIT_S)
    while True:
        items = read_json(FOLLOWUPS).get("items") or []
        newer = [i for i in items if isinstance(i, dict) and int(i.get("n", 0)) > after]
        latest = int(items[-1].get("n", 0)) if items else 0
        if newer or time.time() >= end:
            return newer, latest
        time.sleep(0.5)


def followup_text(n):
    for i in read_json(FOLLOWUPS).get("items") or []:
        if isinstance(i, dict) and int(i.get("n", 0)) == n:
            return i.get("text") or ""
    return ""
