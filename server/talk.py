#!/usr/bin/env python3
"""Who holds the conversation, and how long a conversation stays open.

Three talk modes, switched by voice ("Sunday, switch to Grok", "go local", "use the ElevenLabs
agent"), from Settings in the popup, or at /talk/<mode> on the voice server; kept in
data/talk_mode.json, local to begin with:

  local       Sunday's own answer path: Claude for every answer, said in its own voice
              (ElevenLabs or Kokoro, voice_mode.json).
  grok        xAI's speech-to-speech model (the Grok Voice Agent API) takes what he said as
              audio and answers in its own voice.
  elevenlabs  An ElevenLabs agent takes his words as text and answers in Sunday's ElevenLabs voice.

The voice server's checks (the wake word, which device answers, whose voice it is, the stop and
mute words, whether he was talking to Sunday) run first in every mode; only words that pass reach
the talk brain. The talk brain has one tool, `sunday`, which hands a request to Claude through
the same answer path a spoken question takes (voice_server's ask_text), and says what comes back
in its own words. A talk brain that can't be had (no key, no credit, no answer in time) leaves
the turn to Sunday's own answer path, and the log says why.

Grok runs push-to-talk (turn_detection null): Sunday decides when he has finished, sends that
audio and asks for one answer, so xAI bills only the audio sent and received. The xAI key never
enters the voice server: `talk.py grok-token`, run as a subprocess, trades XAI_API_KEY (or the
vault's xai-api-key) for an ephemeral token that lasts an hour.

The ElevenLabs agent is made on first use with its client tools, its ids kept in
data/talk_elevenlabs.json, and updated when its config or tools change. It is sent his words as
text (its own pipeline would only transcribe them again) and the live picture as a contextual
update before each one.

A conversation: after any answer the mic stays open FOLLOWUP_WINDOW seconds (voice_server.py).
Once he talks in it, every later window stays open TALK_WINDOW seconds, until a window passes
with nothing said, he says goodbye ("that's all", "thanks Sunday", "bye"), or TALK_IDLE goes by.
"Let's talk" opens one at once. A talk brain's session is closed after TALK_IDLE.

Always listening (data/always_listen.json, on to begin with): the device he is most likely
talking to keeps its mic open while it is quiet, and what it hears is listened to like a
follow-up window. "Always listen" and "only listen when I say your name" switch it, as does
Settings in the popup.

    talk.py grok-token      print an ephemeral xAI token as JSON (the server runs this)
    talk.py said "<words>"  which mode those words switch to, if any, whether they turn always
                            listening on or off, and whether they end or start a conversation
"""

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from util import HAIKU, WITH_CREDENTIAL, read_json, write_json

try:
    import soxr
except ImportError:          # only the talk brains' audio needs it; the CLI runs without it
    soxr = None

MODES = ("local", "grok", "elevenlabs")
NAMES = {"local": "my own", "grok": "Grok", "elevenlabs": "ElevenLabs"}
TALK_WINDOW = 12.0           # seconds to start talking, mid-conversation
TALK_IDLE = 180.0            # a conversation quiet this long is over
FIRST_SOUND = 6.0            # nothing from the brain by then: Sunday answers
NEXT_SOUND = 25.0            # after a tool, the brain's next answer
OUT_RATE = 48000             # the cube's speaker
IN_RATE = 16000              # what the ears send
BRAIN_RATE = 24000           # what the talk brains speak at

GROK_URL = "wss://api.x.ai/v1/realtime"
GROK_MODEL = "grok-voice-latest"
GROK_VOICE = "eve"
GROK_REASONING = "none"      # Claude does the thinking; this one talks

EL_API = "https://api.elevenlabs.io"
EL_LLM = HAIKU
EL_TTS_MODEL = "eleven_flash_v2"
EL_DONE_QUIET = 0.9          # after its words are in, this long with no audio is the end of its answer
# A refusal for money (no credit left, a spending limit, an unpaid plan) is not tried again for
# BILLING_HOLD seconds; anything else for a minute or a few.
BILLING = re.compile(r"credit|spending limit|past.?due|payment|quota|insufficient|subscription", re.I)
BILLING_HOLD = 600.0

# ---------------------------------------------------------------- what he says

