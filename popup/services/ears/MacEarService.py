#!/usr/bin/env python3
"""Audio stays on the Mac until the brain says "go"; the cube has priority. Hears the plain mic,
since voice processing wrecks far voices, and the echo-cancelled one only while this Mac plays sound."""

import asyncio
import base64
import json
import sys
import threading
import time
from pathlib import Path

import websockets

try:                                    # packaged: shipped side by side as ear/mac_presence.py
    from mac_presence import at_home, idle_seconds
except ImportError:                     # the repo: popup/services/presences/MacPresenceService.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from services.presences.MacPresenceService import at_home, idle_seconds
from constants.ears.EarConfig import (  # noqa: E402
    DEVICE, DING_HOLD_S, EAR_HANG_S, FOLLOWUP_WAIT_S, FRAME_BYTES, LEAD_S, MACHINE, PENDING_LIMIT,
    PLAIN_HANG_S, PLAIN_STALE_S, PLAYING_CUTOFF, PREROLL_S, RATE, SERVER, SPEAKING_CUTOFF, SURE_WAKE,
    TRIGGER_WORDS, WAKE_CUTOFF, WAKE_WORD_S)
from services.ears import EarDingService  # noqa: E402
from services.ears.EarDingService import ding  # noqa: E402
from services.ears.EarHelperService import Audio  # noqa: E402
from services.ears.EarLevelService import MicLevel  # noqa: E402
from services.ears.EarLogService import log, spawn  # noqa: E402
from services.ears.EarSpeakerService import Speaker  # noqa: E402
from services.ears.EarWakeWordService import WakeWord  # noqa: E402


