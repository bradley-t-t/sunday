"""One cube's or ear's connection: its messages, its link and what its parts share."""

import asyncio
import json
import time
from collections import deque

import websockets
from websockets.protocol import State

from constants.voices.VoiceConfig import AT_COMPUTER, BOOT, log, OUT_RATE, RESUME_WAIT, spawn, SPEAKER
from services.barge_ins.CubeBargeService import CubeBarge
from services.devices.CubeRegistryService import cubes, cubes_hearing, light_on, orphans
from services.devices.MuteService import set_muted
from services.dictations.HouseDictationService import dictating
from services.listens.MicService import Mic
from services.listens.PauseService import PauseReader
from services.open_ears.OpenEarService import OpenEar
from services.open_ears.OverheardService import OverheardJudge
from services.open_ears.QuietEarService import QuietEar
from services.outputs import OutboxService as outbox
from services.outputs.AnnouncerService import Announcer
from services.outputs.CubeSpeakerService import CubeSpeaker
from services.outputs.SpeechOutService import broadcast, LateItem, speech_log, TURNS_DOWN
from services.speakers.VoiceEnrollmentService import VoiceEnrollment
from services.speakers.WhoseVoiceService import decode_pcm
from services.turns.HeardTurnService import TurnHearing
from services.turns.SpokenCommandService import SpokenCommands
from services.turns.TalkTurnService import TalkTurn
from services.turns.TurnService import TurnTaker
from services.utterances import NonspeechService as nonspeech
from services.voices.VoiceModelService import voiceprint
from services.wakes.WakeArbiterService import WakeArbiter
from services.wakes.WakeCheckService import WakeCheck


