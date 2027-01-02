"""Asks again for a start the truck refused for a reason that passes, while nothing about the run has changed."""
import time

from services.files.CarFileService import log
from utils.trucks.TruckRefusalUtility import refusal_passes

MORE_TRIES = 2
GAP_S = 60
WINDOW_S = 6 * 60       # no start is sent again this long after the run was asked for


def _held(asked, truck, decide) -> str:
    """Why the start isn't sent again, or "" when the truck is where it was, off and locked as far as anyone knows."""
    seen = truck("parked", 30, tries=1)
    if seen.get("lat") is None:
        return "Ram's service can't say where the truck is now."
    if seen.get("running"):
        return "The truck is running now."
    if seen.get("locked") is False:
        return "The truck has been unlocked."
    decided = decide(seen)
    if not decided["go"]:
        return decided["why"]
    return "Too long has passed since the run began." if time.time() - asked > WINDOW_S else ""


def start_again(start, asked, truck, confirm_s, decide) -> dict:
    """The start's last answer: the one given, or that of a later try. truck(action, confirm_s, tries) sends one
    command, and decide(where it is parked) is the run's own plan made again."""
    for _ in range(MORE_TRIES):
        if start.get("ok") or not refusal_passes(start.get("reason")):
            break
        time.sleep(GAP_S)
        held = _held(asked, truck, decide)
        if held:
            log("routine: start not asked again: %s" % held)
            break
        start = truck("start", confirm_s, tries=1)
    return start
