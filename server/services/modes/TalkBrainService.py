"""What every talk brain is built on: its tools and instructions, the speech it streams, and one WebSocket
held open with a hold-off after a failure. GrokBrainService.py and ElevenBrainService.py are the brains."""

import asyncio
import contextlib
import json
import re
import time

import numpy as np

from utils.files.FileUtility import prompt_text

try:
    import soxr
except ImportError:          # only the talk brains' audio needs it; the CLI runs without it
    soxr = None

TALK_IDLE = 180.0            # a conversation quiet this long is over
FIRST_SOUND = 6.0            # nothing from the brain by then: Sunday answers
NEXT_SOUND = 25.0            # after a tool, the brain's next answer
OUT_RATE = 48000             # the cube's speaker
IN_RATE = 16000              # what the ears send
BRAIN_RATE = 24000           # what the talk brains speak at

# A refusal for money (no credit left, a spending limit, an unpaid plan) is not tried again for
# BILLING_HOLD seconds; anything else for a minute or a few.
BILLING = re.compile(r"credit|spending limit|past.?due|payment|quota|insufficient|subscription", re.I)
BILLING_HOLD = 600.0

INSTRUCTIONS = prompt_text("talk_prompt.txt")

TOOLS = [
    {"name": "sunday",
     "description": ("Hand a request to the worker behind you, which can look anything up, reach his calendar, mail, "
                     "truck, sites, files and computers, do things for him, and start, change or stop his background "
                     "work. It answers in words for you to say. Use it for anything you can't answer from the live "
                     "picture or the conversation."),
     "parameters": {"type": "object",
                    "properties": {"request": {"type": "string",
                                               "description": "His request, in his own words, with anything from the "
                                                              "conversation it needs to stand on its own."}},
                    "required": ["request"]}},
    {"name": "end_conversation",
     "description": "He is done talking: he said goodbye, that's all, or thanks, that's it.",
     "parameters": {"type": "object", "properties": {}}},
]


def instructions(render, where: str, live: str, recent: str) -> str:
    return render(INSTRUCTIONS).replace("{where}", where).replace("{live}", live.strip() or "(nothing read)") \
        .replace("{recent}", recent.strip() or "(nothing yet)")


class Said(str):
    """One stretch of the talk brain's speech, queued in place of a sentence: speak() plays its audio
    as it streams, and its words go to the record and the events."""

    def __new__(cls):
        s = super().__new__(cls, "…")
        s.q = asyncio.Queue()
        s.text = ""
        s.played = 0           # bytes of 48 kHz audio sent to the speaker
        s.closed = False
        return s

    def feed(self, pcm: bytes):
        if pcm and not self.closed:
            self.q.put_nowait(pcm)

    def close(self):
        if not self.closed:
            self.closed = True
            self.q.put_nowait(b"")

    async def audio(self):
        """48 kHz s16le as it comes. The first 0.3 s is gathered before any of it goes, so the
        cube never runs dry on the second chunk."""
        pending, flowing = b"", False
        while True:
            pcm = await self.q.get()
            if not pcm:
                break
            pending += pcm
            if not flowing and len(pending) < OUT_RATE * 2 * 3 // 10:
                continue
            flowing = True
            yield pending
            pending = b""
        if pending:
            yield pending


class Unavailable(Exception):
    """The talk brain can't be had for this turn; nothing of it was said."""


class _Up:
    """24 kHz s16le from a talk brain to 48 kHz s16le for the cube, as it streams."""

    def __init__(self, rate: int = BRAIN_RATE, gain: float = 1.0):
        self.rs = soxr.ResampleStream(rate, OUT_RATE, 1, dtype="float32")
        self.carry = b""
        self.gain = gain

    def __call__(self, raw: bytes, last: bool = False) -> bytes:
        raw = self.carry + raw
        cut = len(raw) // 2 * 2
        raw, self.carry = raw[:cut], raw[cut:]
        x = pcm_float(raw) * self.gain
        out = self.rs.resample_chunk(x, last=last)
        return (np.clip(out, -1, 1) * 32767).astype("<i2").tobytes()

    def end(self) -> list:
        """What ends a stretch of speech: the resampler's tail, if any, then ("end",)."""
        tail = self(b"", last=True)
        return ([("audio", tail)] if tail else []) + [("end",)]