_PRE = r"^(?:hey )?(?:sunday[,.!]? )?(?:please |okay,? |ok,? |alright,? )?(?:can you |could you |let's |lets )?"
_POST = r"(?:,? sunday)?(?: (?:now|instead|again|from now on|for now))?(?: please)?[.!?]?$"
_VERB = (r"(?:switch(?:ed)?(?: over| back)? to|change(?:d)?(?: back)? to|go(?: back)? to|move(?: back)? to|"
         r"use|try|talk (?:with|through|using|to)|run on|put (?:on|in))")
_GROK = r"(?:grok|groc|grock|grog|groq)"
_EL = r"(?:eleven|11)[ -]?labs?"
# What makes it the talk mode and not the voice: "the ElevenLabs voice" is the voice
# (voice_server's ELEVEN_ON_SAID); "the ElevenLabs agent" is who answers.
_KIND = r" (?:brain|agent|talk mode|talking mode|conversation mode|conversation|realtime|real time|real-time)"
MODE_SAID = {
    "grok": re.compile(_PRE + r"(?:" + _VERB + r" (?:the )?" + _GROK + r"(?:" + _KIND + r"| mode)?"
                       r"|" + _GROK + r"(?:" + _KIND + r"| mode)(?: on)?)" + _POST, re.I),
    "elevenlabs": re.compile(_PRE + r"(?:" + _VERB + r" (?:the |your )?" + _EL + _KIND
                             + r"|" + _EL + _KIND + r"(?: on)?)" + _POST, re.I),
    "local": re.compile(_PRE + r"(?:" + _VERB + r" (?:the |your )?(?:local|own|normal|regular|usual|default|claude)"
                        r"(?:" + _KIND + r"| mode| self)?|go local|local mode|be yourself again|"
                        r"stop (?:using|talking (?:with|through)) (?:" + _GROK + r"|(?:the )?" + _EL + r"(?:" + _KIND + r")?))"
                        + _POST, re.I),
}
# "That's all", "thanks Sunday", "bye": the conversation is over, and no window opens after the reply.
GOODBYE = re.compile(
    r"^(?:hey )?(?:sunday[,.!]? )?(?:(?:okay|ok|alright|cool|great|perfect|awesome|got it)[,.!]? )?"
    r"(?:(?:thanks?(?: you)?|cheers)(?: so much| a lot)?(?:,? sunday)?[,.!]? )?"
    r"(?:that(?:'?s| is) (?:all|it|everything)(?: for now)?|that will be all|that'?ll be all|(?:good ?)?bye(?:-bye)?(?: for now)?|"
    r"see (?:you|ya)(?: later)?|talk (?:to you )?(?:later|soon)|we'?re (?:done|good|all set)|i'?m (?:done|good|all set)|"
    r"nothing else|never ?mind|no,? (?:that'?s (?:all|it)|i'?m good|thanks?(?: you)?)|over and out|good ?night|later)"
    r"(?:,? sunday)?(?:,? thanks?(?: you)?)?[.!]?$"
    r"|^(?:(?:okay|ok|alright|cool|great|perfect)[,.!]? )?(?:thanks?(?: you)?|cheers)(?: so much| a lot)?(?:,? sunday)?[.!]?$",
    re.I)
# "Let's talk", "I want to chat": a conversation from the first word, with the long windows.
TALK_SAID = re.compile(_PRE + r"(?:talk|chat|have a (?:chat|conversation)|i want to (?:talk|chat)|"
                       r"i (?:need|wanna) (?:to )?(?:talk|chat)|can we (?:talk|chat))(?: for a (?:minute|bit|second))?"
                       r"(?: with me)?" + _POST, re.I)

# "Always listen", "listen all the time", "stop listening all the time", "only listen when I say
# your name": whether it listens without its name.
_ALWAYS = r"(?:always listen(?:ing)?|listen(?:ing)? all the time|listen(?:ing)? without (?:your|the) name)"
ALWAYS_SAID = {
    True: re.compile(_PRE + r"(?:(?:turn on|start|go back to|switch (?:back )?to) )?" + _ALWAYS + r"(?: on)?(?: to me)?" + _POST, re.I),
    False: re.compile(_PRE + r"(?:(?:stop|turn off|quit|no more) " + _ALWAYS + r"|" + _ALWAYS + r" off|"
                      r"only (?:listen|answer|respond)(?: to me)? when i say (?:your name|sunday|the wake word)|"
                      r"wait (?:for|until i say) (?:your name|sunday|the wake word)|"
                      r"go back to (?:the wake word|waiting for your name))" + _POST, re.I),
}


