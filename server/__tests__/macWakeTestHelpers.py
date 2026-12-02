"""What the tests that replay real Mac wakes share: the clips, a stand-in for the Mac ear's
connection, and the replay itself. Not a test: importing it runs and replaces nothing."""
import asyncio
import base64
import json
import pathlib
import time

import numpy as np

import voice_server as V
from services.talk_modes.TalkModeService import pcm16 as pcm

CLIPS = pathlib.Path(__file__).resolve().parent / "fixtures" / "mac_wakes"
WAKE_WORD_S = 1.5        # each clip: the wake word as the Mac sends it, then what the brain kept after the mic opened
LEAD_S = 0.8             # the Mac sends this much from before the wake fired at the head of the stream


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
        self.session = None      # set by replay
        self.t0 = None           # when the stream began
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
        self.t0, i = time.monotonic(), 0
        while self.listening and i * 0.02 < 30:
            piece = self.after[i * step:(i + 1) * step]
            self.inbox.put_nowait(pcm(piece if len(piece) == step else quiet))
            i += 1
            await asyncio.sleep(max(0.0, self.t0 + i * 0.02 - time.monotonic()))

    def done(self) -> bool:
        """Told to go ahead, and the turn it led to is over."""
        return "go" in self.sent and self.session.vad is None and not self.session.turns

    def __aiter__(self):
        return self

    async def __anext__(self):
        m = await self.inbox.get()
        if m is None:
            raise StopAsyncIteration
        return m


async def replay(mac, name: str, prob: float, level: float, poll: float) -> tuple:
    """One clip through a Mac ear's session, until it is done or 45 seconds pass, looked at every
    `poll` seconds: (the connection, its session's running task). `mac` is FakeMac or a subclass.
    The caller ends the session: None in its inbox, then the task, then out of V.cubes."""
    audio = V.nonspeech._read_wav(CLIPS / name)
    ws = mac(audio, prob, level)
    session = ws.session = V.CubeSession(ws)
    V.cubes.clear()
    V.cubes.add(session)
    run = asyncio.create_task(session.run())
    t0 = time.monotonic()
    while time.monotonic() - t0 < 45:
        await asyncio.sleep(poll)
        if ws.done():
            break
    return ws, run
