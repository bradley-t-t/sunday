"""The voice server as the phone uses it: its key, its voice, its own answers and its conversation."""
import json
import urllib.parse
import urllib.request

from constants.cars.CarConfig import VOICE, VOICE_DATA
from services.files.CarFileService import log

PHONE_KEY = VOICE_DATA / "phone_key"


def voice_request(path, q=None, *, timeout, key=None):
    """The body (bytes) of the voice server's answer to path, asked with the fields in q. key goes
    in X-Sunday-Key, even when empty; None sends no such header. Raises as urlopen does."""
    req = urllib.request.Request(VOICE + path + ("?" + urllib.parse.urlencode(q) if q is not None else ""),
                                 headers={} if key is None else {"X-Sunday-Key": key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def voice_json(path, q=None, *, timeout, key=None):
    """voice_request's answer read as JSON, {} when it is empty. Raises ValueError when it isn't JSON."""
    return json.loads(voice_request(path, q, timeout=timeout, key=key).decode() or "{}")


def voice_words(pcm, *, timeout, key):
    """The words in a clip (16 kHz mono s16le), from the voice server's recognizer. It takes sound only over
    a websocket. Raises OSError when it can't be reached or refuses, ValueError when it can't use the clip."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect
    try:
        with connect(VOICE.replace("http", "ws", 1) + "/dictate", additional_headers={"X-Sunday-Key": key},
                     open_timeout=10) as ws:
            ws.send(pcm)
            answer = json.loads(ws.recv(timeout=timeout))
    except WebSocketException as e:
        raise ConnectionError(type(e).__name__) from e
    if "text" not in answer:
        raise ValueError(answer.get("error"))
    return answer["text"]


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
