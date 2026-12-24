#!/usr/bin/env python3
"""The voice server on the Pi: one websocket per cube or computer ear, popups on /events, HTTP routes
in health(). Message types are handled in the device and popup handlers below."""

import asyncio
import json
import logging
import os
import re
import sqlite3
import time
from collections import deque
from urllib.parse import parse_qs

import numpy as np
import websockets
from websockets.asyncio.server import serve
from websockets.http11 import Response
from websockets.protocol import State
import websockets.http11

# A job's task arrives in its request line (/jobs/start), which websockets caps at 8 KB by default.
websockets.http11.MAX_LINE_LENGTH = max(websockets.http11.MAX_LINE_LENGTH, 1 << 18)

from constants.servers.ServerConstants import LOG_FORMAT
from constants.voices.VoiceConfig import (
    ASK_LIMIT, AT_COMPUTER, BOOT, DATA, HOST, last_turn, log, MIC_SETTLE, MODEL, OUT_RATE, PING_INTERVAL, PING_TIMEOUT,
    PORT, RATE, RESUME_WAIT, spawn, SPEAKER, started_at, VOICE, WRITE_LIMIT)
from services.answers.AskService import ask_text
from services.answers.QuickVoiceService import quick_check, responder
from services.barge_ins import BargeInService as bargein
from services.barge_ins.CubeBargeService import CubeBarge
from services.claude_sessions.VoiceSessionService import pool
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import (
    computer_playing, computers, cubes, cubes_hearing, home_cubes, light_on, orphans, overlays, playing_machines,
    set_computer_audio, set_overlay_state, speakers, tell_computer_audio, viewers)
from services.devices.MuteService import set_muted
from services.dictations.HouseDictationService import dictate, dictating, route_dictating
from services.events.PopupSyncService import keep_in_sync, snapshot, start_chats
from services.events.TaskService import task
from services.follow_ups.LateAnswerService import tell_late
from services.jobs import VoiceJobService as voice_jobs
from services.jobs.VoiceJobReportService import job_report
from services.jobs.VoiceJobService import start_jobs
from services.listens.MicService import Mic
from services.listens.PauseService import PauseReader
from services.modes import TalkModeService as talk
from services.modes.AlwaysDeviceService import always_status, always_upkeep, listen_always, set_always
from services.modes.TalkSwitchService import switch_talk, talk_status, talk_upkeep
from services.open_ears.OpenEarService import OpenEar
from services.open_ears.OverheardService import OverheardJudge
from services.open_ears.QuietEarService import QuietEar
from services.outputs import OutboxService as outbox
from services.outputs.AnnouncementService import announce_news, seed_repeats
from services.outputs.AnnouncerService import Announcer
from services.outputs.CubeSpeakerService import CubeSpeaker
from services.outputs.SpeechOutService import (
    active, broadcast, late_items, late_targets, late_worker, LateItem, speech_log, talk_mode, TURNS_DOWN)
from services.phones.PhoneAnswerService import phone_answer, phone_noted
from services.phones.PhoneKeyService import phone_key, phone_keyed
from services.phones.PhonePromiseService import phone_pickup
from services.phones.PhoneVoiceService import PHONE_NO_ANSWER, phone_rate, phone_voice, warm_phone_lines
from services.pictures.LiveNowService import keep_live
from services.repeats import RepeatGuardService as repeats
from services.speakers.VoiceEnrollmentService import VoiceEnrollment
from services.speakers.WhoseVoiceService import decode_pcm, gatekeeper, speaker_last
from services.speech_gates import SpeechGateService as speech_gate
from services.splits.SplitTurnService import splitter
from services.startups.OptionalPartService import _missing, chats, jobs, live, routines
from services.turns.HeardTurnService import TurnHearing
from services.turns.SpokenCommandService import SpokenCommands
from services.turns.TalkTurnService import TalkTurn
from services.turns.TurnService import TurnTaker
from services.utterances import NonspeechService as nonspeech
from services.voices import ElevenTTSService as eleven_tts
from services.voices.VoiceModelService import synthesize, TTS_RATE, voice_rules, voiceprint
from services.voices.VoiceStreamService import eleven
from services.waits.WaitGivenService import wait_landed
from services.wakes.WakeArbiterService import WakeArbiter
from services.wakes.WakeCheckService import WakeCheck
from utils.environments.EnvironmentUtility import env_int
from utils.files.FileUtility import write_json
from utils.responses.HTTPResponseUtility import respond