class CubeSession:
    def __init__(self, ws):
        self.ws = ws
        self.device = "cube"
        self.vad = None
        self.listen_started = 0.0
        self.heard_speech = False
        self.turns: set = set()        # questions being answered, possibly several at once
        self.voice = asyncio.Lock()    # one answer speaks at a time
        self.t_end = 0.0
        self.unsaid = None
        self.connected_at = time.monotonic()
        self.announcing: set = set()   # announcement tasks, cut off like an answer when the speaker speaks
        self.play_until = 0.0          # when the cube should finish playing what it has been sent
        self.ear = False               # a secondary ear (the Mac): it defers to the cube
        self.away = False              # an ear away from home, out of the cube's hearing
        self.used_at = 0.0             # an ear's computer: when the speaker last typed or pointed at it
        self.hw_muted = False          # the cube's mute button: it hears nothing
        self.trigger_until = 0.0       # it is saying "Sunday" or "stop" itself until then
        self.light = False             # the cube's ring is lit
        self.barge = None              # what was being said when the speaker woke it mid-speech
        self.last_utt = None           # the utterance it was last sent audio for
        self.successor = None          # the connection the same cube came back on
        self.lost_at = 0.0             # when this connection dropped
        self.box = outbox.Outbox(RESUME_WAIT, OUT_RATE)   # speech sent to this cube, shared with its successors
        self.cursor = 0                # the next outbox frame this connection has to send
        self.pump_lock = asyncio.Lock()
        self.resume_have = None        # from "hello": the last sentence the cube holds whole
        self.timeline = deque(maxlen=64)   # (start, end, text) of each clause it was sent, by when it plays
        self.over_vad = None           # the open ear: its mic while it talks, with no wake word
        self.over_seg = None           # what the speaker is saying over it now, until it is decided
        # Always listening: the open ear while it is quiet. Speech there opens a listen of its own.
        self.always_sent = None        # what this device was last told: listen all the time or not
        self.idle = False              # the open listen began from always listening
        self.wake_info = None          # the last wake word's report: prob, level, the cube's echo figures
        self.preroll = None            # the wake word itself, the 1.5 s before it fired
        self.hold = False              # this wake's chime, ring and overlay wait for the speaker check
        self.spk_early = None          # the last score taken while the speaker was still talking
        self.enroll_until = 0.0        # the next follow-up window here is the owner's enrollment, until then
        self.followup = False
        self.qid = None
        self.by_word = False           # this listen began with the wake word, which must be heard in it
        self.words_ok = False          # words have been heard: only then does it chime, light or show
        self.sounding = None           # its speaker heard in the room, as it reports; None: it never has
        self.heard_until = -1e9        # when its speaker was last heard in the room, echo tail included
        self.turned_down = 0.0         # when what it was saying was last turned down or stopped
        self.turned_down_why = ""
        self.listen_due = 0.0          # when a reply last asked it for a follow-up window
        self.wakes = WakeArbiter(self)
        self.checks = WakeCheck(self)
        self.barges = CubeBarge(self)
        self.open_ear = OpenEar(self)
        self.quiet_ear = QuietEar(self)
        self.overheard = OverheardJudge(self)
        self.mic = Mic(self)
        self.pauses = PauseReader(self)
        self.enrollment = VoiceEnrollment(self)
        self.hearing = TurnHearing(self)
        self.commands = SpokenCommands(self)
        self.talk_turns = TalkTurn(self)
        self.speaker = CubeSpeaker(self)
        self.announcer = Announcer(self)
        self.taker = TurnTaker(self)

    async def send(self, **msg):
        kind = msg.get("type")
        if kind == "stop_audio":
            self.box.forget()          # what was stopped is never sent again after a reconnect
        dev = self.live()
        if kind == "listen":
            dev.listen_due = time.monotonic()
        elif kind in TURNS_DOWN and (kind != "duck" or msg.get("on")) and dev.is_talking():
            # From here what it is saying plays quieter, or not at all: not heard in full.
            dev.turned_down, dev.turned_down_why = time.monotonic(), TURNS_DOWN[kind]
        try:
            await dev.ws.send(json.dumps(msg))
        except websockets.ConnectionClosed:
            pass

    def live(self) -> "CubeSession":
        """The connection this cube is on now: itself, or the one it came back on."""
        s = self
        while s.successor is not None:
            s = s.successor
        return s

    def is_open(self) -> bool:
        return self.ws.state is State.OPEN

    def used(self, idle):
        """An ear's report of how long since the speaker last typed or pointed at its computer."""
        try:
            idle = float(idle)
        except (TypeError, ValueError):
            return
        at = time.time() - max(0.0, idle)
        if at - self.used_at > 1:
            was_here = time.time() - self.used_at < AT_COMPUTER
            self.used_at = at
            if not was_here and idle < AT_COMPUTER:
                log.info("%s: he is at it", self.device)

    def log_heard(self, qid, text: str, **rec):
        """What was heard here and what became of it, into the speech log."""
        speech_log({"kind": "heard", "at": time.time(), "qid": qid, "device": self.device, "text": text, **rec})

    async def idle_if_done(self):
        """Nothing more is coming: unless another turn here is still on, or the mic is open again."""
        if not self.turns - {asyncio.current_task()} and self.vad is None:
            await self.send(type="idle")

    async def close_mic(self, qid):
        """A listen ends with nothing to answer: the mic closes and the popups let it go."""
        await self.send(type="stop_listening")
        await self.send(type="idle")
        broadcast(type="idle", id=qid)

    async def dropped(self, qid):
        """What the speaker said is not answered: the popups let it go, and the device idles if nothing else is on."""
        broadcast(type="idle", id=qid)
        await self.idle_if_done()

    async def confirm(self, qid, heard: str, line: str, followup: bool = False):
        """Say a finished command's confirmation, and tell the popups. Without its name in a follow-up, they
        aren't told the words, since nothing says they were for Sunday."""
        if not followup or nonspeech.opens_with_name(heard):
            broadcast(type="heard", id=qid, text=heard)
        broadcast(type="reply", id=qid, text=line)
        await self.announcer.announce(line, qid, "command")
        await self.idle_if_done()

    async def speech(self, data, seq=None):
        """Send one frame through the outbox. Never waits on a lost link: the frame is kept and sent
        when the cube reconnects."""
        self.box.add(seq, data)
        dev = self.live()
        if dev.is_open():
            try:
                await dev.pump()
            except websockets.ConnectionClosed:
                pass

    async def pump(self):
        async with self.pump_lock:
            await self._pump()

    async def _pump(self):
        self.cursor = max(self.cursor, self.box.base, self.box.floor)
        while self.cursor < self.box.end:
            await self.ws.send(self.box.frame(self.cursor))
            self.cursor += 1

    def adopt(self, old: "CubeSession"):
        """The same cube, back on a new connection: take over what the old one was saying
        and doing, and drop the old link at once rather than waiting out its keepalive."""
        old.successor = self
        old.turns |= self.turns
        self.turns = old.turns
        old.announcing |= self.announcing
        self.announcing = old.announcing
        if not self.voice.locked():
            self.voice = old.voice
        self.box = old.box
        self.last_utt, self.unsaid = old.last_utt, old.unsaid
        self.timeline = old.timeline
        self.play_until = max(self.play_until, old.play_until)
        self.trigger_until = max(self.trigger_until, old.trigger_until)
        self.turned_down, self.turned_down_why = max((self.turned_down, self.turned_down_why),
                                                     (old.turned_down, old.turned_down_why))
        self.listen_due = max(self.listen_due, old.listen_due)
        cubes.discard(old)
        if orphans.get(old.device) is old:
            orphans.pop(old.device)
        if old.is_open():
            old.ws.transport.abort()
        lost = old.lost_at or time.monotonic()
        live = sum(1 for t in self.turns if not t.done()) + sum(1 for t in self.announcing if not t.done())
        start = self.box.resume_point(self.resume_have, lost)
        self.cursor = start if start is not None else self.box.end
        log.info("%s back after %.1f s: %d answer(s) carried over, %s", self.device, time.monotonic() - lost, live,
                 f"sending again from sentence {self.box.seq_at(start)}" if start is not None else "nothing to send again")
        if start is not None:
            spawn(self.replay())

    async def replay(self):
        try:
            async with self.pump_lock:
                await self.ws.send(json.dumps({"type": "speak_start", "rate": OUT_RATE}))
                n0 = self.cursor
                await self._pump()
                secs = self.box.audio_seconds(n0, self.cursor)
            self.play_until = max(time.monotonic(), self.play_until) + secs
            if not self.voice.locked():
                # Nothing more is being said: let the cube finish and settle as it would have.
                await self.speech(json.dumps({"type": "speak_end"}))
            log.info("%s sent %.1f s of speech again", self.device, secs)
        except websockets.ConnectionClosed:
            pass

    async def orphan_expiry(self):
        """A cube that has not come back within RESUME_WAIT: what it was doing ends."""
        await asyncio.sleep(RESUME_WAIT)
        if self.successor is None:
            if orphans.get(self.device) is self:
                orphans.pop(self.device)
            for t in list(self.turns) + list(self.announcing):
                if not t.done():
                    t.cut_cause = "disconnect"
                    t.cancel()

    async def run(self):
        try:
            async for msg in self.ws:
                if isinstance(msg, bytes):
                    if self.vad is not None:
                        await self.mic.on_audio(msg)
                    elif self.over_vad is not None:
                        seed = self.open_ear.on_over_audio(msg)
                        if seed is not None and self.vad is not None:
                            # Always listening heard speech: what it held from just before it began
                            # goes into the listen first, then the live audio after it.
                            await self.mic.on_audio(seed)
                    continue
                data = json.loads(msg)
                kind = data.get("type")
                handle = self._ON.get(kind) if isinstance(kind, str) else None
                if handle is not None:
                    await handle(self, data)
        except websockets.ConnectionClosed as e:
            log.info("%s link lost: %s", self.device, e)
        finally:
            self.lost_at = time.monotonic()
            self.vad = None
            self.open_ear.over_open(False)
            if self.successor is not None:
                pass                    # its new connection carries on with everything
            elif self.ear:
                for t in list(self.turns):
                    t.cancel()
            else:
                # Its answers keep going and wait in the outbox for it to come back.
                orphans[self.device] = self
                spawn(self.orphan_expiry())

    async def _on_hello(self, data: dict):
        self.device = data.get("device", self.device)
        self.ear = data.get("role") == "ear"
        self.away = bool(data.get("away"))
        self.used(data.get("idle"))
        self.hw_muted = bool(data.get("hw_muted"))
        log.info("%s connected: %s%s", "ear" if self.ear else "cube", self.device,
                 " (away)" if self.away else "")
        # words: every wake word is checked for words before it chimes, lights or shows.
        await self.send(type="verify", hold=voiceprint.enforcing and SPEAKER, words=True)
        if not self.ear:
            r = data.get("resume") or {}
            self.resume_have = (int(r["have"]) if r.get("boot") == BOOT and r.get("have") is not None
                                else 0 if r.get("boot") else None)
            for old in [c for c in list(cubes) + list(orphans.values())
                        if c is not self and not c.ear and c.device == self.device and c.successor is None]:
                self.adopt(old)

    async def _on_presence(self, data: dict):
        away = bool(data.get("away"))
        if away != self.away:
            self.away = away
            log.info("%s is %s", self.device, "away from home" if away else "at home")
        self.used(data.get("idle"))

    async def _on_hw_mute(self, data: dict):
        self.hw_muted = bool(data.get("muted"))
        log.info("%s mute button %s", self.device, "on" if self.hw_muted else "off")

    async def _on_unmute(self, data: dict):
        set_muted(False, data.get("by", "cube"))

    async def _on_light(self, data: dict):
        self.light = bool(data.get("on"))
        broadcast(type="light", on=light_on())

    async def _on_playing(self, data: dict):
        # Its speaker started or stopped being heard in the room, by its loopback and
        # the echo tail it measured: the real end of its voice, not the clock here.
        was, self.sounding = self.sounding, bool(data.get("on"))
        if was and not self.sounding:
            self.heard_until = time.monotonic()

    async def _on_ear(self, data: dict):
        self.open_ear.over_open(bool(data.get("on")))

    async def _on_stopped(self, data: dict):
        # The speaker said "stop" or pressed the button: the cube has gone quiet, so stop
        # sending it the rest of whatever was being said.
        log.info("stopped on %s by %s", self.device, data.get("by", "stop"))
        self.box.forget()
        self.barges.cut_off("stop")
        self.play_until = time.monotonic()

    async def _on_preroll(self, data: dict):
        # The Mac's wake word itself, sent once the wake was cleared.
        self.preroll = decode_pcm(data.get("pcm"))
        if self.hold and not self.checks.spk_ok and self.vad is not None:
            spawn(self.checks.early_check("wake word"))
        if self.by_word and not self.words_ok and self.vad is not None:
            spawn(self.checks.word_check())

    async def _on_wake(self, data: dict):
        if self.ear and data.get("idle") is not None:
            self.used(data.get("idle"))
        word = data.get("word", True)
        echo = data.get("echo") or {}
        log.info("wake from %s%s%s%s", self.device, "" if word else " (follow-up window)",
                 f" p={data['prob']} {data['level']} dBFS" if data.get("prob") is not None
                 and data.get("level") is not None else "",
                 f", echo {'playing' if echo.get('playing') else 'quiet'} residual "
                 f"{echo.get('excess_db')} dB over its own" if echo else "")
        if dictating() and data.get("by") != "button":
            await self.wakes.standdown("someone is dictating")
            return
        if word:
            self.wake_info = {k: data.get(k) for k in ("prob", "level", "sure", "floor", "echo", "by", "lead")}
            self.preroll = decode_pcm(data.get("preroll"))
        if word and self.ear:
            # Never awaited here: audio held on the Mac only follows the verdict.
            spawn(self.wakes.ear_wake(data.get("sure", True)))
            return
        if self.ear and not self.away and (hearing := cubes_hearing()):
            # Its follow-up window would hear the cube's voice as the speaker's.
            await self.wakes.standdown(f"follow-up window: {', '.join(c.device for c in hearing)} is talking "
                                 "and hears him itself")
            return
        if word and not self.ear and await self.wakes.cube_yields():
            return
        await self.wakes.on_wake(word, data.get("sure", word))

    _ON = {"hello": _on_hello, "presence": _on_presence, "hw_mute": _on_hw_mute, "unmute": _on_unmute, "light": _on_light,
           "playing": _on_playing, "ear": _on_ear, "stopped": _on_stopped, "preroll": _on_preroll, "wake": _on_wake}

    def saying_now(self) -> list:
        """The answers and announcements this device is saying or still has to finish."""
        return [t for t in self.turns if not t.done() and (getattr(t, "talking", False) or getattr(t, "voiced", False))] \
            + [t for t in self.announcing if not t.done()]

    def is_talking(self) -> bool:
        return bool(self.saying_now()) or self.voice.locked() or self.play_until > time.monotonic() \
            or bool(self.sounding)

    def archive(self, audio, meta: dict):
        """Keep this wake's audio and what was decided, for setting the threshold from real wakes."""
        if SPEAKER and audio is not None and len(audio):
            asyncio.get_running_loop().run_in_executor(None, voiceprint.keep_wake, audio, meta)

    async def say_late(self, item: LateItem) -> str:
        return await self.announcer.say_late(item)

    async def over_release(self, seg: dict):
        await self.open_ear.over_release(seg)