class Ear:
    def __init__(self):
        self.wake_word = WakeWord()
        self.mic = MicLevel()
        self.speaker = Speaker()
        self.loop = None
        self.ws = None
        self.state = "idle"            # idle | pending | listening
        self.pending_since = 0.0
        self.held = bytearray()        # audio since a pending wake, sent if it is cleared
        self.sure = False
        self.chime_pending = False
        self.voice_muted = False
        self.computer_playing = False
        self.cooldown_until = 0.0
        self.away = None
        self.sent_bytes = 0            # mic audio that has left the Mac, for the log
        self.listen_since = 0.0
        self.followup_gen = 0          # bumped by a wake while quiet, the speaker's words taken, or a stop: a follow-up window still waiting is dropped
        self.button = False            # the pending wake is the popup's mic button
        self.lock = threading.Lock()   # the state and the held audio, shared with the mic thread
        self.ear_on = False            # the open ear: the mic is going to the brain with no wake word
        self.always = False            # the brain listens all the time through this Mac: the ear stays on while quiet
        self.ear_batch = bytearray()   # open-ear audio gathered into 40 ms frames
        self.ear_bytes = 0             # open-ear audio sent since it opened, for the log
        self.talked_at = 0.0           # the last moment a reply was playing
        self.recent = bytearray()      # the last WAKE_WORD_S of the mic, kept on the Mac
        self.wake_pcm = b""            # the wake word, as heard
        self.mac_playing = False       # this Mac plays sound, by its popup's meter, as the brain relays it
        self.plain_at = 0.0            # the last plain microphone audio
        self.on_plain = None           # which microphone it listens to, for the log

    def plain_wanted(self, now: float) -> str:
        """Why the voice-processed microphone is the one to hear now, or "" for the plain one."""
        if now - self.plain_at > PLAIN_STALE_S:
            return "no plain microphone"
        if self.speaker.speaking or now < self.speaker.playing_until or now - self.talked_at < PLAIN_HANG_S:
            return "Sunday is talking here"
        if self.mac_playing and now - EarDingService.dinged_at > DING_HOLD_S:
            return "this Mac is playing sound"
        return ""

    def on_audio(self, pcm: bytes, plain: bool):
        now = time.monotonic()
        if plain:
            self.plain_at = now
            feats_in = list(self.wake_word.features.process_streaming(self.mic.for_wake(pcm)))
        else:
            feats_in = list(self.wake_word.vp_features.process_streaming(pcm))
        why = self.plain_wanted(now)
        if plain != (not why):
            return
        if plain != self.on_plain:
            self.on_plain = plain
            log("mic: plain" if plain else f"mic: voice-processed ({why})")
        if plain:
            pcm = self.mic.turn_up(pcm)
        self.mic.measure(pcm)
        self.recent += pcm
        if len(self.recent) > WAKE_WORD_S * RATE * 2:
            del self.recent[: len(self.recent) - int(WAKE_WORD_S * RATE * 2)]
        talking = self.speaker.talking()
        self.wake_word.wake.probability_cutoff = (SPEAKING_CUTOFF if talking
                                                  else PLAYING_CUTOFF if self.computer_playing else WAKE_CUTOFF)
        for feats in feats_in:
            now = time.monotonic()
            if now < self.speaker.self_trigger_until:
                self.wake_word.wake.process_streaming(feats)
                continue
            fired = self.wake_word.wake.process_streaming(feats)
            self.wake_word.track_near_miss(fired)
            if fired and now > self.cooldown_until and self.state == "idle":
                p = self.wake_word.wake_probability()
                level = max(self.mic.levels) if self.mic.levels else -90.0
                with self.lock:
                    is_new = self.state == "idle"     # the loop may have opened the mic since the check above
                    if is_new:
                        self.button = False
                        self.state = "pending"
                        self.pending_since = now
                        # This frame is already in recent, and joins held below with the rest.
                        before = self.recent[:len(self.recent) - len(pcm)]
                        self.held = bytearray(before[-int(LEAD_S * RATE) * 2:])
                        self.wake_pcm = bytes(self.recent)
                if is_new:
                    self.cooldown_until = now + 1.5
                    self.loop.call_soon_threadsafe(self.on_wake_word, p, level)
        with self.lock:
            if self.state == "pending":
                self.held += pcm
                if len(self.held) > PREROLL_S * RATE * 2:
                    del self.held[: len(self.held) - int(PREROLL_S * RATE * 2)]
            elif self.state == "listening":
                self.loop.call_soon_threadsafe(self.forward, pcm)
            # While a reply plays it is already awake: the mic goes to the brain, which
            # decides whether the speaker said anything that needs it to stop.
            now = time.monotonic()
            if talking:
                self.talked_at = now
            ear = self.ws is not None and self.state == "idle" and not self.voice_muted \
                and (self.always or now - self.talked_at < EAR_HANG_S)
            if ear != self.ear_on:
                self.ear_on = ear
                self.loop.call_soon_threadsafe(self.ear_state, ear)
            if ear:
                self.loop.call_soon_threadsafe(self.forward_ear, pcm)

    def on_helper_event(self, ev: dict):
        kind = ev.get("event")
        if kind == "drained":
            self.loop.call_soon_threadsafe(self.speaker.reply_played, bool(ev.get("stopped")))
        elif kind in ("started", "restarted", "recovering", "plain started", "asking", "error"):
            log("audio:", json.dumps(ev))

    def on_wake_word(self, p: float, level: float):
        self.sure = p >= SURE_WAKE
        if not self.ws:
            log(f"wake word {p:.2f}, not connected: dropped")
            self.state = "idle"
            return
        log(f"wake word {p:.2f} at {level:.0f} dBFS (floor {self.mic.floor:.0f}): asking the brain")
        asyncio.ensure_future(self._safe(self.ws.send(json.dumps(
            {"type": "wake", "word": True, "sure": self.sure, "prob": round(p, 3), "idle": idle_seconds(),
             "level": round(level, 1), "floor": round(self.mic.floor, 1), "lead": LEAD_S}))))
        spawn(self.pending_watchdog(self.pending_since))

    def on_button(self):
        """The popup's mic button: a wake with no word, as the cube's button is. The brain lets it
        through without waiting for "Sunday" or checking whose voice it is."""
        if not self.ws:
            log("mic button, not connected: dropped")
            return
        with self.lock:
            was = self.state
            if was == "idle":
                self.state = "pending"
                self.pending_since = time.monotonic()
                self.held = bytearray()
                self.wake_pcm = b""
                self.button = True
        if was != "idle":
            log(f"mic button while {was}: ignored")
            return
        self.sure = True
        log("mic button: asking the brain")
        asyncio.ensure_future(self._safe(self.ws.send(json.dumps(
            {"type": "wake", "word": True, "sure": True, "by": "button", "lead": 0, "idle": idle_seconds()}))))
        spawn(self.pending_watchdog(self.pending_since))

    def read_commands(self):
        """Lines from the app on stdin: "listen" is the popup's mic button."""
        for line in sys.stdin:
            if line.strip() == "listen":
                self.loop.call_soon_threadsafe(self.on_button)

    async def pending_watchdog(self, since):
        await asyncio.sleep(PENDING_LIMIT)
        with self.lock:
            is_late = self.state == "pending" and self.pending_since == since
            if is_late:
                self.state = "idle"
                self.held = bytearray()
        if is_late:
            log("no verdict on the wake, dropped")

    async def go(self, hold: bool = False):
        """The brain cleared the wake: chime, send what was held, keep streaming. With hold, the
        chime waits for the brain's "speech", so a voice that isn't the owner's never gets one."""
        if self.state != "pending":
            return
        waited = time.monotonic() - self.pending_since
        if self.speaker.talking():
            # Keep the follow-up window unless the words are taken or the reply stopped: most
            # wakes here are Sunday's own voice, which the brain lets go.
            self.speaker.duck(True, "listening over its own reply")
        else:
            self.followup_gen += 1
        # The mic button dings at once: it was pressed, so there is no voice to check first.
        button, self.button = self.button, False
        self.chime_pending = (not self.sure or hold) and not self.voice_muted and not button
        if (button or (self.sure and not hold)) and not self.voice_muted:
            ding()
        with self.lock:
            held, self.held = bytes(self.held), bytearray()
            self.state = "listening"
            word, self.wake_pcm = self.wake_pcm, b""
        self.listen_since = time.monotonic()
        self.sent_bytes = 0
        log(f"cleared after {waited * 1000:.0f} ms; sending {len(held)} bytes held since the wake"
            + (", the ding waits for the voice check" if hold and not button else ""))
        if word:
            asyncio.ensure_future(self._safe(self.ws.send(json.dumps(
                {"type": "preroll", "pcm": base64.b64encode(word).decode()}))))
        # Queued in order before control returns, so live frames can only follow them.
        for i in range(0, len(held), 640):
            asyncio.ensure_future(self._safe(self.ws.send(held[i:i + 640])))
        self.sent_bytes += len(held)
        spawn(self.listen_watchdog(self.listen_since))

    def standdown(self, why: str = ""):
        with self.lock:
            was, self.state = self.state, "idle"
            self.held = bytearray()
            self.wake_pcm = b""
        if was != "idle":
            log("stood down" + (f" ({why})" if why else "") + ", nothing sent")
        if self.speaker.ducked:
            self.speaker.duck(False, "stood down")
        self.chime_pending = False

    def start_followup(self):
        """The reply asked something: open the mic without the wake word, as the cube does."""
        if not self.ws:
            return
        with self.lock:
            if self.state != "idle":
                return
            self.state = "listening"
        self.listen_since = time.monotonic()
        self.sent_bytes = 0
        asyncio.ensure_future(self._safe(self.ws.send(json.dumps({"type": "wake", "word": False, "sure": False, "idle": idle_seconds()}))))
        spawn(self.listen_watchdog(self.listen_since))

    async def listen_watchdog(self, since):
        await asyncio.sleep(75)
        if self.state == "listening" and self.listen_since == since:
            log("no answer from the server while listening, giving up")
            self.state = "idle"

    def forward(self, pcm: bytes):
        if self.ws and self.state == "listening":
            self.sent_bytes += len(pcm)
            asyncio.ensure_future(self._safe(self.ws.send(pcm)))

    def ear_state(self, on: bool):
        """The open ear starts or stops: the brain reads the audio between as heard with no wake word."""
        self.ear_batch = bytearray()
        if on:
            self.ear_bytes = 0
        else:
            log(f"open ear closed: {self.ear_bytes} bytes sent")
        if self.ws:
            asyncio.ensure_future(self._safe(self.ws.send(json.dumps({"type": "ear", "on": on}))))

    def forward_ear(self, pcm: bytes):
        if self.ws and self.ear_on:
            self.ear_batch += pcm
            if len(self.ear_batch) < 4 * FRAME_BYTES:
                return
            data, self.ear_batch = bytes(self.ear_batch), bytearray()
            self.ear_bytes += len(data)
            asyncio.ensure_future(self._safe(self.ws.send(data)))

    async def _safe(self, coro):
        try:
            await coro
        except Exception as e:
            log("send failed:", repr(e))

    async def handle(self, msg):
        if isinstance(msg, bytes):
            self.speaker.queue_reply(msg)
            return
        m = json.loads(msg)
        t = m.get("type")
        if t == "go":
            await self.go(bool(m.get("hold")))
        elif t == "standdown":
            self.standdown(m.get("why", ""))
        elif t == "speech":
            if self.chime_pending and self.state == "listening" and not self.voice_muted:
                ding()
            self.chime_pending = False
            self.followup_gen += 1     # the speaker's words were taken: their answer brings its own window
        elif t == "stop_listening":
            if self.state == "listening":
                log(f"mic closed: {self.sent_bytes} bytes sent")
                self.state = "idle"
            self.chime_pending = False
        elif t == "sentence":
            self.speaker.tag = bool(TRIGGER_WORDS.search(m.get("text", "").lower()))
        elif t == "speak_start":
            self.speaker.speaking = True
        elif t == "speak_end":
            self.speaker.audio.finish()
            self.speaker.speaking = False
        elif t == "stop_audio":
            self.followup_gen += 1
            self.speaker.audio.stop()
            self.speaker.speaking = False
            self.speaker.playing_until = 0.0
            self.speaker.duck(False, "stopped")
        elif t == "duck":
            self.speaker.duck(bool(m.get("on")), "he is talking to another device" if m.get("on")
                      else "the brain says it carries on")
        elif t == "always":
            if bool(m.get("on")) != self.always:
                log("always listening " + ("on: the ear stays open while quiet" if m.get("on") else "off"))
            self.always = bool(m.get("on"))
        elif t == "mute":
            self.voice_muted = bool(m.get("muted"))
            log("voice mute", "on" if self.voice_muted else "off")
        elif t == "computer_audio":
            self.computer_playing = bool(m.get("playing"))
            self.mac_playing = MACHINE in (m.get("machines") or [])
        elif t == "listen":
            spawn(self.listen_after_reply())
        elif t == "error":
            log("server error:", m.get("text"))
            if self.state == "listening":
                self.state = "idle"

    async def listen_after_reply(self):
        gen = self.followup_gen
        while self.speaker.talking():
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.15)
        until = time.monotonic() + FOLLOWUP_WAIT_S
        while self.state != "idle" and gen == self.followup_gen and time.monotonic() < until:
            await asyncio.sleep(0.05)
        if gen != self.followup_gen:
            log("follow-up window dropped: he spoke over the reply or stopped it")
            return
        if self.state != "idle":
            log("follow-up window dropped: a listen over the reply was still open")
            return
        self.start_followup()

    async def presence(self):
        """Where it is, and how long since the user last used this Mac, every quarter minute: the brain
        says what comes back on its own on the computer the user is at."""
        while True:
            away = not await asyncio.to_thread(at_home)
            if away != self.away:
                self.away = away
                log("away from home" if away else "at home")
            if self.ws:
                await self._safe(self.ws.send(json.dumps({"type": "presence", "away": away, "idle": idle_seconds()})))
            await asyncio.sleep(15)

    async def connect_forever(self):
        delay = 1
        while True:
            try:
                async with websockets.connect(SERVER, max_size=None, open_timeout=10, ping_interval=20) as ws:
                    await ws.send(json.dumps({"type": "hello", "device": DEVICE, "role": "ear",
                                              "away": bool(self.away), "idle": idle_seconds()}))
                    self.ws = ws
                    log("connected to", SERVER)
                    delay = 1
                    async for msg in ws:
                        await self.handle(msg)
            except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as e:
                if delay == 1 or delay >= 30:
                    log("connection lost:", repr(e)[:120])
            self.ws = None
            self.always = False
            if self.state != "idle":
                self.standdown("disconnected")
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.speaker.audio = Audio(self.on_audio, self.on_helper_event)
        threading.Thread(target=self.read_commands, daemon=True).start()
        self.away = not await asyncio.to_thread(at_home)
        log("ear started,", "away from home" if self.away else "at home")
        await asyncio.gather(self.connect_forever(), self.presence(), self.speaker.duck_watchdog(lambda: self.state == "listening"))


if __name__ == "__main__":
    asyncio.run(Ear().run())
