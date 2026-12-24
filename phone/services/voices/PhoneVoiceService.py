"""The voice server as the phone uses it: its key, its voice, its own answers and its conversation."""
import json

from utils.cars.CarUtility import VOICE_DATA, log, voice_request

PHONE_KEY = VOICE_DATA / "phone_key"


def phone_key():
    try:
        return PHONE_KEY.read_text().strip()
    except OSError:
        return ""


def speak(text, rate=None):
    """text as the WAV the phone plays, in the voice the voice server answers in."""
    q = {"text": text, **({"rate": rate} if rate else {})}
    return voice_request("/speak", q, timeout=40, key=phone_key())


def voice_phone(heard):
    """The voice server's own /phone answer: its WAV, unchanged."""
    return voice_request("/phone", {"text": heard}, timeout=80, key=phone_key())


def voice_text(heard):
    """The voice server's own /phone answer as text (/phone/text), to speak a piece at a time."""
    return json.loads(voice_request("/phone/text", {"text": heard}, timeout=80, key=phone_key()).decode()).get("said", "")


def noted(heard, said):
    """Return `said` after logging the exchange to the voice server (/phone/note), so its next answer
    knows this question was asked."""
    if heard and said:
        try:
            voice_request("/phone/note", {"heard": heard, "said": said}, timeout=5, key=phone_key())
        except OSError as e:
            log("exchange not kept in the conversation: %s" % e)
    return said