# Every model process (the sessions, the judges, the spares, the jobs) runs niced below the
# server: starting one takes a core for a second or two, and the speaker's words are read first.
CHILD_NICE = env_int("VOICE_CHILD_NICE", 10)
_exec = asyncio.create_subprocess_exec


async def _below(program, *args, **kw):
    if CHILD_NICE and os.path.basename(str(program)) == "claude":
        return await _exec("nice", "-n", str(CHILD_NICE), program, *args, **kw)
    return await _exec(program, *args, **kw)


asyncio.create_subprocess_exec = _below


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


def is_home(addr: str) -> bool:
    """This machine, the home network, or the tailnet."""
    return addr in ("127.0.0.1", "::1") or addr.startswith(("192.168.", "10.", "100.", "::ffff:192.168."))


def desk_status() -> dict:
    """The chat voice work goes to, found by its id: {"found": bool, "id", "title"}."""
    try:
        from services.transcripts import TranscriptService as transcripts
        row = transcripts.desk_row(sqlite3.connect(transcripts.DB))
    except (ImportError, sqlite3.Error, OSError) as e:
        log.warning("the desk chat could not be looked up: %s: %s", type(e).__name__, e)
        return {"found": False, "error": str(e)[:120]}
    except Exception as e:
        log.exception("the desk chat could not be looked up")
        return {"found": False, "error": str(e)[:120]}
    return {"found": bool(row), "id": row[0] if row else None, "title": row[3] if row else None}


async def route_say(q: dict) -> Response:
    """/say: an announcement from another service on this machine, said aloud."""
    # Said whole: an announcement answers no question, so nothing cuts it to a yes or no.
    text = voice_rules(q.get("text", "").strip(), True)
    # Said where the owner is (late_targets): the cubes, unless the owner is at a computer or away from
    # home. A cube whose link has just dropped still gets it once it is back.
    targets = late_targets() or [c for c in speakers() if not c.ear or c.away]
    # answer=1: compare only against what was said since the question (or asked=<epoch seconds>),
    # since asking again is never a reason to say less.
    try:
        asked = float(q.get("asked") or 0) or None
    except ValueError:
        asked = None
    said, reason = "", "empty" if not text else ""
    if text:
        # One announcement, spoken once per speaker even mid-reconnect. The caller waits so a refusal or
        # repeat comes back to it.
        try:
            said, reason = await asyncio.wait_for(announce_news(
                text, targets, q.get("checked") == "1", q.get("answer") == "1", asked), 60)
        except asyncio.TimeoutError:
            reason = "timed out deciding whether to say it"
    return respond(200, {"ok": bool(said), "spoken": said, "reason": reason, "cubes": len(targets),
                         "repeat": reason.startswith("repeat"), "trimmed": bool(said) and said != text})


async def route_jobs(path: str, q: dict) -> Response:
    """/jobs and everything under it: the background jobs."""
    # JobService.py: /jobs, /jobs/start, /jobs/stop, /jobs/change and /jobs/news.
    if voice_jobs.job_runner is None:
        status, body = 503, {"ok": False, "reason": "the job runner is not running"}
    else:
        try:
            got = await voice_jobs.job_runner.handle(path, q)
        except Exception as e:
            log.exception("a jobs request failed: %s", path)
            got = (500, {"ok": False, "reason": f"{type(e).__name__}: {e}"[:300]})
        status, body = got if got is not None else (404, {"ok": False, "reason": "no such route"})
    return respond(status, body)


async def route_ask(q: dict) -> Response:
    """/ask: the answer path end to end, as text."""
    # No sound (ask_text): GET /ask?text=<question>. timing=1: answered on /ask's own warm
    # session, with when the first useful line and the whole answer would have been ready.
    text = q.get("text", "").strip()
    try:
        out = await asyncio.wait_for(ask_text(text, timing=q.get("timing") == "1"), ASK_LIMIT) if text \
            else {"error": "no text"}
    except asyncio.TimeoutError as e:
        log.info("ask: no answer in time to %r", text[:80])
        out = {"error": f"{type(e).__name__}: {e}"[:300]}
    except Exception as e:
        log.exception("ask: no answer to %r", text[:80])
        out = {"error": f"{type(e).__name__}: {e}"[:300]}
    return respond(200, out)


