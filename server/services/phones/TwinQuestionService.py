"""One question heard on the phone and a house speaker at once, answered once."""

import re
import time

from constants.voices.VoiceConfig import log
from services.outputs.SpeechOutService import speech_log

# The same words heard on the phone and a house speaker within TWIN_S seconds are one question,
# answered on the house speaker; the phone's copy stops (twin_claim) or never starts (twin_of).
TWIN_S = 12.0
twins: dict = {}            # qid -> {"words", "at", "source", "device", "work", "house"}
WAKE_WORDS = re.compile(r"^(?:(?:hey|okay|ok|yo)\s+)?sunday\b[\s,.!]*", re.I)


def twin_words(heard: str) -> str:
    """The words of a question, without its name in front, as two devices would both write them."""
    return " ".join(re.findall(r"[a-z0-9']+", WAKE_WORDS.sub("", (heard or "").strip()).lower()))


def twin_same(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    import difflib
    return min(len(a), len(b)) >= 12 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.88


def twin_of(heard: str, source: str) -> dict | None:
    """The other source's copy of these words from the last TWIN_S seconds, if there is one."""
    now, words = time.time(), twin_words(heard)
    for qid, t in list(twins.items()):
        if now - t["at"] > TWIN_S:
            twins.pop(qid, None)
        elif t["source"] != source and twin_same(t["words"], words):
            return t
    return None


def twin_note(qid: str, heard: str, source: str, device: str = "", work=None) -> dict:
    entry = {"words": twin_words(heard), "at": time.time(), "source": source, "device": device, "work": work,
             "house": False, "qid": qid}
    twins[qid] = entry
    return entry


def twin_logged(qid: str, heard: str, twin: dict, what: str):
    log.info("twin: %r heard on %s and %s %.1f s apart: %s", heard[:80], twin.get("device") or twin["source"],
             "the phone" if twin["source"] != "phone" else "a house speaker", time.time() - twin["at"], what)
    speech_log({"kind": "twin", "at": time.time(), "qid": qid, "twin": twin.get("qid"), "heard": heard, "what": what})


def twin_claim(qid: str, heard: str, device: str):
    """A house speaker is answering these words: a phone copy still being worked on stops, and the phone
    stays quiet (phone_answer). A phone copy already answered is left as it is."""
    twin = twin_of(heard, "voice")
    twin_note(qid, heard, "voice", device)
    if twin is None or twin["source"] != "phone":
        return
    work = twin.get("work")
    if work is not None and not work.done():
        twin["house"] = True
        work.cancel()
        twin_logged(qid, heard, twin, f"answered on the {device}; the phone's copy stopped")