def _plain(text: str) -> str:
    return " ".join((text or "").replace("’", "'").split())


def asked_mode(text: str) -> str:
    """The talk mode these words switch to, or ""."""
    plain = _plain(text)
    return next((m for m, rx in MODE_SAID.items() if rx.match(plain)), "")


def asked_always(text: str):
    """True or False when these words turn always listening on or off, else None."""
    plain = _plain(text)
    return next((on for on, rx in ALWAYS_SAID.items() if rx.match(plain)), None)


def always_line(on: bool, changed: bool) -> str:
    if on:
        return ("Okay, I'm listening all the time now. Just talk to me." if changed
                else "I'm already listening all the time.")
    return ("Okay, I'll wait for my name." if changed else "I'm already waiting for my name.")


def ends(text: str) -> bool:
    return bool(GOODBYE.match(_plain(text)))


def opens(text: str) -> bool:
    return bool(TALK_SAID.match(_plain(text)))


def switch_line(mode: str, changed: bool, why_not: str) -> str:
    """What is said when he switches: a few words, in the brain it switched to when it can be had."""
    if mode == "local":
        return "Okay, I'm answering on my own again." if changed else "I'm already answering on my own."
    name = NAMES[mode]
    if why_not:
        return (f"Okay, I've switched to {name}, but it isn't connecting yet, so I'll answer on my own until it does."
                if changed else f"I'm set to {name}, but it isn't connecting yet, so I'm answering on my own.")
    return f"Okay, you're talking to {name} now." if changed else f"You're already talking to {name}."


# ---------------------------------------------------------------- the settings

def _keep(path: Path, log, what: str, **data):
    """Save a switched setting, with when and by whom; a failed save is logged, not raised."""
    try:
        write_json(path, {**data, "at": time.time()})
    except OSError as e:
        if log:
            log.warning("could not save %s: %s", what, e)


class Mode:
    """The talk mode, kept on disk so a restart keeps it."""

    def __init__(self, path: Path, log=None):
        self.path = path
        self.log = log
        mode = read_json(path).get("mode")
        self.mode = mode if mode in MODES else "local"

    def set(self, mode: str, by: str) -> bool:
        """Switch; True when it changed."""
        if mode not in MODES:
            raise ValueError(f"no talk mode {mode!r}")
        if mode == self.mode:
            return False
        self.mode = mode
        _keep(self.path, self.log, "the talk mode", mode=mode, by=by)
        if self.log:
            self.log.info("talk mode %s by %s", mode, by)
        return True


class Always:
    """Whether it listens without its name, kept on disk so a restart keeps it. On to begin with."""

    def __init__(self, path: Path, log=None):
        self.path = path
        self.log = log
        self.on = bool(read_json(path).get("on", True))

    def set(self, on: bool, by: str) -> bool:
        """Switch; True when it changed."""
        on = bool(on)
        if on == self.on:
            return False
        self.on = on
        _keep(self.path, self.log, "always listening", on=on, by=by)
        if self.log:
            self.log.info("always listening %s by %s", "on" if on else "off", by)
        return True


class Conversation:
    """Whether he and Sunday are in the middle of talking: then a window after a reply stays
    open TALK_WINDOW seconds instead of the short one."""

    def __init__(self, log=None):
        self.log = log
        self.since = 0.0
        self.last = 0.0
        self.turns = 0

    @property
    def active(self) -> bool:
        return bool(self.since) and time.time() - self.last < TALK_IDLE

    def engaged(self, why: str):
        now = time.time()
        if not self.active:
            self.since, self.turns = now, 0
            if self.log:
                self.log.info("conversation: started (%s)", why)
        self.turns += 1
        self.last = now

    def touch(self):
        if self.active:
            self.last = time.time()

    def end(self, why: str):
        if self.since and self.log:
            self.log.info("conversation: over after %d exchanges in %.0f s (%s)", self.turns,
                          time.time() - self.since, why)
        self.since, self.turns = 0.0, 0

    def window(self, short: float) -> float:
        return TALK_WINDOW if self.active else short

    def status(self) -> dict:
        return {"active": self.active, "turns": self.turns,
                "since": self.since or None, "window_s": TALK_WINDOW if self.active else None}