def pcm16(samples: np.ndarray) -> bytes:
    """What the ears heard (float32, 16 kHz) as 16 kHz s16le."""
    return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()


def pcm_float(raw: bytes) -> np.ndarray:
    """s16le bytes as float32 samples, -1 to 1."""
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768


class _Brain:
    """What Grok and Eleven share: one WebSocket at a time, its events read into a queue, and a
    hold-off after a failure."""

    name = ""
    label = ""            # for the log
    hold = 60.0           # seconds a failure holds it off, unless it is about money (BILLING_HOLD)

    def __init__(self, log, gain: float):
        self.log = log
        self.gain = gain
        self.ws = None
        self.reader = None
        self.events: asyncio.Queue | None = None
        self.last_used = 0.0
        self.failed_until = 0.0
        self.why = "not checked yet"
        # Asked off the spoken path before a turn uses it: until its account first answers, and after a
        # failure about money, which no spoken turn can fix.
        self.recheck = True
        self.probing = None       # that check, while it runs
        self.lock = asyncio.Lock()
        self.linking = asyncio.Lock()    # one link is opened at a time

    def unavailable(self) -> str:
        if time.time() < self.failed_until:
            return f"{self.why} (trying again in {int(self.failed_until - time.time())} s)"
        if self.recheck and self._probe():
            return f"{self.why} (checking in the background)"
        return ""

    def _fail(self, why: str, hold: float | None = None):
        self.why = why
        self.recheck = bool(BILLING.search(why))
        self.failed_until = time.time() + (BILLING_HOLD if self.recheck else
                                           self.hold if hold is None else hold)
        self.log.warning("%s: %s", self.label, why)

    def _account_check(self):
        """A coroutine that raises Unavailable while the account refuses, or None to find out in a turn."""
        return None

    def _probe(self) -> bool:
        """True while the account is checked off the spoken path; the brain comes back on its own once a
        check passes, and a turn never waits on the account's answer."""
        if self.probing is not None and not self.probing.done():
            return True
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        probe = self._account_check()
        if probe is None:
            return False

        async def run():
            try:
                await probe
            except Unavailable as e:
                self._fail(str(e))
                return
            except Exception as e:
                self._fail(f"{self.why} (check failed: {type(e).__name__})"[:400])
                return
            self.recheck, self.why, self.failed_until = False, "", 0.0
            self.log.info("%s: the account answers", self.label)

        self.probing = loop.create_task(run())
        return True

    def is_open(self) -> bool:
        return self.ws is not None and self.reader is not None and not self.reader.done()

    def _listen(self):
        self.events = asyncio.Queue()
        self.reader = asyncio.get_running_loop().create_task(self._read(self.ws, self.events))

    async def _read(self, ws, events: asyncio.Queue):
        try:
            async for msg in ws:
                try:
                    ev = await self._event(ws, msg)
                except (ValueError, TypeError):
                    continue
                if ev is not None:
                    events.put_nowait(ev)
        except Exception as e:
            import websockets
            if isinstance(e, websockets.ConnectionClosed):
                self.log.info("%s: link closed: %s", self.label, type(e).__name__)
            else:
                self.log.warning("%s: reading the link failed", self.label, exc_info=True)
        finally:
            events.put_nowait({"type": "_closed"})

    async def _event(self, ws, msg):
        """One message from the link as an event for the queue, or None to pass over it."""
        return json.loads(msg)

    async def close(self, why: str = ""):
        ws, self.ws, reader, self.reader = self.ws, None, self.reader, None
        if ws is not None:
            self.log.info("%s: closing (%s)", self.label, why or "done")
            with contextlib.suppress(Exception):
                await ws.close()
        if reader is not None:
            reader.cancel()

    async def _ready(self, timeout: float, *args):
        """Connected (connect(*args)) with nothing stale queued, or Unavailable."""
        try:
            async with asyncio.timeout(timeout):
                await self.connect(*args)
        except TimeoutError:
            self._fail(f"no connection in {timeout:g} s", 60)
            raise Unavailable(self.why) from None
        except Unavailable as e:
            self._fail(str(e))
            raise
        while not self.events.empty():
            if self.events.get_nowait().get("type") == "_closed":
                raise Unavailable("the link had closed")
        self.last_used = time.time()