def route_late(q: dict) -> Response:
    """/late: a lookup that answered after its question was answered."""
    # From RelayService.py, once it lands.
    ok = bool(q.get("text", "").strip())
    if ok:
        try:
            asked = float(q.get("asked") or 0) or time.time()
        except ValueError:
            asked = time.time()
        spawn(tell_late(q.get("about", ""), q["text"].strip(), asked,
                        source="phone" if q.get("from") == "phone" else ""))
    return respond(200 if ok else 400, {"ok": ok})


def route_enroll(q: dict) -> Response:
    """/enroll: ask the owner for a few sentences of voice."""
    # Asked aloud and once. ?force=1 asks again.
    asked = DATA / "voiceprint" / "asked.json"
    reason, dev = "", None
    cubes_here = home_cubes()
    if asked.exists() and q.get("force") != "1":
        reason = "already asked: " + asked.read_text()[:200]
    elif mute.muted:
        reason = "muted"
    elif computer_playing():
        reason = "a computer is playing sound, which his answer would be mixed with"
    elif not cubes_here:
        reason = "no cube listening"
    elif any(d.is_talking() or d.vad is not None for d in speakers()):
        reason = "busy: talking or listening"
    else:
        dev = cubes_here[0]
        write_json(asked, {"at": time.time(), "device": dev.device})
        log.info("voiceprint: asking for his voice on %s", dev.device)
        spawn(dev.enrollment.ask_for_voice())
    return respond(200, {"ok": dev is not None, "reason": reason, "device": dev.device if dev else None})


async def route_stop() -> Response:
    """/stop: the same as saying "stop"."""
    # Every speaker goes quiet and nothing pending is said.
    devs = list(cubes)
    if devs:
        await devs[0].barges.stop_everything("stop by endpoint")
    return respond(200, {"ok": bool(devs), "devices": [d.device for d in devs]})


def route_mute(path: str) -> Response:
    """/mute and /unmute."""
    set_muted(path == "/mute", "endpoint")
    return respond(200, {"ok": True, "muted": mute.muted})


async def route_talk(path: str) -> Response:
    """/talk reads who holds the conversation (TalkModeService.py); /talk/<mode> switches it."""
    mode = path.removeprefix("/talk").strip("/")
    if mode and mode not in talk.MODES:
        return respond(404, {"ok": False, "reason": f"no talk mode {mode}", "modes": talk.MODES})
    body = await switch_talk(mode, "endpoint") if mode else talk_status()
    return respond(200, {"ok": True, **body})


def route_always(path: str) -> Response:
    """/always reads whether it is always listening; /always/on and /always/off switch it."""
    if path != "/always":
        set_always(path == "/always/on", "endpoint")
    return respond(200, {"ok": True, **always_status()})


def route_voice(path: str) -> Response:
    """/voice reads the voice mode; /voice/elevenlabs and /voice/local switch it."""
    if path != "/voice" and eleven.set(path == "/voice/elevenlabs", "endpoint") and eleven.on:
        spawn(eleven.warm())
    return respond(200, {"ok": True, **eleven.status()})


def route_activity(q: dict) -> Response:
    """/activity: work reported by RelayService.py and TranscriptService.py."""
    # GET /activity?state=start&id=...
    ok = bool(q.get("id")) and q.get("state") in ("start", "update", "end")
    if ok:
        pid = int(q["pid"]) if q.get("pid", "").isdigit() else 0
        task(q["state"], q["id"], q.get("kind", ""), q.get("label", ""), q.get("status", ""), pid)
    return respond(200 if ok else 400, {"ok": ok})


async def route_phone(q: dict) -> Response:
    """/phone: the iPhone's shortcut, answered as a WAV."""
    # phone_answer. GET only, since websockets reads no request body. A shortcut set off by
    # accident hears nothing (or only a dot): it ends in silence.
    heard = q.get("text", "").strip()
    heard = heard if re.search(r"\w", heard) else ""
    said = await phone_answer(heard) if heard else ""
    wav = await phone_voice("" if said is None else said or (PHONE_NO_ANSWER if heard else ""))
    if said and (landed := await wait_landed(said)):
        wav = await phone_voice(landed)
    return respond(200, wav, "audio/wav", length=True)