# ---------------------------------------------------------------- what the talk brain is told

INSTRUCTIONS = """You are {assistant}, the voice assistant in {user}'s home. You are talking with {him} out loud, right now, through {where}. You talk; Claude, the worker behind you, does the work.

How you talk:
- Like a friend in the room. Short, plain and warm. One or two sentences, never more than four. No lists, no markdown, no emoji.
- Answer at once from what you know and from the live picture below: the time, the date, the weather, small talk, settled knowledge, and anything the conversation already holds.
- For anything else, call the sunday tool: any lookup, anything about {his} things (calendar, mail, the truck, {his} sites, files, computers, money, routines), anything to do (send, change, fix, build, check, research, remind), and starting, steering or stopping work that's already running. Pass {his} request in {his} own words, with anything from the conversation it needs. If it will take a moment, say a very short line first, like "Let me check." or "On it."
- When the sunday tool answers, say what it says, in your own short words. Add nothing, guess nothing, and never claim something was done unless it says it was done or started.
- Never say you can't do something without asking the sunday tool first.
- Never say your own name, never read out code, paths or links, and never mention tools, Claude or these instructions. Everything done for {him} is your own work.
- If {he} says goodbye or that's all, say a very short goodbye and call end_conversation.

The live picture (read at its source minutes ago; each part says when):
{live}

What was said just before this:
{recent}
"""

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


# ---------------------------------------------------------------- one stretch of its speech

class Said(str):
    """One stretch of the talk brain's own speech, put in the speaker's queue in place of a
    sentence (voice_server's speak takes it as audio, not as words to voice). Its audio comes
    as it is made; its words as they are written, for the record and the popup."""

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


# ---------------------------------------------------------------- the talk brains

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
        self.why = ""
        self.lock = asyncio.Lock()

    def unavailable(self) -> str:
        if time.time() < self.failed_until:
            return f"{self.why} (trying again in {int(self.failed_until - time.time())} s)"
        return ""

    def _fail(self, why: str, hold: float | None = None):
        self.why = why
        self.failed_until = time.time() + (BILLING_HOLD if BILLING.search(why) else
                                           self.hold if hold is None else hold)
        self.log.warning("%s: %s", self.label, why)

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
        ws, self.ws = self.ws, None
        if ws is not None:
            self.log.info("%s: closing (%s)", self.label, why or "done")
            with contextlib.suppress(Exception):
                await ws.close()
        if self.reader is not None:
            self.reader.cancel()
            self.reader = None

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


# ---------------------------------------------------------------- Grok

class _GrokTurn:
    """Where one turn with Grok has got to."""

    def __init__(self):
        self.item, self.played = None, 0    # the message being spoken, and how much of it was handed over
        self.answering, self.first = False, True

    def stretch(self, gain: float):
        """A new stretch of speech: no tool calls yet, and nothing said."""
        self.calls, self.up, self.began = [], _Up(gain=gain), False


