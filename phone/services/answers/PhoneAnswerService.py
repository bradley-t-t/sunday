"""The answer to what the speaker said on the phone: a truck command run here, a call's words left alone,
anything else asked of the voice server."""
import re
import time

from services.voices.PhoneVoiceService import noted, speak, voice_phone, voice_text
from constants.cars.CarConfig import STATE
from services.files.CarFileService import log, read_json, write_json
from services.trucks.TruckCommandService import ask_truck
from utils.trucks.TruckIntentUtility import truck_intent

NO_ANSWER = "Sorry, I couldn't get you an answer just now."
NO_TRUCK = "I couldn't reach the truck."

# The shortcut can pick up the speaker's side of a phone call. Such a line is answered here at once, without
# the voice server, and its timed line is marked " (overheard)" so the answer-speed measure skips it.
OVERHEARD = "You're on a call, so I'll stay out of it."
CALL_GREETING = re.compile(r"\bhow (?:can|may) (?:i|we) help(?: you)?\b|\bthank you for calling\b|\byou'?ve reached\b",
                           re.I)
SAID_TO_OTHERS = {"sir", "ma'am", "maam"}
ACKS = {"okay", "ok", "k", "alright", "right", "cool", "thanks", "thank", "you", "got", "it", "sure", "yeah",
        "yep", "yes", "no", "nope", "nah", "fine", "good", "great", "perfect", "awesome", "nice", "uh", "um", "huh",
        "mm", "mhm", "hmm", "oh", "so", "well", "and"}
ASKED_WITHIN_S = 120    # a bare "yes" this soon after Sunday asked something is an answer to it


def overheard(heard):
    """Why `heard` was said to someone else and is no question for Sunday, or ''."""
    words = re.findall(r"[a-z0-9']+", heard.lower())
    if not words or "sunday" in words:
        return ""
    if CALL_GREETING.search(heard):
        return "a call greeting"
    if SAID_TO_OTHERS & set(words):
        return "said to someone else"
    if len(words) <= 3 and all(w in ACKS for w in words):
        last = read_json(STATE / "last-answer.json") or {}
        asked = (last.get("said") or "").rstrip().endswith("?") and time.time() - float(last.get("at") or 0) <= ASKED_WITHIN_S
        if not asked:
            return "an acknowledgement with nothing asked"
    return ""


def run_truck(action):
    """What TruckService.py says of one action."""
    out = ask_truck(action, 55) or {"ok": False}
    log("truck %s -> ok=%s %s" % (action, out.get("ok"), out.get("error", "")))
    return out.get("say") or NO_TRUCK


def answer(heard):
    """(how, WAV) for what the speaker said."""
    if not re.search(r"\w", heard):
        return "silence", speak("")
    action = truck_intent(heard)
    if action:
        return "truck:" + action, speak(noted(heard, run_truck(action)))
    why = overheard(heard)
    if why:
        log("phone %r is %s: not asked of Sunday" % (heard[:80], why))
        return "overheard", speak(OVERHEARD)
    try:
        return "claude", voice_phone(heard)
    except OSError as e:
        log("voice server /phone failed: %s" % e)
    return "failed", speak(NO_ANSWER)


def answer_text(heard):
    """(how, the words to say) for what the speaker said: answer()'s path, as text."""
    if not re.search(r"\w", heard):
        return "silence", ""
    action = truck_intent(heard)
    if action:
        return "truck:" + action, noted(heard, run_truck(action))
    why = overheard(heard)
    if why:
        log("phone %r is %s: not asked of Sunday" % (heard[:80], why))
        return "overheard", OVERHEARD
    try:
        return "claude", voice_text(heard) or NO_ANSWER
    except (OSError, ValueError) as e:
        log("voice server /phone/text failed: %s" % e)
    return "failed", NO_ANSWER


def remember_answer(heard, said, how):
    """The last answer's words, for the phone's widgets (/car/status)."""
    try:
        write_json(STATE / "last-answer.json", {"heard": heard, "said": said, "how": how, "at": time.time()})
    except OSError:
        pass