async def route_phone_text(q: dict) -> Response:
    """/phone/text: /phone's answer as text."""
    # For the car gateway's streaming shortcut, which speaks it a sentence at a time through
    # /speak: the same answer path, gate and conversation as /phone.
    heard = q.get("text", "").strip()
    heard = heard if re.search(r"\w", heard) else ""
    said = await phone_answer(heard) if heard else ""
    if said and (landed := await wait_landed(said)):
        said = landed
    return respond(200, {"said": "" if said is None else said or (PHONE_NO_ANSWER if heard else "")}, length=True)


def route_phone_note(q: dict) -> Response:
    """/phone/note: a phone exchange the car gateway answered itself."""
    # Kept in the conversation like one answered here (phone_noted).
    ok = phone_noted(q.get("heard", ""), q.get("said", ""))
    return respond(200 if ok else 400, {"ok": ok})


async def route_speak(q: dict, qs: dict) -> Response:
    """/speak: the WAV the phone plays, for a service answering the phone itself."""
    # For the car gateway, in the voice /phone answers in (rate=24000 for a smaller file).
    # Nothing is said here.
    wav = await phone_voice(voice_rules(q.get("text", "").strip(), True), phone_rate(qs))
    return respond(200, wav, "audio/wav", length=True)


async def route_routines() -> Response:
    """/routines: every routine on the Core, its crontab and timers (RoutineService.py)."""
    try:
        body = await asyncio.to_thread(routines.view) if routines else {"ok": False, "core": []}
    except Exception:
        log.exception("routines: the list could not be read")
        body = {"ok": False, "core": []}
    return respond(200, body)


def route_health() -> Response:
    """/health: how the server is doing."""
    return respond(200, {
        "ok": True,
        "cubes": sorted(c.device for c in cubes if not c.ear),
        "ears": {c.device: {"away": c.away} for c in cubes if c.ear},
        "hw_muted": sorted(c.device for c in cubes if c.hw_muted),
        "uptime_s": int(time.time() - started_at),
        "model": MODEL,
        "voice": VOICE,
        "tts": eleven.status(),
        "talk": talk_status(),
        "always": always_status(),
        "last_turn": last_turn,
        "muted": mute.muted,
        "computer_audio": {m: p for m, p in computers.values()},
        "overlay": {o["machine"]: {k: v for k, v in o.items() if k != "machine"} for o in overlays.values()},
        "active": [{"kind": e["kind"], "label": e["label"], "status": e["status"]} for e in active.values()],
        "late": [{"id": x.qid, "state": x.state, "tries": x.tries, "came": x.came, "text": x.text[:120]}
                 for x in late_items if x.state in ("waiting", "playing")],
        "speaker": {**voiceprint.status(), "on": SPEAKER,
                    # Never the words: /health answers from anywhere, and they may be overheard.
                    "last": {k: v for k, v in speaker_last.items() if k not in ("echo", "text")}},
        "desk": desk_status(),
    })


def route_wrong_key() -> Response:
    """A phone address asked for without the phone's key."""
    return respond(403, b"wrong key\n", "text/plain")


async def health(connection, request):
    """The HTTP routes, answered before any websocket handshake; None lets the handshake go on."""
    path, _, query = request.path.partition("?")
    qs = parse_qs(query, keep_blank_values=True)
    q = {k: v[0] for k, v in qs.items()}
    peer = (connection.remote_address or ("",))[0]
    local, home = peer in ("127.0.0.1", "::1"), is_home(peer)
    if path == "/say" and local:
        return await route_say(q)
    if path.startswith("/jobs") and local:
        return await route_jobs(path, q)
    if path == "/ask" and local:
        return await route_ask(q)
    if path == "/late" and local:
        return route_late(q)
    if path == "/enroll" and local:
        return route_enroll(q)
    if path == "/stop" and home:
        return await route_stop()
    if path in ("/mute", "/unmute") and home:
        return route_mute(path)
    if (path == "/talk" or path.startswith("/talk/")) and home:
        return await route_talk(path)
    if path in ("/always", "/always/on", "/always/off") and home:
        return route_always(path)
    if path in ("/voice", "/voice/elevenlabs", "/voice/local") and home:
        return route_voice(path)
    if path == "/activity" and local:
        return route_activity(q)
    if path in ("/phone", "/phone/text", "/phone/note", "/speak") and (home if path == "/phone" else local) \
            and not phone_keyed(request):
        return route_wrong_key()
    if path in ("/dictate", "/dictating") and not (local and phone_keyed(request)):
        return route_wrong_key()
    if path == "/dictating":
        return await route_dictating(q)
    if path == "/phone" and home:
        return await route_phone(q)
    if path == "/phone/text" and local:
        return await route_phone_text(q)
    if path == "/phone/note" and local:
        return route_phone_note(q)
    if path == "/speak" and local:
        return await route_speak(q, qs)
    if path == "/routines" and home:
        return await route_routines()
    if path == "/health":
        return route_health()
    return None


