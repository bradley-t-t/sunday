"""A Mac wake word wake is answered only if its name was heard. Real Mac wakes, replayed through
a Mac ear's session as the Mac sends them: the wake, then once it is told to go ahead the wake
word and what it heard after, in real time, until the brain closes the mic.

Words that never hold its name chime nothing and are never answered, however loud the word
that woke it and however quiet the moment after (a loud "Sit." or "Huh?" then a pause is not its
name said alone). "Sunday" and a question is answered, with its name in the wake word or only in
what he went on to say. The judge is stubbed out (every word reads as said to Sunday), so only
the name decides. Run from the voice-assistant directory:

    VOICE_DATA=/tmp/mac-wake-test venv/bin/python selftest_mac_wake.py
"""
import asyncio, base64, json, sys, time, pathlib
import numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voice_server as V
from talk import pcm16 as pcm

CLIPS = pathlib.Path(__file__).resolve().parent / "fixtures" / "mac-wakes"
WAKE_WORD_S = 1.5        # each clip: the wake word as the Mac sends it, then what the brain kept after the mic opened
LEAD_S = 0.8             # the Mac sends this much from before the wake fired at the head of the stream
# (clip, the wake word's probability and level as the Mac reported them, answered?)
CASES = [
    ("sit-good-girl.wav", 0.681, -21.6, False),          # the dog told to sit
    ("huh-nice-booty.wav", 0.72, -18.8, False),
    ("huh-no-i-didnt.wav", 0.723, -13.9, False),
    ("hello.wav", 0.625, -17.0, False),
    ("sunday-what-time.wav", 0.69, -16.4, True),         # its name in the wake word
    ("sunday-square-root.wav", 0.605, -15.8, True),
    ("yeah-sunday-what-time.wav", 0.641, -33.4, True),   # the wake word read as "Yeah."
]

answered: list = []


class Answered(Exception):
    pass


def stop_at_answer(spk):
    """Reached only once a turn is to be answered: stop it there, before any model is asked."""
    answered.append(True)
    raise Answered


def quiet_answered(loop, context):
    """A turn stopped at its answer is the outcome being tested, not an error."""
    if not isinstance(context.get("exception"), Answered):
        loop.default_exception_handler(context)


async def said_to_sunday(heard, idle=False):
    return True


V.followed_up = stop_at_answer
V.directed = said_to_sunday


class FakeMac:
    """The Mac ear's connection: hello and a wake, and once the brain says go, the wake word
    and what it heard, 20 ms at a time, then the room's quiet until the brain closes the mic."""

    def __init__(self, audio: np.ndarray, prob: float, level: float):
        wake = audio[: int(WAKE_WORD_S * V.RATE)]
        # The brain keeps what it heard from MIC_SETTLE on: put back the head it skipped, the
        # same moment as that much of the wake word, LEAD_S before it fired.
        head = wake[int((WAKE_WORD_S - LEAD_S) * V.RATE):][: V.MIC_SETTLE]
        self.wake, self.after = wake, np.concatenate([head, audio[int(WAKE_WORD_S * V.RATE):]])
        self.state = V.State.OPEN
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list = []
        self.listening = False
        for m in ({"type": "hello", "device": "mac", "role": "ear", "away": False, "idle": 0},
                  {"type": "wake", "word": True, "sure": False, "prob": prob, "level": level,
                   "floor": -50.0, "lead": LEAD_S}):
            self.inbox.put_nowait(json.dumps(m))

    async def send(self, m):
        if not isinstance(m, str):
            return
        d = json.loads(m)
        self.sent.append(d.get("type"))
        if d.get("type") == "go":
            self.listening = True
            asyncio.get_running_loop().create_task(self.stream())
        elif d.get("type") in ("stop_listening", "standdown", "idle"):
            self.listening = False

    async def stream(self):
        self.inbox.put_nowait(json.dumps({"type": "preroll", "pcm": base64.b64encode(pcm(self.wake)).decode()}))
        step = int(0.02 * V.RATE)
        quiet = np.zeros(step, np.float32)
        t0, i = time.monotonic(), 0
        while self.listening and i * 0.02 < 30:
            piece = self.after[i * step:(i + 1) * step]
            self.inbox.put_nowait(pcm(piece if len(piece) == step else quiet))
            i += 1
            await asyncio.sleep(max(0.0, t0 + i * 0.02 - time.monotonic()))

    def __aiter__(self):
        return self

    async def __anext__(self):
        m = await self.inbox.get()
        if m is None:
            raise StopAsyncIteration
        return m


async def replay(name: str, prob: float, level: float) -> tuple:
    """(answered, chimed): whether the turn got as far as an answer, and whether the Mac was
    told to chime."""
    audio = V.nonspeech._read_wav(CLIPS / name)
    ws = FakeMac(audio, prob, level)
    session = V.CubeSession(ws)
    V.cubes.clear()
    V.cubes.add(session)
    answered.clear()
    run = asyncio.create_task(session.run())
    t0 = time.monotonic()
    while time.monotonic() - t0 < 45:
        await asyncio.sleep(0.2)
        if "go" in ws.sent and session.vad is None and not session.turns:
            break
    ws.inbox.put_nowait(None)
    await run
    V.cubes.discard(session)
    return bool(answered), "speech" in ws.sent


async def main():
    asyncio.get_running_loop().set_exception_handler(quiet_answered)
    fails = 0
    for name, prob, level, want in CASES:
        got, chimed = await replay(name, prob, level)
        ok = got == want and chimed == want
        fails += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {'answered' if got else 'not answered'}, "
              f"{'chimed' if chimed else 'no chime'} (wanted {'both' if want else 'neither'})")
    print("FAILURES:", fails)
    return fails


sys.exit(asyncio.run(main()))