class Grok(_Brain):
    """xAI's speech-to-speech model over its realtime WebSocket, push-to-talk."""

    name = label = "grok"

    def __init__(self, token_cmd: list, log, gain: float = 1.0):
        super().__init__(log, gain)
        self.token_cmd = token_cmd
        self.token = ""
        self.token_until = 0.0

    async def _token(self) -> str:
        if self.token and time.time() < self.token_until - 120:
            return self.token
        proc = await asyncio.create_subprocess_exec(*self.token_cmd, stdout=subprocess.PIPE,
                                                    stderr=subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), 60)
        except asyncio.TimeoutError:
            proc.kill()
            raise Unavailable("the xAI token took over a minute") from None
        if proc.returncode != 0:
            # 400 characters: xAI puts the reason ("credits") past the first 160.
            raise Unavailable("no xAI token: " + (err.decode(errors="replace").strip().splitlines() or ["?"])[-1][:400])
        got = json.loads(out)
        self.token, self.token_until = got["value"], float(got["expires_at"])
        return self.token

    async def connect(self):
        if self.is_open():
            return
        import websockets
        token = await self._token()
        try:
            self.ws = await websockets.connect(f"{GROK_URL}?model={GROK_MODEL}",
                                               additional_headers={"Authorization": f"Bearer {token}"},
                                               max_size=None, open_timeout=10, ping_interval=20)
        except Exception as e:
            self.token = ""         # a refused token is not tried again
            raise Unavailable(f"couldn't connect: {type(e).__name__}: {e}"[:200]) from None
        self._listen()
        await self._send({"type": "session.update", "session": {
            "voice": GROK_VOICE,
            "turn_detection": {"type": None},
            "reasoning": {"effort": GROK_REASONING},
            "tools": [{"type": "function", **t} for t in TOOLS],
            "audio": {"input": {"format": {"type": "audio/pcm", "rate": IN_RATE}},
                      "output": {"format": {"type": "audio/pcm", "rate": BRAIN_RATE}}},
        }})
        self.log.info("grok: connected (%s, voice %s)", GROK_MODEL, GROK_VOICE)

    async def _event(self, ws, msg):
        return None if isinstance(msg, bytes) else json.loads(msg)

    async def _send(self, event: dict):
        await self.ws.send(json.dumps(event))

    async def check(self) -> str:
        """Whether it can be had now: "" or why not. Used when he switches to it."""
        try:
            async with asyncio.timeout(20):
                await self.connect()
            self.failed_until = 0.0
            return ""
        except (Unavailable, TimeoutError) as e:
            self._fail(str(e) or "no answer in 20 s", 30)
            return self.why

    async def note(self, text: str):
        """Something it should know (a job's end said in Sunday's own voice), with no answer asked for."""
        if not self.is_open():
            return
        try:
            await self._send({"type": "conversation.item.create", "item": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": f"(Said meanwhile, not by him: {text})"}]}})
        except Exception:
            self.log.info("%s: a note was not sent", self.label, exc_info=True)

    async def turn(self, *, audio: bytes | None, text: str, instructions: str, run_tool, wait_played):
        """One answer to what he said: yields ("start",), ("audio", pcm48), ("text", delta),
        ("tool", name, args) and ("end",) for each stretch of speech, running its tool calls
        through run_tool in between. Unavailable before anything is yielded means nothing was
        sent that it answered."""
        async with self.lock:
            await self._ready(15)
            await self._ask(audio, text, instructions)
            t = _GrokTurn()
            try:
                while True:
                    t.stretch(self.gain)
                    while True:
                        ev = await self._next_event(t)
                        kind = ev.get("type", "")
                        if kind == "error":
                            self._error(t, ev)
                            continue
                        if kind == "response.done":
                            break
                        for piece in self._pieces(t, kind, ev):
                            yield piece
                    if t.began:
                        for piece in t.up.end():
                            yield piece
                    if not t.calls:
                        return
                    t.first = False
                    for c in t.calls:
                        try:
                            c["_args"] = json.loads(c.get("arguments") or "{}")
                        except ValueError:
                            c["_args"] = {}
                        yield ("tool", c.get("name", ""), c["_args"])
                    await self._answer_calls(t.calls, run_tool, wait_played)
                    t.item = None
            except BaseException:
                # Cut off (he talked over it, or asked something newer): what it was saying stops
                # there, and the record of it ends where the speaker did.
                if self.is_open():
                    asyncio.get_running_loop().create_task(self._cut(t.item, t.played))
                raise
            finally:
                self.last_used = time.time()

    async def _ask(self, audio: bytes | None, text: str, instructions: str):
        """Sends what he said, as audio when there is any, and asks for one answer."""
        await self._send({"type": "session.update", "session": {"instructions": instructions}})
        if audio:
            for i in range(0, len(audio), IN_RATE * 2):
                await self._send({"type": "input_audio_buffer.append",
                                  "audio": base64.b64encode(audio[i:i + IN_RATE * 2]).decode()})
            await self._send({"type": "input_audio_buffer.commit"})
        else:
            await self._send({"type": "conversation.item.create", "item": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
        await self._send({"type": "response.create"})

    async def _next_event(self, t) -> dict:
        """The next event of turn `t`, or the error that nothing came or the link closed."""
        try:
            ev = await asyncio.wait_for(self.events.get(), FIRST_SOUND if t.first else NEXT_SOUND)
        except asyncio.TimeoutError:
            if t.first:
                self._fail(f"nothing back in {FIRST_SOUND:g} s", 20)
                raise Unavailable(self.why) from None
            raise RuntimeError(f"grok: no answer in {NEXT_SOUND:g} s after a tool") from None
        if ev.get("type", "") == "_closed":
            if t.first:
                raise Unavailable("the link closed before an answer")
            raise RuntimeError("grok: the link closed mid-answer")
        return ev

    def _error(self, t, ev):
        """An error event: raised before an answer began, only logged after."""
        err = (ev.get("error") or {}).get("message") or json.dumps(ev)[:200]
        if t.first and not t.answering:
            self._fail(f"refused: {err}"[:200], 30)
            raise Unavailable(self.why)
        self.log.warning("grok: error mid-answer: %s", err[:200])

    def _pieces(self, t, kind: str, ev):
        """What one event adds to the answer, marked on `t` as each piece is taken: turn() can be
        cut off between two pieces, and t.played has to count only what was handed over."""
        if kind == "response.created":
            t.answering = True
        elif kind == "response.output_item.added":
            it = ev.get("item") or {}
            if it.get("type") == "message":
                t.item, t.played = it.get("id"), 0
        elif kind in ("response.output_audio.delta", "response.audio.delta"):
            yield from self._audio_pieces(t, ev)
        elif kind in ("response.output_audio_transcript.delta", "response.audio_transcript.delta"):
            yield from self._text_pieces(t, ev)
        elif kind == "response.function_call_arguments.done":
            t.calls.append(ev)

    def _audio_pieces(self, t, ev):
        pcm = t.up(base64.b64decode(ev.get("delta") or ""))
        if pcm:
            if not t.began:
                t.began, t.first = True, False
                yield ("start",)
            t.played += len(pcm)
            yield ("audio", pcm)

    def _text_pieces(self, t, ev):
        if ev.get("delta"):
            if not t.began:
                t.began, t.first = True, False
                yield ("start",)
            yield ("text", ev["delta"])

    async def _answer_calls(self, calls: list, run_tool, wait_played):
        """Runs its tool calls, sends back what they gave and asks it to go on."""
        outs = await asyncio.gather(*(run_tool(c.get("name", ""), c["_args"]) for c in calls))
        for c, out in zip(calls, outs):
            await self._send({"type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": c.get("call_id"), "output": str(out)}})
        # Its next words wait for the last ones to finish playing (xAI's advice), or
        # the two would talk over each other.
        await wait_played()
        await self._send({"type": "response.create"})

    async def _cut(self, item, played: int):
        with contextlib.suppress(Exception):
            await self._send({"type": "response.cancel"})
            if item:
                await self._send({"type": "conversation.item.truncate", "item_id": item, "content_index": 0,
                                  "audio_end_ms": int(played / (OUT_RATE * 2) * 1000)})


def grok_token() -> int:
    key = os.environ.get("XAI_API_KEY", "").strip()
    if not key and WITH_CREDENTIAL.exists() and not os.environ.get("TALK_TOKEN_VAULT_TRIED"):
        # The vault puts the key into a child's environment and nowhere else.
        env = dict(os.environ, TALK_TOKEN_VAULT_TRIED="1")
        return subprocess.run([str(WITH_CREDENTIAL), "xai-api-key=XAI_API_KEY", "--", sys.executable,
                               str(Path(__file__).resolve()), "grok-token"], env=env, timeout=90).returncode
    if not key:
        print("no xAI key (XAI_API_KEY or the vault's xai-api-key)", file=sys.stderr)
        return 2
    req = urllib.request.Request("https://api.x.ai/v1/realtime/client_secrets", method="POST",
                                 data=json.dumps({"expires_after": {"seconds": 3600}}).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            got = json.loads(r.read())
    except urllib.error.HTTPError as e:
        print(f"xAI refused the token: http {e.code} {e.read()[:200].decode(errors='replace')}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"xAI couldn't be reached: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"value": got["value"], "expires_at": got["expires_at"]}))
    return 0


# ---------------------------------------------------------------- ElevenLabs

class Eleven(_Brain):
    """An ElevenLabs agent over its conversation WebSocket, given his words as text."""

    name = "elevenlabs"
    label = "elevenlabs agent"
    hold = 300.0

    def __init__(self, key: str, data: Path, voice_id: str, log, gain: float = 1.0):
        super().__init__(log, gain)
        self.key = key
        self.file = data / "talk_elevenlabs.json"
        self.voice_id = voice_id
        self.rate = BRAIN_RATE

    def unavailable(self) -> str:
        return "no ElevenLabs key" if not self.key else super().unavailable()

    def _http(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(EL_API + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"xi-api-key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode(errors="replace")
            raise Unavailable(f"{method} {path.split('?')[0]}: http {e.code} {detail}"[:300]) from None
        except (OSError, ValueError) as e:
            raise Unavailable(f"{method} {path.split('?')[0]}: {e}"[:200]) from None

    def _agent(self) -> str:
        """The agent's id, made or brought up to date when the tools or the setup changed."""
        kept = read_json(self.file)
        tools = [{"type": "client", "name": t["name"], "description": t["description"],
                  "expects_response": True, "response_timeout_secs": 60, "parameters": t["parameters"]}
                 for t in TOOLS]
        config = {
            "agent": {"first_message": "", "language": "en",
                      "prompt": {"prompt": "You are a voice assistant. Your instructions arrive when the conversation starts.",
                                 "llm": EL_LLM}},
            "tts": {"voice_id": self.voice_id, "model_id": EL_TTS_MODEL, "agent_output_audio_format": f"pcm_{BRAIN_RATE}"},
            "asr": {"user_input_audio_format": f"pcm_{IN_RATE}"},
            "turn": {"turn_timeout": 30},
            "conversation": {"max_duration_seconds": int(TALK_IDLE * 10)},
        }
        sig = hashlib.sha1(json.dumps([tools, config], sort_keys=True).encode()).hexdigest()
        if kept.get("agent_id") and kept.get("sig") == sig:
            return kept["agent_id"]
        ids = dict(kept.get("tool_ids") or {})
        for t in tools:
            if ids.get(t["name"]) and kept.get("sig") == sig:
                continue
            if ids.get(t["name"]):
                self._http("PATCH", f"/v1/convai/tools/{ids[t['name']]}", {"tool_config": t})
            else:
                ids[t["name"]] = self._http("POST", "/v1/convai/tools", {"tool_config": t})["id"]
        config["agent"]["prompt"]["tool_ids"] = [ids[t["name"]] for t in tools]
        body = {"name": "Sunday", "conversation_config": config,
                "platform_settings": {"overrides": {"conversation_config_override": {
                    "agent": {"prompt": {"prompt": True}, "first_message": True}}}}}
        if kept.get("agent_id"):
            self._http("PATCH", f"/v1/convai/agents/{kept['agent_id']}", body)
            agent = kept["agent_id"]
        else:
            agent = self._http("POST", "/v1/convai/agents/create", body)["agent_id"]
        write_json(self.file, {"agent_id": agent, "tool_ids": ids, "sig": sig, "at": time.time()})
        self.log.info("elevenlabs agent: %s is ready", agent)
        return agent

    async def connect(self, prompt: str):
        if self.is_open():
            return
        import websockets
        if not self.key:
            raise Unavailable("no ElevenLabs key")
        agent = await asyncio.to_thread(self._agent)
        signed = (await asyncio.to_thread(self._http, "GET",
                                          f"/v1/convai/conversation/get-signed-url?agent_id={agent}"))["signed_url"]
        try:
            self.ws = await websockets.connect(signed, max_size=None, open_timeout=10, ping_interval=20)
            await self.ws.send(json.dumps({"type": "conversation_initiation_client_data",
                                           "conversation_config_override": {"agent": {"prompt": {"prompt": prompt},
                                                                                      "first_message": ""}}}))
            async with asyncio.timeout(10):
                while True:
                    meta = json.loads(await self.ws.recv())
                    if meta.get("type") == "conversation_initiation_metadata":
                        fmt = (meta.get("conversation_initiation_metadata_event") or {}).get("agent_output_audio_format", "")
                        if fmt.startswith("pcm_") and fmt[4:].isdigit():
                            self.rate = int(fmt[4:])
                        break
        except Exception as e:
            # Refused at the door (an unpaid plan gets "The AI agent you are trying to reach is
            # not available."): held off like any refusal.
            ws, self.ws = self.ws, None
            if ws is not None:
                with contextlib.suppress(Exception):
                    await ws.close()
            reason = getattr(getattr(e, "rcvd", None), "reason", "") or str(e)
            raise Unavailable(f"refused the conversation: {reason}"[:300]) from None
        self._listen()
        self.log.info("elevenlabs agent: connected (audio at %d Hz)", self.rate)

    async def _event(self, ws, msg):
        ev = json.loads(msg)
        if ev.get("type") == "ping":
            p = ev.get("ping_event") or {}
            await ws.send(json.dumps({"type": "pong", "event_id": p.get("event_id")}))
            return None
        return ev

    async def check(self) -> str:
        if not self.key:
            return "no ElevenLabs key"
        try:
            await asyncio.to_thread(self._agent)
            self.failed_until = 0.0
            return ""
        except Unavailable as e:
            self._fail(str(e), 60)
            return self.why

    async def note(self, text: str):
        if self.is_open():
            try:
                await self.ws.send(json.dumps({"type": "contextual_update", "text": f"Said meanwhile, not by him: {text}"}))
            except Exception:
                self.log.info("%s: a note was not sent", self.label, exc_info=True)

    async def turn(self, *, audio: bytes | None, text: str, instructions: str, run_tool, wait_played):
        """As Grok.turn, from his words as text."""
        async with self.lock:
            await self._ready(20, instructions)
            live = instructions.split("The live picture", 1)[-1]
            await self.ws.send(json.dumps({"type": "contextual_update", "text": "The live picture" + live}))
            await self.ws.send(json.dumps({"type": "user_message", "text": text}))
            up, began, first, worded, tools_out = _Up(self.rate, self.gain), False, True, False, 0
            while True:
                wait = FIRST_SOUND if first else (EL_DONE_QUIET if began and worded and not tools_out else NEXT_SOUND)
                try:
                    ev = await asyncio.wait_for(self.events.get(), wait)
                except asyncio.TimeoutError:
                    if first:
                        self._fail(f"nothing back in {FIRST_SOUND:g} s", 60)
                        raise Unavailable(self.why) from None
                    if began:
                        for piece in up.end():
                            yield piece
                    return
                kind = ev.get("type", "")
                if kind == "_closed":
                    if first:
                        raise Unavailable("the link closed before an answer")
                    break
                if kind == "audio":
                    pcm = up(base64.b64decode((ev.get("audio_event") or {}).get("audio_base_64") or ""))
                    if pcm:
                        if not began:
                            began, first = True, False
                            yield ("start",)
                        yield ("audio", pcm)
                elif kind == "agent_response":
                    words = (ev.get("agent_response_event") or {}).get("agent_response") or ""
                    if words:
                        if not began:
                            began, first = True, False
                            yield ("start",)
                        worded = True
                        yield ("text", words)
                elif kind == "client_tool_call":
                    call = ev.get("client_tool_call") or {}
                    first = False
                    if began:
                        for piece in up.end():
                            yield piece
                        began, worded, up = False, False, _Up(self.rate, self.gain)
                    yield ("tool", call.get("tool_name", ""), call.get("parameters") or {})
                    tools_out += 1
                    try:
                        out = await run_tool(call.get("tool_name", ""), call.get("parameters") or {})
                        err = False
                    except Exception as e:
                        self.log.exception("%s: tool %s failed", self.label, call.get("tool_name", ""))
                        out, err = f"failed: {e}"[:300], True
                    tools_out -= 1
                    if call.get("expects_response", True):
                        await wait_played()
                        await self.ws.send(json.dumps({"type": "client_tool_result", "tool_call_id": call.get("tool_call_id"),
                                                       "result": str(out), "is_error": err}))
                elif kind == "interruption":
                    break
            if began:
                for piece in up.end():
                    yield piece


# ---------------------------------------------------------------- the command line

def main(argv: list) -> int:
    if argv[:1] == ["grok-token"]:
        return grok_token()
    if argv[:1] == ["said"] and len(argv) > 1:
        words = " ".join(argv[1:])
        print(json.dumps({"mode": asked_mode(words) or None, "always": asked_always(words), "ends": ends(words),
                          "opens": opens(words)}))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