async def handler(ws):
    if ws.request.path.partition("?")[0] == "/dictate":
        await dictate(ws)
        return
    if ws.request.path.startswith("/events"):
        # A popup: it says whether its computer is playing sound, how its overlay stands (Windows),
        # and what was switched there.
        viewers.add(ws)
        try:
            await ws.send(json.dumps({"type": "hello", "cubes": len(cubes), **snapshot(),
                                      "muted": mute.muted, "elevenlabs": eleven.on, "talk": talk_mode.mode,
                                      "always": listen_always.on, "light": light_on()}))
            async for msg in ws:
                try:
                    d = json.loads(msg)
                except (ValueError, TypeError):
                    continue
                if d.get("type") in ("mute", "unmute"):
                    set_muted(d["type"] == "mute", "popup")
                elif d.get("type") == "voice":
                    if eleven.set(bool(d.get("elevenlabs")), "popup") and eleven.on:
                        spawn(eleven.warm())
                elif d.get("type") == "talk" and d.get("mode") in talk.MODES:
                    spawn(switch_talk(d["mode"], "popup"))
                elif d.get("type") == "always" and isinstance(d.get("on"), bool):
                    set_always(d["on"], "popup")
                elif d.get("type") == "audio":
                    set_computer_audio(ws, str(d.get("machine", "computer"))[:40], bool(d.get("playing")))
                elif d.get("type") == "overlay":
                    set_overlay_state(ws, d)
        except websockets.ConnectionClosed:
            pass
        finally:
            viewers.discard(ws)
            overlays.pop(ws, None)
            if computers.pop(ws, None) is not None:
                tell_computer_audio()
        return
    session = CubeSession(ws)
    cubes.add(session)
    await session.send(type="computer_audio", playing=computer_playing(), machines=playing_machines())
    await session.send(type="mute", muted=mute.muted)
    try:
        await session.run()
    finally:
        cubes.discard(session)
        if session.light:
            broadcast(type="light", on=light_on())
        log.info("%s disconnected: %s", "ear" if session.ear else "cube", session.device)


async def main():
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    for c in pool:
        await c.start()
        spawn(c.keep_warm())
    # The directed judge reads the words of most wakes before anything chimes: kept warm.
    await gatekeeper.start()
    for judge in (gatekeeper.spares, speech_gate.judge, bargein.judge, repeats.judge):
        spawn(judge.keep(log))
    # The fast path: the quick voice and its judges started ahead, the live picture kept fresh,
    # and the jobs that take long work off the spoken turn.
    for part in (responder, quick_check, splitter):
        if part is not None:
            spawn(part.spares.keep(log))
    if live is not None:
        spawn(keep_live())
    if jobs is not None:
        start_jobs(job_report)
        phone_pickup()
    if chats is not None:
        start_chats()
    if _missing:
        log.error("running without part of the fast path: %s", "; ".join(_missing))
    seed_repeats()
    phone_key()
    synthesize("Ready.")
    if SPEAKER:
        try:
            voiceprint.check(np.zeros(RATE, dtype=np.float32) + 0.01 * np.random.default_rng(0).standard_normal(RATE))
            log.info("speaker check: %s", json.dumps(voiceprint.status()))
        except Exception:
            log.exception("speaker check could not start; every wake passes")
    for job in (eleven.refresh_quota(), talk_upkeep(), always_upkeep(), eleven.warm(), warm_phone_lines(),
                keep_in_sync(), late_worker()):
        spawn(job)
    async with serve(handler, HOST, PORT, process_request=health, max_size=None, ping_interval=PING_INTERVAL,
                     ping_timeout=PING_TIMEOUT, write_limit=WRITE_LIMIT,
                     # /say waits for the news check and the speech gate before it answers.
                     open_timeout=90):
        log.info("listening on %s:%d, voice %s at %d Hz; elevenlabs %s (%s, %s, key %s)", HOST, PORT, VOICE, TTS_RATE,
                 "on" if eleven.on else "off", eleven_tts.VOICE_NAME, eleven_tts.MODEL,
                 "present" if eleven_tts.KEY else "missing")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
