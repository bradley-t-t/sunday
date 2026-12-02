#!/usr/bin/env python3
"""The voice brain on the Pi. Everything runs here except Claude itself.

One websocket per device: a cube, or a computer's ear (hello "role":"ear"). The device sends
16 kHz mono s16le PCM as binary frames and small JSON control messages. This side finds the end
of the utterance with Silero VAD, transcribes it with Parakeet TDT, streams it through a
long-lived Claude Code session (the Pi's own login), and speaks each sentence as soon as Claude
finishes writing it: in ElevenLabs' voice while that mode is on (ElevenTTSService.py), otherwise with
Kokoro, or a Piper voice when VOICE_TTS names one.

Device -> server: {"type":"hello","device","role","away","idle","hw_muted","resume"}. "resume":
                 {"boot":..,"have":n} after a dropped link is the last sentence it holds whole:
                 everything after it is sent again, from that sentence on.
                 {"type":"wake","word","sure","prob","level","echo","by","preroll","idle"} start
                 listening (word false: a follow-up window). While it speaks, a barge-in ducks
                 rather than cuts it until BargeInService.py has decided.
                 <binary PCM>               mic audio, between wake and stop_listening, and between
                                            ear on and off
                 {"type":"ear","on":bool}   it streams its mic with no wake word: while it talks,
                                            when what is said over it is decided here (stopped,
                                            corrected, or left to finish unanswered), and while it
                                            is the device listening all the time
                 {"type":"preroll","pcm"}   the Mac's wake word itself, once its wake is cleared
                 {"type":"light","on":bool} its ring lit (listening, thinking, speaking) or dark
                 {"type":"playing","on":bool}  its speaker heard in the room, echo tail included
                 {"type":"stopped","by"}    it went quiet on "stop" or its button
                 {"type":"presence","away","idle"}, {"type":"hw_mute","muted"}, {"type":"unmute"}
Server -> device: {"type":"stop_listening"}  the utterance is over, close the mic
                 {"type":"speak_start","rate":48000} <binary PCM ...> {"type":"speak_end"}
                 {"type":"sentence","text":..,"seq":n,"boot":..} before each clause's audio,
                 {"type":"clause_end","seq":n} after each clause's audio, and
                 {"type":"sentence_end","seq":n} once the whole sentence n has been sent
                 {"type":"stop_audio"}      drop whatever is queued for the speaker
                 {"type":"duck","on":bool}  play quieter while someone talks over it, or back to full
                 {"type":"listen"}          open the mic again without a wake word
                 {"type":"idle"}            nothing more is coming for this turn
                 {"type":"verify","hold","words"}  hold a wake's chime, ring and overlay until
                                            {"type":"speech"}: the words (and, holding, the voice)
                 {"type":"go","hold"}, {"type":"standdown","why"}  a Mac wake goes ahead or yields
                 {"type":"always","on"}, {"type":"mute","muted"},
                 {"type":"computer_audio","playing","machines"}, {"type":"error","text"}
Server -> popup (/events): "hello" on connect, with "active", "live", "playing", "devices", "chats",
                 "mind", "muted", "elevenlabs", "talk", "always" and "light".
                 Every event about one question or announcement carries its "id": listening,
                 partial, status, heard, reply (spoken text only), speaking, done, spoken (its
                 audio has finished playing), and announce. An "idle" with no id means nothing is
                 in progress. "listening" and "speaking" carry "device" and "ear"; "listening"
                 also "followup". "status" carries "kind": thinking, tool, filler or retry. An
                 interrupted "done" carries "cause", a command's "done" its "command".
                 {"type":"task","state":"start"|"update"|"end","id","kind","label","status"} one
                 item of work in progress: a question, a relayed message, a new chat, a
                 transcript search.
                 {"type":"sync","active","live","playing","devices","chats","mind"} every
                 SYNC_EVERY seconds: the queue as it really is, the cards still in progress and
                 the ones still being heard. The popup lets go of anything not in them, so a lost
                 "done" or "end" can never leave one stuck. "devices": the cubes and ears
                 connected and the cubes whose mute button is on.
                 {"type":"light","on"}      any cube's ring is lit
                 {"type":"overlay","on","by"}  "overlay on" or "off" said to Sunday: the Windows
                 popup draws nothing while off, and holds back over a game unless on.
                 {"type":"canvas","id","title","subtitle","question","said","source","partial",
                 "blocks"} the detail of an answer, full screen (CanvasService.py has the blocks); nothing
                 in it is spoken. {"type":"canvas_close","id","by"} takes it down on every screen.
                 {"type":"chats","chats":[{"id","title","status","since","at"}]} every Claude
                 chat on the owner's machines (ChatService.py); status: waiting, working, error or idle.
                 {"type":"mind","mind":{"mood","doing","thought","lately"}} what Sunday looks into
                 on its own (RhythmService.py).
                 {"type":"voice","elevenlabs"}, {"type":"talk",..}, {"type":"always","on"},
                 {"type":"mute","muted"} when a mode changes.
Popup -> server: {"type":"audio","machine","playing"} whether its computer is playing sound.
                 {"type":"overlay","machine","shown","game","off","gameOn"} the Windows popup's
                 overlay, on connect and on every change; in /health as "overlay".
                 {"type":"react","id","how":"more"|"less"} the user's answer to one of Sunday's thoughts.
                 {"type":"canvas_closed","id","by"} closed there (Esc, a click, the button);
                 {"type":"canvas_state","id","machine","shown","why","reopened"} where it landed
                 or was held back.
                 {"type":"mute"|"unmute"}, {"type":"voice","elevenlabs"}, {"type":"talk","mode"},
                 {"type":"always","on"} switch a mode.
HTTP (health()), from this machine: /say, /late, /ask, /show, /activity, /jobs/*, /enroll,
                 /phone/text, /phone/note, /speak, /routines/chat, /routines/delete. From the home
                 network: /phone, /stop, /mute, /unmute, /talk[/<mode>], /always[/on|/off],
                 /voice[/elevenlabs|/local], /chats, /chats/history, /chats/log, /routines,
                 /routines/log, /mind. From anywhere: /health.
                 GET /activity?state=start|update|end&id=..&kind=..&label=..&status=..&pid=..  an
                 item belongs to the question whose Claude process started it and ends with that
                 question, however it ends; any item ends when its reporting process dies.
                 GET /late?about=..&text=..&asked=..  a lookup that answered after its question
                 was answered: said on its own, briefly, once the speaker can hear it (the late answers).
                 GET /show?spec=<canvas JSON> | ?md=<markdown>&title=.. | ?close=1  a canvas on
                 the owner's screen from any of the owner's sessions; it answers with the screens it reached.
"""

import asyncio
import base64
import contextlib
import hmac
import http
import importlib
import io
import itertools
import json
import logging
import os
import random
import re
import secrets
import sqlite3
import sys
import threading
import time
import wave
from collections import OrderedDict, deque
from pathlib import Path
from urllib.parse import parse_qs

import numpy as np
import sherpa_onnx
import soxr
import websockets
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response
from websockets.protocol import State
import websockets.http11

# A /show canvas arrives in its request line, which websockets caps at 8 KB by default.
websockets.http11.MAX_LINE_LENGTH = max(websockets.http11.MAX_LINE_LENGTH, 1 << 18)

from services.barge_ins import BargeInService as bargein
from utils.replies import BrevityUtility as brevity
from services.canvases import CanvasService as canvases
from services.claude_sessions import ClaudeCLIService as claude_cli
from services.voices import ElevenTTSService as eleven_tts
from services.conversations import HistoryService as history
from services.memories import MemoryService as memory
from services.utterances import NonspeechService as nonspeech
from services.outputs import OutboxService as outbox
from services.pronunciations import PronunciationService as pronounce
from services.repeats import RepeatGuardService as repeats
from constants.profiles import MTOAConfig as mtoa_config
from services.speakers import SpeakerIDService as speaker_id
from services.speech_gates import SpeechGateService as speech_gate
from utils.spoken_forms import SpokenFormUtility as spoken
from services.modes import TalkModeService as talk
from services.answers import FastAnswerService as fast
from utils.spoken_forms.SpokenFormUtility import brief
from constants.servers.ServerConstants import HAIKU, HAIKU_DATED, LOG_FORMAT, SONNET, VOICE_PORT_DEFAULT
from utils.files.FileUtility import read_json, write_json
from utils.texts.TextUtility import clock, sentences
from utils.environments.EnvironmentUtility import env_flag, env_float, env_int, env_str

# The fast path's own parts. One that fails to import is logged at start and the turn goes on
# without it: a deploy that left one behind costs speed, never Sunday's voice.
_missing = []


_MODULES = {"instant": "services.answers.InstantAnswerService", "live": "services.pictures.LivePictureService",
            "jobs": "services.jobs.JobService", "turn_end": "services.utterances.TurnEndService",
            "split": "services.splits.SplitService", "followups": "services.follow_ups.FollowUpService",
            "chats": "services.chats.ChatService", "rhythm": "services.rhythms.RhythmService",
            "routines": "services.routines.RoutineService"}


def _optional(name: str):
    try:
        return importlib.import_module(_MODULES.get(name, name))
    except Exception as e:
        _missing.append(f"{name} ({e})")
        return None


instant, live, jobs, turn_end, split, followups, chats, rhythm, routines = map(
    _optional, ("instant", "live", "jobs", "turn_end", "split", "followups", "chats", "rhythm", "routines"))

_render = mtoa_config.render

from constants.voices.VoiceConfig import (
    _spawn_ended, AT_COMPUTER, AT_IT_NOW, AUDIO_GATE, BOOT, CUBE_EAR_TAIL, DATA, DIRECTED_MODEL, EAR_CUBE_BEFORE,
    EAR_CUBE_LISTENING, EAR_FIRE_LAG, EAR_LATE_CUBE, EAR_WAIT, ECHO_LAG, END_SILENCE, ENROLL_ASK, FILLER,
    FILLER_AFTER, FOLLOWED_UP, FOLLOWUP, FOLLOWUP_WINDOW, GATE_CLASSIFY, GATE_MIN_WORDS, GATE_RETRIES, HERE, HOST,
    KOKORO, last_turn, LATE_HERE, LATE_KEEP, LATE_LISTEN_GRACE, LATE_QUIET, LATE_TRIES, LATE_TURN_WAIT, log,
    MAX_UTTERANCE, MIC_SETTLE, MODEL, MODELS, NAME_WAIT_S, NO_SPEECH_RETRY_DB, NO_SPEECH_TIMEOUT, NOTES_MODEL,
    OTHER_MIC_WAIT, OUT_RATE, OVER, OVER_AUDIO_GATE, OVER_CUE_HOLD, OVER_DUCK_DB, OVER_END_SILENCE, OVER_KEEP,
    OVER_LOUD_HOLD, OVER_MAX, OVER_PAD, OVER_PARTIAL_EVERY, OVER_TAIL, OVER_VAD_GAIN, OVER_WINDOW, OWN_PLAYBACK_DB,
    OWN_TAIL, PARTIAL_EVERY, PING_INTERVAL, PING_TIMEOUT, PORT, QUICK_MODEL, RATE, RESPONDER, RESUME_WAIT,
    SESSION_IDLE, spawn, spawned, SPEAKER, SPEAKER_AT_IT, SPEAKER_BARGE_SLACK, SPEAKER_EARLY_S, SPEAKER_HIS,
    SPEAKER_NOT_HIS, SPOKEN_WORD_CAP, started_at, THREADS, TTS_CLAUSES, TTS_THREADS, TURN_CHECK, UNNAMED_CLOSE_S,
    VAD_THRESHOLD, VOICE, VOICE_SID, VOICE_SPEED, VOICE_THINKING, WORD_CHECK_S, WORDS_DONE_S, WRITE_LIMIT)


from services.voices.VoiceModelService import (
    ACK_OPENER, asr, chat_rules, clauses, decode, EMOJI, fold_notes, go_on, HEAVY, keep_heard, keep_heard_warned,
    level, load_asr, load_tts, NARRATION, new_vad, notes, pause_between, PAUSE_CLAUSE, PAUSE_COMMA, PAUSE_SENTENCE,
    QUIET, quiet_tail, SENTENCE_END, SESSION_LINE, speakable, STARTED_CHAT, synthesize, take_speakable, transcribe,
    transcribe_scored, transcribe_timed, tts, TTS_GAIN, TTS_PEAK, TTS_RATE, turn_ender, voice_rules,
    voiceprint)

# Every model process (the sessions, the judges, the spares, the jobs) runs niced below the
# server: starting one takes a core for a second or two, and the speaker's words are read first.
CHILD_NICE = env_int("VOICE_CHILD_NICE", 10)
_exec = asyncio.create_subprocess_exec


async def _below(program, *args, **kw):
    if CHILD_NICE and os.path.basename(str(program)) == "claude":
        return await _exec("nice", "-n", str(CHILD_NICE), program, *args, **kw)
    return await _exec(program, *args, **kw)


asyncio.create_subprocess_exec = _below


ElevenFail = eleven_tts.ElevenFail
eleven = eleven_tts.ElevenLabs(DATA / "voice_mode.json", OUT_RATE, lambda on: broadcast(type="voice", elevenlabs=on))
kokoro = {"busy": 0}     # clauses the local voice is making right now

from services.outputs.SpeechOutService import (
    _qids, _send_viewer, _seqs, _turns, active, broadcast, gate_log, guard, he_is_away, heard_on, in_progress,
    late_add, late_busy, late_find, late_hold, late_items, late_join, late_moment, late_play, late_ready, late_same,
    late_targets, late_worker, LateItem, log_said, lookups_out, new_qid, open_ears, precheck, queued, recorded,
    REPEAT_LOCK, repeat_refused, REPLIES, SPEECH_LOG, speech_log, SPEECH_LOG_KEEP, SPEECH_LOG_MAX, talk_brains,
    talk_mode, talk_note, TURNS_DOWN, utterance, vet_line)
convo = talk.Conversation(log)
TALK_TOOL_WAIT = env_float("VOICE_TALK_TOOL_WAIT", 45)   # past this, Claude's answer is said when it lands

# Always listening (talk.Always): one device keeps its mic open while it is quiet, as it does
# while it talks, and what the speaker says there is listened to like a follow-up window. Which device:
# where the speaker showed up last (always_device); never two at once, so nothing is answered twice.
listen_always = talk.Always(DATA / "always_listen.json", log)
ALWAYS_STICKY = env_float("VOICE_ALWAYS_STICKY", 600)
ALWAYS_AT_MAC = env_float("VOICE_ALWAYS_AT_MAC", 900)   # used this recently: the speaker is at it
ALWAYS_PAD = 0.4             # kept from before the speech it heard, so the first word is whole
ALWAYS_SCORE_S = 1.0         # heard this much, its voice is scored before anything else is spent on it
last_spoke_to = {"device": "", "at": 0.0}
always_state = {"dev": None}

from services.devices.CubeRegistryService import (
    arb, Arbiter, at_it_now, computer_playing, computers, cubes, cubes_hearing, cubes_listening, home_cubes,
    keep_over, light_on, orphans, others_listening, others_saying_trigger, over_claim, over_claims, over_live,
    OVER_SAVED, over_woken, overlay_line, overlays, playing_machines, said_around, said_lately, said_to_sunday,
    set_computer_audio, set_overlay_state, sounding, speakers, SUNDAY_FIRST, tell_computer_audio, TRIGGER_SAID,
    viewers, words_past_name)


def always_device():
    """The one device listening all the time now, or None: where the speaker showed up last - the
    device last talked to, within ALWAYS_STICKY, or the computer last typed or pointed at,
    within ALWAYS_AT_MAC, whichever was later - and with neither, a home cube while the speaker is home.
    Never a cube while the speaker is away. Typing at the Mac after talking to the cube moves it to the Mac,
    where the speaker is."""
    if not listen_always.on or muted:
        return None
    live = [c for c in cubes if c.is_open() and c.successor is None and not c.hw_muted]
    away = he_is_away()
    now = time.time()
    signs = []
    spoke_ago = time.monotonic() - last_spoke_to["at"]
    if spoke_ago < ALWAYS_STICKY:
        signs += [(now - spoke_ago, c) for c in live if c.device == last_spoke_to["device"]]
    signs += [(c.used_at, c) for c in live if c.ear and now - c.used_at < ALWAYS_AT_MAC]
    for _, c in sorted(signs, key=lambda x: -x[0]):
        if c.ear or not away:
            return c
    home_cubes = [c for c in live if not c.ear]
    return home_cubes[0] if home_cubes and not away else None


async def always_upkeep():
    """Tell each device whether it is the one listening all the time, whenever that changes."""
    while True:
        try:
            want = always_device()
            if want is not always_state["dev"]:
                log.info("always listening: %s", want.device if want else "nobody (" + (
                    "off" if not listen_always.on else "muted" if muted else "no device he is at") + ")")
                always_state["dev"] = want
            for c in list(cubes):
                on = c is want
                if c.always_sent != on and c.is_open():
                    c.always_sent = on
                    await c.send(type="always", on=on)
        except Exception:
            log.exception("always listening upkeep")
        await asyncio.sleep(2)


def set_always(on: bool, by: str) -> bool:
    changed = listen_always.set(on, by)
    if changed:
        broadcast(type="always", on=listen_always.on)
    return changed


def always_status() -> dict:
    dev = always_state["dev"]
    return {"on": listen_always.on, "device": dev.device if dev else None}


async def talk_upkeep():
    """A talk brain's session lasts as long as the conversation: closed once nothing has gone
    through it for TALK_IDLE, or when the mode moves off it."""
    while True:
        await asyncio.sleep(30)
        for name, brain in talk_brains.items():
            if brain.is_open() and (name != talk_mode.mode or time.time() - brain.last_used > talk.TALK_IDLE):
                await brain.close("idle" if name == talk_mode.mode else "not the talk mode now")


async def switch_talk(mode: str, by: str) -> dict:
    """Switch the talk mode by voice, the popup or /talk/<mode>: the status, and why the brain
    can't be had yet, if it can't."""
    changed = talk_mode.set(mode, by)
    for name, brain in talk_brains.items():
        if name != mode and brain.is_open():
            await brain.close("switched to " + mode)
    why_not = "" if mode == "local" else await talk_brains[mode].check()
    if changed:
        broadcast(type="talk", **talk_status())
    return {**talk_status(), "changed": changed, "why_not": why_not or None}


def talk_status() -> dict:
    brain = talk_brains.get(talk_mode.mode)
    return {"mode": talk_mode.mode, "conversation": convo.status(),
            "brain": None if brain is None else {"open": brain.is_open(), "unavailable": brain.unavailable() or None}}


async def tts_stream(text: str, sentence: str | None = None, at: int = 0, before: str = ""):
    """One clause as 48 kHz audio chunks: ElevenLabs while it is on, a slow or busy start tried
    once more, otherwise the local voice in one piece. A fallback is never spoken about, only logged.
    Each voice is handed the clause through the pronunciation pass for that voice, read
    against the whole sentence it was cut from; ElevenLabs is also given the words around it
    (before is the sentence said just ahead of this one)."""
    why = eleven.unavailable()
    if not why:
        ahead = " ".join(filter(None, [before, sentence[:at] if sentence else ""])).strip()[-400:]
        behind = (sentence[at + len(text):] if sentence else "").strip()[:400]
        try:
            async for pcm in eleven.clause(pronounce.respell(text, "eleven", sentence, at),
                                           pronounce.respell(ahead, "eleven"), pronounce.respell(behind, "eleven")):
                yield pcm
            return
        except ElevenFail as e:
            why = str(e)
            if e.started:
                # Part of the clause already played; repeating it in another voice would be worse.
                log.info("elevenlabs failed mid-clause (%s): %s", why, text[:80])
                return
    if why != "off":
        eleven.fell_back(why, text)
    kokoro["busy"] += 1
    try:
        pcm = await asyncio.get_running_loop().run_in_executor(
            None, synthesize, pronounce.respell(text, "kokoro", sentence, at))
    finally:
        kokoro["busy"] -= 1
    yield pcm


prefetched: dict = {}     # the voice of an answer's first sentence, made while the gate checks it


def prefetch_voice(said: str):
    """Start making the voice for a sentence before it is cleared to be said, so the speaker has
    it the moment the gate passes it. Only ElevenLabs, whose
    whole sentence is one request (speak() cuts Kokoro into clauses). A sentence the gate
    refuses is dropped unheard."""
    if not said or said in prefetched or eleven.unavailable():
        return
    for k in [k for k, (at, _) in prefetched.items() if time.monotonic() - at > 30]:
        prefetched.pop(k)[1].cancel()

    async def make():
        return [pcm async for pcm in tts_stream(said, said, 0, "")]
    prefetched[said] = (time.monotonic(), asyncio.ensure_future(make()))


def drop_prefetch(said: str):
    if said and (got := prefetched.pop(said, None)):
        got[1].cancel()


async def prefetched_stream(said: str):
    """The voice prefetch_voice made for this sentence, as tts_stream would give it, or nothing."""
    _, made = prefetched.pop(said)
    try:
        for pcm in await made:
            yield pcm
    except Exception as e:
        log.info("prefetched voice failed (%s); making it again: %s", e, said[:80],
                 exc_info=not isinstance(e, ElevenFail))
        async for pcm in tts_stream(said, said, 0, ""):
            yield pcm


def first_said(answer: str, heard: str) -> str:
    """The first thing release() will hand the speaker for this answer, as speak() voices it."""
    text, _ = brief((answer or "").strip(), heard)
    lead, _ = take_speakable(text, True)
    chunk = voice_rules(lead, True)
    return spoken.form(speakable(chunk)) if chunk else ""


# Sunday acts without asking the owner first. Every send, payment, deletion or new piece of work it
# starts passes ActionGateService.py as it runs: a hook on each of its sessions' commands, told which
# session it is by SUNDAY_THREAD, that reads whose question the session is answering from TURNS
# and decides as the owner would.
TURNS = DATA / "turns"
TURNS.mkdir(parents=True, exist_ok=True)
GATE_SETTINGS = DATA / "action_gate_settings.json"
turn_who: dict = {}      # question id -> whose words they were and how they came (note_turn)
_thread_names = itertools.count()


def gate_settings() -> str:
    """The whole of a voice session's settings. Its sessions read no user settings at all
    (--setting-sources ""): those are for the owner's coding sessions, and their hooks would slow every
    spoken answer. What a voice session needs is here: action_gate in front of its commands, and
    JobService.py's hook, which keeps a spoken turn short by sending real work to a job."""
    pre = [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": f"{sys.executable} {HERE / 'services' / 'actions' / 'ActionGateService.py'} hook", "timeout": 150}]}]
    if jobs is not None:
        pre.append(jobs.voice_hook(sys.executable))
    text = json.dumps({"hooks": {"PreToolUse": pre}})
    if not GATE_SETTINGS.exists() or GATE_SETTINGS.read_text() != text:
        GATE_SETTINGS.write_text(text)
    return str(GATE_SETTINGS)


def note_turn(qid: str, **who):
    """Whose words question `qid` was and how they came (source voice, phone or typed; for a
    voice, the voiceprint's verdict on it), for the gate to read while the turn runs."""
    turn_who[qid] = who
    while len(turn_who) > 64:
        turn_who.pop(next(iter(turn_who)))


def whose_voice(spk: dict, action: str) -> str:
    """Whose voice a question was in, for anything its answer sends, pays or deletes: "pass" when
    plainly the owner's; "reject" when plainly not (under the line and no more like the owner than the loudest
    of the other voices it has measured, the TV and its own among them); and "borderline" for the
    stretch between, which the reviewer weighs with what was said. Stopping something the owner asked
    for is a failure too, so being under the owner's 2nd percentile alone is not "not the owner"."""
    if spk.get("verdict") == "accept":
        return "pass"
    if action != "reject":
        return "borderline"
    sc, others = spk.get("score"), voiceprint.state.get("impostor_max")
    if sc is None or others is None or sc < others + 0.05:
        return "reject"
    return "borderline"


def write_turn(name: str, qid: str | None):
    """The question session `name` is now answering, where the gate reads it; none at all when
    the session is asked something that is not the owner's question, so nothing stale speaks for the owner."""
    path = TURNS / f"{name}.json"
    if not qid:
        path.unlink(missing_ok=True)
        return
    who = turn_who.get(qid) or {"source": "unknown"}
    heard = who.get("heard", "")
    write_json(path, {"at": time.time(), "qid": qid, **who, "context": just_before(heard) if heard else ""})


class Claude:
    """One long-lived Claude Code process in stream-json mode, with tools and the action gate.
    Kept alive so the first token comes quickly; its own session is the short-term memory."""

    folds = True     # this session's turns feed the long-term notes

    def __init__(self):
        self.proc = None
        self.lock = asyncio.Lock()
        self.last_used = 0.0
        self.owner = None
        self.name = f"t{next(_thread_names)}"   # SUNDAY_THREAD: which turn file is this session's

    def system_prompt(self) -> str:
        prompt = _render((HERE / "constants" / "prompts" / "system_prompt.md").read_text())
        if HERE != Path.home() / "voice-assistant":
            # A copy running from somewhere else (a test beside the live one) uses its own tools.
            prompt = prompt.replace("~/voice-assistant/", f"{HERE}/")
        remembered = notes.text()
        if remembered:
            prompt += ("\n\nWhat you remember from earlier conversations. History only: it says who and what "
                       "matters to him, never what is true now; check any fact at its source before you say "
                       f"it:\n{remembered}")
        return prompt

    async def start(self):
        self.proc = await asyncio.create_subprocess_exec(
            "claude", "-p",
            "--input-format", "stream-json", "--output-format", "stream-json",
            "--include-partial-messages", "--verbose",
            "--model", MODEL, "--setting-sources", "",
            "--permission-mode", "bypassPermissions",
            "--settings", gate_settings(),
            "--append-system-prompt", self.system_prompt(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            cwd=Path.home(), limit=1 << 24,
            env={**os.environ, "SUNDAY_THREAD": self.name, "VOICE_DATA": str(DATA), "VOICE_PORT": str(PORT),
                 "MAX_THINKING_TOKENS": VOICE_THINKING},
        )
        self.last_used = time.monotonic()
        log.info("claude session started")

    async def ensure(self):
        if not self.proc or self.proc.returncode is not None:
            await self.start()

    async def keep_warm(self):
        """Retire an idle session in the background and start the next one at once,
        so a question never waits on a cold start or on the memory fold."""
        while True:
            await asyncio.sleep(60)
            if self.lock.locked():
                continue
            idle = time.monotonic() - self.last_used
            dead = not self.proc or self.proc.returncode is not None
            if dead or idle > SESSION_IDLE:
                async with self.lock:
                    old, self.proc = self.proc, None
                    if old and old.returncode is None:
                        old.stdin.close()
                        try:
                            await asyncio.wait_for(old.wait(), 10)
                        except asyncio.TimeoutError:
                            old.kill()
                    if self.folds:
                        await fold_notes()
                    await self.start()

    async def ask(self, text: str, owner: str | None = None):
        """Yield ("text", delta) as the reply streams, ("tool", name) when it starts using a tool,
        ("tool_use", block) and ("tool_result", block) once each is whole, ("block_end", None), and
        ("message_end", stop_reason) when each assistant message finishes. Abandoning the generator
        mid-reply interrupts the rest, drained before the next question, so a barge-in never
        corrupts the session. `owner` is the question this turn answers: work its tools report
        belongs to it."""
        async with self.lock:
            await self.ensure()
            self.owner = owner
            write_turn(self.name, owner)
            msg = {"type": "user", "message": {"role": "user", "content": stamped(text)}}
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            await self.proc.stdin.drain()
            done = False
            try:
                while True:
                    line = await self.proc.stdout.readline()
                    if not line:
                        raise RuntimeError("claude session ended")
                    m = json.loads(line)
                    if m.get("type") == "stream_event":
                        ev = m["event"]
                        if ev.get("type") == "content_block_delta" and ev["delta"].get("type") == "text_delta":
                            yield "text", ev["delta"]["text"]
                        elif ev.get("type") == "content_block_stop":
                            yield "block_end", None
                        elif ev.get("type") == "content_block_start" and ev["content_block"].get("type") == "tool_use":
                            yield "tool", ev["content_block"].get("name", "")
                        elif ev.get("type") == "message_delta" and ev.get("delta", {}).get("stop_reason"):
                            yield "message_end", ev["delta"]["stop_reason"]
                    elif m.get("type") == "assistant":
                        # The whole message once written: what each tool was actually asked to do.
                        for block in (m.get("message") or {}).get("content") or []:
                            if isinstance(block, dict) and block.get("type") == "tool_use":
                                yield "tool_use", block
                    elif m.get("type") == "user":
                        for block in (m.get("message") or {}).get("content") or []:
                            if isinstance(block, dict) and block.get("type") == "tool_result":
                                yield "tool_result", block
                    elif m.get("type") == "result":
                        done = True
                        if m.get("is_error"):
                            raise RuntimeError(str(m.get("result"))[:300])
                        return
            finally:
                self.owner = None
                self.last_used = time.monotonic()
                if not done and self.proc and self.proc.returncode is None:
                    spawn(self.drain())

    async def drain(self):
        """Interrupt whatever the session is doing, then wait for its result line."""
        if self.proc and self.proc.returncode is None:
            req = {"type": "control_request", "request_id": f"int-{time.time_ns()}",
                   "request": {"subtype": "interrupt"}}
            self.proc.stdin.write((json.dumps(req) + "\n").encode())
        async with self.lock:
            while self.proc and self.proc.returncode is None:
                line = await self.proc.stdout.readline()
                if not line or json.loads(line).get("type") == "result":
                    return


# A small pool, so a new question never waits behind a lookup that is still running.
pool = [Claude() for _ in range(THREADS)]
for extra in pool[1:]:
    extra.folds = False
inflight: dict = {}      # question -> when it was asked, while a thread is still on it


def free_thread() -> Claude:
    return next((c for c in pool if not c.lock.locked()), pool[0])


# What `claude` says when the account's usage limit is used up.
CLAUDE_LIMIT = re.compile(r"hit your (?:[\w-]+ ){0,2}limit|usage limit (?:reached|hit|exceeded)"
                          r"|reached your (?:[\w-]+ ){0,2}(?:usage )?limit|out of (?:extra )?usage", re.I)
# The truck (car/ in this repo, run from ~/sunday-car): its commands and its status.
SUNDAY_CAR = Path(env_str("VOICE_SUNDAY_CAR", str(Path.home() / "sunday-car")))
by_code: set = set()     # questions answered without Claude (the truck, the limit line): the gate has no judge for them
# Once Claude refuses for its limit, questions get limit_line() straight away until the reset
# time the refusal names (or five minutes, when it names none), so each one skips the refusal
# round trip. No other model answers in Claude's place.
claude_limited = {"until": 0.0, "why": "", "named": False}
LIMIT_RESETS = re.compile(r"resets\s+(?:(?:at\s+)?([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(?:at\s+)?)?"
                          r"(\d{1,2})(?::(\d\d))?\s*([ap]m)", re.I)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def limit_reset(text: str, base: float):
    """When a refusal ("... resets Nov 12, 6pm (America/Chicago)") says the limit ends, as a
    timestamp in this host's local time (Chicago, as Claude says it), or None."""
    m = LIMIT_RESETS.search(text or "")
    if not m:
        return None
    mon, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0)
    t = time.localtime(base)
    try:
        if mon and mon.lower()[:3] in _MONTHS:
            month = _MONTHS.index(mon.lower()[:3]) + 1
            at = time.mktime((t.tm_year, month, int(day), hour, int(minute or 0), 0, 0, 0, -1))
            if at < base - 180 * 86400:
                at = time.mktime((t.tm_year + 1, month, int(day), hour, int(minute or 0), 0, 0, 0, -1))
        else:
            at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, int(minute or 0), 0, 0, 0, -1))
            if at <= base:
                at += 86400
    except (OverflowError, ValueError):
        return None
    return at


def note_limit(why: str):
    now = time.time()
    reset = limit_reset(why, now)
    named = reset is not None and reset > now
    until = min(reset, now + 8 * 86400) if named else now + 300
    claude_limited.update(until=until, why=why, named=named)


def limit_line() -> str:
    """What Sunday says while Claude's usage limit is hit: that it is, and when it resets if the
    refusal said."""
    if not claude_limited.get("named"):
        return "Claude's usage is used up right now. Ask me again in a few minutes."
    at = time.localtime(claude_limited["until"])
    hour = time.strftime("%I", at).lstrip("0") + ("" if at.tm_min == 0 else time.strftime(":%M", at))
    when = f"{hour} {'AM' if at.tm_hour < 12 else 'PM'}"
    if time.strftime("%Y%m%d", at) != time.strftime("%Y%m%d"):
        when = f"{time.strftime('%A', at)} at {when}"
    return f"Claude's usage is used up until {when}."


_car = None


def truck_intent(heard: str) -> str:
    """The truck command in what the speaker said ("start", "lock", "status" ...), or "": the
    gateway's own reading (sunday-car/CarGateway.py), so the phone and the house agree."""
    global _car
    if _car is None:
        _car = False
        try:
            import importlib.util
            # CarGateway.py imports its neighbours (briefing, truck) by name, so its folder
            # has to be on the path or the import fails and every truck question goes to a model.
            if str(SUNDAY_CAR) not in sys.path:
                sys.path.append(str(SUNDAY_CAR))
            gateway = SUNDAY_CAR / "CarGateway.py"
            # Fallback for a Pi whose car folder hasn't been deployed yet; remove after the next release.
            if not gateway.exists():
                gateway = SUNDAY_CAR / "car_gateway.py"
            spec = importlib.util.spec_from_file_location("CarGateway", gateway)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _car = mod
        except (ImportError, OSError, SyntaxError) as e:
            log.warning("truck: CarGateway.py could not be loaded, so truck questions go to a model: %s: %s",
                        type(e).__name__, e)
        except Exception:
            log.exception("truck: CarGateway.py could not be loaded, so truck questions go to a model")
    return _car.truck_intent(heard) if _car else ""


async def run_truck(action: str) -> str:
    """TruckService.py's sentence for one action. It signs in with the vault's login itself."""
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(SUNDAY_CAR / "services" / "trucks" / "TruckService.py"), action,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 60)
        if err.strip():
            log.warning("truck: %s wrote to stderr: %s", action, err.decode(errors="replace").strip()[-2000:])
        said = json.loads(out.decode().strip().splitlines()[-1]).get("say", "")
    except (OSError, asyncio.TimeoutError, ValueError, IndexError) as e:
        log.warning("truck: %s failed: %s", action, f"{type(e).__name__}: {e}"[:200])
        said = ""
    except Exception:
        log.exception("truck: %s failed", action)
        said = ""
    log.info("truck: %s -> %r", action, said)
    return said or "I couldn't reach the truck."


timers: set = set()      # timers the speaker set, each a task that says its line when it rings


def _instant(heard: str):
    """InstantAnswerService.py's answer to heard, or None. "What did you say?" and "Did you get my last
    message?" are answered from the conversation's record."""
    return instant.about_talk(heard, turns_since(1800)) or instant.answer(heard, data_dir=DATA)


def code_answers(heard: str) -> bool:
    """InstantAnswerService.py answers this on its own."""
    if instant is None:
        return False
    try:
        return bool(_instant(heard))
    except Exception:
        log.exception("whether code answers this could not be read; a model answers")
        return False


def instant_answer(heard: str, qid: str) -> str:
    """The answer code gives with no model (InstantAnswerService.py): the time, the date, arithmetic, a unit,
    the weather from the live picture, a timer. "" when it isn't one of those. Code read it from
    the clock or a fresh source, so like the truck it needs no judge (by_code)."""
    if instant is None:
        return ""
    try:
        got = _instant(heard)
    except Exception:
        log.exception("instant answer failed; the model answers instead")
        return ""
    if not got or not got.get("say"):
        return ""
    by_code.add(qid)
    say = got["say"]
    if got.get("cancel_timers"):
        running = [t for t in timers if not t.done()]
        if got.get("label"):
            running = [t for t in running if getattr(t, "label", None) == got["label"]]
        if not running and got.get("say_if_none"):
            say = got["say_if_none"]
        for t in running:
            t.cancel()
    if (timer := got.get("timer")) and timer.get("seconds"):
        async def ring(seconds: float, line: str):
            await asyncio.sleep(seconds)
            log.info("timer: %s", line)
            late_add(LateItem(new_qid(), line, line, "say", time.time(), "a timer he set"))
        t = spawn(ring(float(timer["seconds"]), timer.get("line") or "Your timer is done."))
        t.label = timer.get("label")
        timers.add(t)
        t.add_done_callback(timers.discard)
    log.info("instant (%s): %r -> %r", got.get("kind"), heard[:80], say)
    return say


async def brain(thread: Claude, prompt: str, qid: str, tools: list, uses: dict, on=None) -> str:
    """Run one message through a Sunday session and return its final answer. Only the last
    assistant message of the turn is the answer: text in a message that goes on to call a tool
    describes the lookup and is never spoken. Every tool it runs goes into `tools` with what it
    was asked and what came back, marked ERROR when it failed, by its exit or by what it printed
    (a lookup piped through `tail` exits 0 whatever happened). on(kind, delta, message,
    answered): the caller's view of each event, with the message being written so far."""
    message, final, answered, stopped = "", "", False, False
    # A part of a split request (SplitService.py) is answered by its own words; "heard" stays the whole
    # request, which is what the action check reads.
    who = turn_who.get(qid) or {}
    heard = who.get("part") or who.get("heard", "")
    said = instant_answer(heard, qid) if heard and qid not in by_code else ""
    if said:
        return said
    action = truck_intent(heard) if heard and qid not in by_code else ""
    if action:
        # The truck needs no model: start, stop, lock, unlock and its status are TruckService.py's.
        # Reading it takes the truck a few seconds, so it is a lookup like any other: the
        # waiting line ("Checking the truck.") covers it.
        by_code.add(qid)
        tools.append(f"Bash: {SUNDAY_CAR}/services/trucks/TruckService.py {action}")
        if on is not None:
            on("tool", "", message, False)
        return await run_truck(action)
    if time.time() < claude_limited["until"]:
        by_code.add(qid)
        log.info("brain: Claude's limit is hit (%s): %s gets the limit line", claude_limited["why"][:120], qid)
        return limit_line()
    try:
        async with contextlib.aclosing(thread.ask(prompt, owner=qid)) as deltas:
            async for kind, delta in deltas:
                stopped = stopped or (kind == "message_end" and delta == "refusal")
                message, final, answered = _brain_event(kind, delta, message, final, answered, tools, uses)
                if on is not None:
                    on(kind, delta, message, answered)
    except RuntimeError as e:
        if CLAUDE_LIMIT.search(str(e)):
            # Claude's usage is used up: Sunday says so plainly, and when it comes back.
            note_limit(str(e))
            by_code.add(qid)
            log.info("brain: Claude's limit is hit (%s): %s gets the limit line", str(e)[:120], qid)
            return limit_line()
        # Claude's safeguards ending the turn: the line that claims nothing is said instead.
        if not re.search(r"safeguard|usage polic|refusal", str(e), re.I):
            raise
        log.info("brain: %s was stopped by Claude's safeguards: %s", qid, str(e)[:200])
        return speech_gate.fallback_line()
    if message.strip() and not answered:
        final = message
    if stopped and not final.strip():
        return speech_gate.fallback_line()
    return final


def _brain_event(kind, delta, message: str, final: str, answered: bool, tools: list, uses: dict) -> tuple:
    """One event of a session's reply, folded into (message being written, answer, answered)."""
    if kind == "text":
        message += delta
    elif kind == "tool":
        message = ""
    elif kind == "tool_use":
        inp = delta.get("input") or {}
        what = inp.get("command") or inp.get("query") or inp.get("url") or inp.get("file_path") \
            or inp.get("prompt") or json.dumps(inp)[:300]
        uses[delta.get("id")] = len(tools)
        tools.append(f"{delta.get('name', '?')}: {' '.join(str(what).split())[:400]}")
    elif kind == "tool_result":
        out = delta.get("content")
        if isinstance(out, list):
            out = " ".join(c.get("text", "") for c in out if isinstance(c, dict))
        out = str(out or "")
        i = uses.get(delta.get("tool_use_id"))
        if i is not None:
            tools[i] += (" -> ERROR " if delta.get("is_error") or speech_gate.failed(out) else " -> ") \
                + " ".join(out.split())[:400]
    elif kind == "block_end" and message and not message.endswith(("\n", " ")):
        message += "\n"
    elif kind == "message_end":
        if delta != "tool_use" and message.strip() and not answered:
            answered, final = True, message
        message = ""
    return message, final, answered


LIVE_ENTRY = "Bash: ~/voice-assistant/services/pictures/LivePictureService.py now"


async def reply_check(answer: str, visual, heard: str, tools: list, prog: list, context: str) -> dict:
    """The speech gate over a reply. When the session looked nothing up (the live picture in
    front of the question aside) and only rule E is in question, the quick judge is asked first
    (fast.QuickCheck): settled knowledge, or what the live picture says, is cleared there. Anything it doubts, and everything else, goes to the full judge."""
    said = voice_rules(answer, True)
    if quick_check is not None and not visual and not spoken.machine(said) \
            and all(t.startswith(LIVE_ENTRY) for t in tools):
        flags = speech_gate.prefilter(said, prog, speech_gate.rules_for("reply"))
        if flags == ["E"]:
            block = next((t.split(" -> ", 1)[-1] for t in tools if t.startswith(LIVE_ENTRY)), "")
            qv = await quick_check.verdict((f"What's true right now: {block}\n\n" if block else "") + stamped(heard),
                                           answer)
            if qv["ok"]:
                return {"verdict": "ok", "rule": "", "why": "settled, or from the live picture", "by": "quick judge",
                        "flags": flags, "ms": qv["ms"]}
    return await speech_gate.check(said, heard, tools, prog, "reply", shown=canvas_brief(visual), context=context)


async def gated(answer: str, visual, heard: str, tools: list, qid: str, again, retrying=None,
                voice: bool = False) -> tuple:
    """The speech gate over a reply: nothing is said until it passes. A broken answer goes back
    to the same session with the rule it broke (again(prompt) returns its new answer), twice at
    most, and then only one sentence of what was tried and what comes next. One that breaks the
    rules even then is replaced by a line that claims nothing. Returns (answer, canvas)."""
    if qid in by_code:
        # The truck's own sentence, or the limit line while Claude is out: the gate's judge is
        # Claude, so there is nothing to check it with, and a retry would only ask again.
        return answer, visual
    context = just_before(heard)
    for attempt in range(GATE_RETRIES + 2):
        if not answer.strip():
            if attempt:
                answer = speech_gate.fallback_line()
            break
        prog = in_progress() + lookups_out(tools)
        # Its first sentence's voice is made while the gate decides (prefetch_voice).
        said0 = first_said(answer, heard) if voice else ""
        prefetch_voice(said0)
        verdict = await reply_check(answer, visual, heard, tools, prog, context)
        gate_log(verdict, answer, qid, "reply", attempt, heard, tools, prog)
        if verdict["verdict"] != "broken":
            break
        drop_prefetch(said0)
        if attempt == GATE_RETRIES + 1:
            answer, visual = speech_gate.fallback_line(), None
            gate_log({"verdict": "fallback", "rule": "", "why": "every answer broke the rules", "by": "code",
                      "ms": 0}, answer, qid, "reply", attempt + 1, heard, tools, prog)
            break
        if retrying is not None:
            retrying()
        if attempt < GATE_RETRIES:
            answer, shown = shown_part(await again(speech_gate.retry_prompt(verdict, answer, prog)), qid)
        else:
            answer, shown = shown_part(await again(speech_gate.final_prompt(verdict, answer)), qid)
            answer = speech_gate.first_sentence(answer)
        visual = shown or visual
    return answer, visual


# The quick voice: a small model with no tools that answers what needs no lookup, raced
# against the agent on questions (fast.Responder).
responder = fast.Responder(QUICK_MODEL, lambda: _render(fast.RESPONDER_PROMPT), count=2, reuse=3) if RESPONDER else None
# Its own short check (fast.QuickCheck), so its answer isn't held for the full gate's judge.
quick_check = fast.QuickCheck(QUICK_MODEL, count=2, reuse=4) if RESPONDER else None
# The split judge (SplitService.py): whether a request is several separate things, worked on side by side.
SPLIT = env_flag("VOICE_SPLIT", True)
splitter = split.Splitter(QUICK_MODEL, count=1, reuse=4) if RESPONDER and SPLIT and split is not None else None

from services.speakers.WhoseVoiceService import (
    decode_pcm, directed, directed_asked, followed_up, Gatekeeper, gatekeeper, just_before, keep_sample, last_asked,
    last_said, mode_changed, not_for_sunday, not_his_line, own_playback, passive, speaker_action, speaker_last,
    speaker_log, speaker_score, stamped, turns_since, words_decide)


def live_now() -> str:
    """The live picture of now (LivePictureService.py), or "" when there is none."""
    if live is None:
        return ""
    try:
        return live.text(DATA)
    except Exception:
        log.exception("the live picture could not be read")
        return ""


def with_now(question: str) -> tuple:
    """The question with the live picture of now in front of it, and the live picture as one of
    the turn's lookups for the speech gate: each part of it was read at its source minutes ago
    and says when, which is what backs a fact said from it."""
    block = live_now()
    if not block:
        return question, ""
    entry = (LIVE_ENTRY + " (each part read at its source in the last few minutes, "
             "at the time it shows) -> " + " ".join(block.split())[:1500])
    return f"{block}\n\n{question}", entry


def presence_now() -> dict:
    """What the server knows of where the speaker is, for the live picture: the computer last typed or
    pointed at within AT_COMPUTER, whether an ear says the speaker is away, and which computers play."""
    now = time.time()
    near = max((c for c in open_ears() if now - c.used_at <= AT_COMPUTER), key=lambda c: c.used_at, default=None)
    at = None
    if near is not None:
        name = near.device.lower()
        at = "mac" if "mac" in name else "pc" if any(w in name for w in ("pc", "win", "desktop")) else near.device
    out = {"at_computer": at, "playing": playing_machines()}
    if he_is_away():
        out["home"] = False
    return out


async def keep_live():
    """LivePictureService.py's loop, started again if it ever ends on an error."""
    while True:
        try:
            await live.run(DATA, presence_now)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("the live picture stopped; starting it again in a minute")
        await asyncio.sleep(60)


job_runner = None


async def job_report(items: list):
    """Jobs that finished, failed, stopped or found news, close together: said as one late
    answer where the speaker is, the way a lookup that came back late is."""
    # A job finding a phone question's answer reports only the answer: no news on the way. After
    # a restart phone_jobs is empty, so such a job is known by where its question came from.
    def finding(i):
        return str(i.get("id")) in phone_jobs or (i.get("source") == "phone" and i.get("label") == PHONE_FIND_LABEL)
    items = [i for i in items if not (i.get("kind") == "news" and finding(i))]
    found = [i for i in items if finding(i)]
    for i in found:
        phone_jobs.pop(str(i.get("id")), None)
        if phone_recall["job"] == i.get("id"):
            phone_recall["said"] = " ".join(str(i.get("text") or "").split())
    if not items:
        return
    texts = [" ".join(str(i.get("text") or "").split()) for i in items]
    answer = " ".join(t for t in texts if t)
    if not answer:
        return
    about = "; ".join(dict.fromkeys(str(i.get("asked") or i.get("task") or "the work he started")[:120]
                                    for i in items))
    started = [float(i["started"]) for i in items if isinstance(i.get("started"), (int, float))]
    asked = min(started) if started else time.time() - 3600
    # Work asked for on the phone reports on the phone, not out loud in the house. The job keeps
    # where its question came from, so that holds for one picked back up after a restart too.
    phone = all(i in found or i.get("source") == "phone"
                or (turn_who.get(str(i.get("qid") or "")) or {}).get("source") == "phone" for i in items)
    try:
        await tell_late(about, answer, asked, source="phone" if phone else "")
    except Exception:
        log.exception("a job's report could not be said: %s", answer[:200])


def start_jobs():
    """The background jobs: real work asked for runs here, several at once, while the talk
    goes on; each says what it did when it ends."""
    global job_runner
    try:
        job_runner = jobs.JobRunner(DATA, job_report, here=HERE, port=PORT)
    except Exception:
        log.exception("the job runner could not start")
        job_runner = None


def may_race(heard: str, redirect_note: str = "") -> bool:
    """Whether the quick voice races the agent on this: a question, not a request, a correction,
    the truck or something code answers on its own."""
    return not (responder is None or redirect_note or not fast.races(heard) or truck_intent(heard)
                or code_answers(heard))


def may_split(heard: str, redirect_note: str = "") -> bool:
    """Whether the split judge looks at this: anything a model answers, but not a correction, or
    something code answers on its own (the truck only when it is all that was asked)."""
    return not (splitter is None or redirect_note or (truck_intent(heard) and not split.maybe_several(heard))
                or code_answers(heard))


def split_verdict(qid: str, got: dict, taken: bool, why_not: str = ""):
    if got["by"] == "model":
        log.info("split judge on %s in %d ms: %s%s", qid, got["ms"],
                 " | ".join(f"{p['do']}: {p['text']}" for p in got["parts"]) or got["why"][:160],
                 "" if taken or not got["parts"] else f" (left whole: {why_not})")


def split_refused(collecting, tools: list, starts: int, now_entry: str, said: bool) -> str:
    """Why a split the judge found can't take over now, or "" when it can."""
    if collecting.done():
        return "the answer was already in"
    if said:
        return "an answer had started"
    if not nothing_done(tools, starts, now_entry):
        return "the agent had already started something"
    return ""


_READS = re.compile(r"^(?:Checking|Searching|Reading|Looking)\b")


def nothing_done(tools: list, starts: int, now_entry: str) -> bool:
    """Whether the agent's turn on the whole request can be let go for its parts: every tool it
    has started is known and only reads (the live picture, or one with a "Checking..." line)."""
    ran = [e for e in tools if e != now_entry]
    if starts > len(ran):
        return False         # a tool has started whose command isn't known yet
    return all(e.startswith(LIVE_ENTRY) or _READS.match(fast.waiting_line(e.split(" -> ")[0]) or "") for e in ran)


PART_HOLD = 1.5      # how long an answer that is back waits for the parts asked before it


def job_started(tools: list) -> bool:
    return any(re.search(r"\bJobService\.py\s+start\b", e) and " -> ERROR" not in e for e in tools)


async def his_sessions(n: int) -> list:
    """Sessions for the parts of a spoken request: the voice pool's free ones, then /ask's idle
    warm ones, then the voice pool's busy ones (a part there waits for the turn ahead of it, which beats a
    cold start). (session, from /ask's pool)."""
    free = [c for c in pool if not c.lock.locked()]
    warm = [s for s in ask_pool if s not in asking and s.proc is not None and s.proc.returncode is None]
    busy = [c for c in pool if c.lock.locked()]
    out = [(c, False) for c in free[:n]]
    for s in warm[:n - len(out)]:
        asking.add(s)
        s.ask_uses += 1
        out.append((s, True))
    while len(out) < n:
        out.append(((busy or pool)[len(out) % len(busy or pool)], False))
    return out


async def ask_sessions(n: int) -> list:
    """Sessions for the parts of a typed request: /ask's own, as a timed question gets."""
    got = await asyncio.gather(*(ask_session() for _ in range(n)))
    return [(s, True) for s in got]


async def answer_parts(parts: list, heard: str, qid: str, sessions, say) -> list:
    """Each part of a split request answered on a session of its own, side by side, through the
    whole answer path (ask_text: the quick voice, the agent, the speech gate, the action check
    on the whole request). say(text, kind, unsaid) is called with the opening line
    (split.opening_line) at once, so the first sound comes as soon as the split is known, then
    with each part's answer in the order asked, so "Yes, it's up. Yes, it's running."
    follows the question; an answer that is back is held for the parts asked before it at
    most PART_HOLD, then said, and a slow part is said when it comes.
    A work part's answer is said only when it did not start its job, since the opening line
    already said it was starting. Returns each part's ask_text result, in the order asked."""
    base = dict(turn_who.get(qid) or {"source": "typed", "heard": heard})
    # The line first: finding a session for every part can mean starting one.
    await say(split.opening_line(parts), "line", "")
    picked = await sessions(len(parts))

    async def one(i: int, part: dict, thread) -> tuple:
        sub = f"{qid}.{i + 1}"
        text = split.part_request(part)
        note_turn(sub, **{**base, "part": text})
        try:
            return i, await ask_text(text, thread=thread, qid=sub, timing=True, whole=False)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("part %d of %s failed: %s", i + 1, qid, text[:120])
            return i, {"said": "", "unsaid": "", "tools": [], "error": f"{type(e).__name__}: {e}"[:200]}

    tasks = [asyncio.ensure_future(one(i, p, t)) for i, (p, (t, _)) in enumerate(zip(parts, picked))]
    results: list = [None] * len(parts)

    async def said(i: int):
        out = results[i]
        if parts[i]["do"] == "work" and job_started(out.get("tools") or []):
            return
        if (out.get("said") or "").strip():
            await say(out["said"], "answer", out.get("unsaid") or "")
    try:
        pending, ready, unsaid = set(tasks), {}, set(range(len(parts)))
        while unsaid:
            done = set()
            if pending:
                hold = max(0.0, min(ready.values()) + PART_HOLD - time.monotonic()) if ready else None
                done, pending = await asyncio.wait(pending, timeout=hold, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                i, out = t.result()
                results[i] = out
                ready[i] = time.monotonic()
            late = not pending or (bool(ready) and min(ready.values()) + PART_HOLD <= time.monotonic())
            for i in sorted(ready):
                if i != min(unsaid) and not late:
                    break
                del ready[i]
                unsaid.discard(i)
                await said(i)
        return results
    finally:
        for t in tasks:
            t.cancel()
        for thread, pooled in picked:
            if pooled:
                asking.discard(thread)


async def quick_checked(text: str, heard: str, now_entry: str, qid: str, ms: int, voice: bool = False,
                        message: str = "") -> str:
    """The quick voice's answer once it is cleared, or "" for the agent to answer. The code
    prefilter clears rules A to D and F as it does for every answer; rule E, the one an answer
    written with no tools can break, goes to the quick voice's own short judge (fast.QuickCheck),
    which sees what the quick voice saw: the question with the live picture in front. Anything
    else the prefilter flags, or a judge that can't tell in time, goes to the full speech gate."""
    qtools = [now_entry] if now_entry else []
    prog = in_progress()
    said0 = first_said(text, heard) if voice else ""
    prefetch_voice(said0)
    out = voice_rules(text, True)
    verdict = None
    if quick_check is not None and not spoken.machine(out):
        flags = speech_gate.prefilter(out, prog, speech_gate.rules_for("reply"))
        if not flags:
            verdict = {"verdict": "ok", "rule": "", "why": "", "by": "prefilter", "flags": [], "ms": 0}
        elif flags == ["E"]:
            qv = await quick_check.verdict(message or heard, text)
            if qv["ok"] is not None:
                verdict = {"verdict": "ok" if qv["ok"] else "broken", "rule": "" if qv["ok"] else "E",
                           "why": "settled, or from the live picture" if qv["ok"] else "it states something that needs a live check",
                           "by": "quick judge", "flags": flags, "ms": qv["ms"]}
            else:
                log.info("the quick judge could not tell (%s); the full gate decides", qv["why"])
    if verdict is None:
        verdict = await speech_gate.check(out, heard, qtools, prog, "reply", context=just_before(heard))
    gate_log(verdict, text, qid, "quick", 0, heard, qtools, prog)
    if verdict["verdict"] == "broken":
        drop_prefetch(said0)
        log.info("quick voice on %s: %r refused by the %s (%s); the agent answers", qid, text[:120],
                 verdict.get("by"), verdict.get("rule"))
        return ""
    log.info("quick voice on %s in %d ms, %s %d ms: %r", qid, ms, verdict.get("by"), verdict.get("ms", 0), text[:120])
    return text


CHAT_NOTE = ("\n\n[This was typed in the Sunday app's chat and is read on a screen, not heard. Write Markdown "
             "where it helps: a short bulleted or numbered list for several items, **bold** for the key word. "
             "Four sentences is a hard ceiling, and each list item counts as one. No canvas block.]")


class Ask:
    """One ask_text: what it has found so far, and when."""

    def __init__(self, heard: str):
        self.t0 = time.monotonic()
        self.heard, self.qid = heard, ""
        self.marks: dict = {}
        self.tools: list = []
        # What the split judge made of it, and what came of each part.
        self.parts, self.part_outs, self.part_said, self.part_unsaid, self.first_part = [], [], [], [], {}


async def ask_text(heard: str, thread: "Claude | None" = None, qid: str | None = None, timing: bool = False,
                   whole: bool = True, chat: bool = False) -> dict:
    """The whole answer to `heard`, as text and with no sound: a session of its own with the same
    prompt and tools, the same speech gate and the same cut as a spoken turn. Nothing is said,
    shown or written into the conversation, so checking the answer path end to end touches
    nothing the listener hears. Given a thread (the phone's warm one from the pool), it answers there,
    and given a qid, under the id the popups already show the question by. A whole request goes
    past the split judge as well (SplitService.py), and several separate things are answered as parts
    side by side (answer_parts); whole=False is one of those parts."""
    ask = Ask(heard)
    marks, started = ask.marks, {"n": 0}
    own = thread is None
    pooled = own and timing
    if pooled:
        thread, own = await ask_session(), False
    if own:
        thread = Claude()
        thread.folds = False
    qid = qid or new_qid()
    if qid not in turn_who:
        # Text typed into the server on this machine (only localhost reaches /ask): what code
        # answers alone, the truck and instant answers, reads it from here, and so does the
        # action check for anything the answer starts.
        note_turn(qid, source="typed", heard=heard)
    ask.qid = qid
    tools, uses = ask.tools, {}

    def follow(kind, delta, writing, answered):
        if kind == "tool":
            started["n"] += 1
        if kind == "tool" and "tool" not in marks:
            marks["tool"] = time.monotonic() - ask.t0

    async def again(prompt: str) -> str:
        return await brain(thread, prompt, qid, tools, uses, follow)
    try:
        # The same race a spoken turn runs: the live picture in front, the quick voice beside the agent.
        question, now_entry = with_now(shared_context(heard))
        if now_entry:
            tools.append(now_entry)
        if chat:
            question += CHAT_NOTE
        collecting = asyncio.ensure_future(again(question))
        quick_q = stamped(question)
        quick = asyncio.ensure_future(responder.answer(quick_q)) if may_race(heard) else None
        splitting = asyncio.ensure_future(splitter.judge(heard)) if whole and may_split(heard) else None
        try:
            quick_said = await ask_race(ask, collecting, quick, splitting, quick_q, started, now_entry)
            for t in (quick, splitting):
                if t is not None and not t.done():
                    t.cancel()
            if ask.parts:
                answer, visual = await answer_split(ask, collecting)
            elif quick_said:
                collecting.cancel()
                answer, visual, marks["by"] = quick_said, None, "quick"
            else:
                answer, visual = shown_part(await collecting, qid)
                marks["brain"] = time.monotonic() - ask.t0
                answer, visual = await gated(answer, visual, heard, tools, qid, again)
                marks["by"] = "code" if qid in by_code else "agent"
        except BaseException:
            collecting.cancel()
            for t in (quick, splitting):
                if t is not None:
                    t.cancel()
            raise
    finally:
        if own and thread.proc and thread.proc.returncode is None:
            thread.proc.kill()
        if own:
            write_turn(thread.name, None)
        if pooled:
            asking.discard(thread)
    return ask_out(ask, answer, visual, timing, chat)


async def ask_race(ask: Ask, collecting, quick, splitting, quick_q: str, started: dict, now_entry) -> str:
    """The quick voice and the split judge beside the agent: the quick answer, "" when it has none.
    What the judge split it into is left in ask.parts."""
    heard, qid = ask.heard, ask.qid
    quick_said = ""
    waiting = {collecting} | ({quick} if quick else set()) | ({splitting} if splitting else set())
    while waiting - {collecting} and not collecting.done():
        done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
        if splitting is not None and splitting in done:
            waiting.discard(splitting)
            got = splitting.result()
            ask.marks["split"] = got["ms"] / 1000
            why_not = split_refused(collecting, ask.tools, started["n"], now_entry, False) if got["parts"] else ""
            split_verdict(qid, got, bool(got["parts"]) and not why_not, why_not)
            if got["parts"] and not why_not:
                ask.parts = got["parts"]
                break
        if quick is not None and quick in done:
            waiting.discard(quick)
            got = quick.result()
            ask.marks["quick"] = got["ms"] / 1000
            if got["text"] and qid not in by_code:
                quick_said = await quick_checked(got["text"], heard, now_entry, qid, got["ms"], message=quick_q)
            if quick_said:
                break
    return quick_said


async def answer_split(ask: Ask, collecting) -> tuple:
    """(answer, visual) to several things asked at once."""
    # The turn on the whole of it is let go; the parts are answered side by side.
    collecting.cancel()

    async def say(text, kind, unsaid):
        if not ask.first_part:
            ask.first_part.update(at=time.monotonic() - ask.t0, text=voice_rules(text, True))
        if kind == "line" and not any(p["do"] == "work" for p in ask.parts):
            return       # a line that covers the wait, not part of the answer
        ask.part_said.append(text)
        if unsaid:
            ask.part_unsaid.append(unsaid)
    ask.part_outs = await answer_parts(ask.parts, ask.heard, ask.qid, ask_sessions, say)
    answer, visual, ask.marks["by"] = " ".join(ask.part_said), None, "split"
    for o in ask.part_outs:
        ask.tools.extend((o or {}).get("tools") or [])
    return answer, visual


def ask_out(ask: Ask, answer: str, visual, timing: bool, chat: bool) -> dict:
    """What ask_text gives back."""
    answer_s = time.monotonic() - ask.t0
    if ask.parts:
        # Each part's answer was already cut and kept to the voice's rules by its own ask_text.
        said, unsaid = answer.strip(), " ".join(ask.part_unsaid)
    else:
        said, unsaid = brief(answer.strip(), ask.heard)
    out = {"heard": ask.heard, "said": chat_rules(said) if chat else voice_rules(said, True), "unsaid": voice_rules(unsaid, False) if unsaid else "",
           "canvas": (visual or {}).get("title"), "tools": ask.tools}
    if ask.parts:
        out["parts"] = [{**p, "said": (o or {}).get("said", ""), "error": (o or {}).get("error")}
                        for p, o in zip(ask.parts, ask.part_outs)]
    if timing and ask.parts:
        out["timing"] = {"first_line_s": round(ask.first_part.get("at", answer_s), 2), "answer_s": round(answer_s, 2),
                         "first_line": ask.first_part.get("text", out["said"]), "by": "split",
                         "steps": {k: round(v, 2) for k, v in ask.marks.items() if k != "by"},
                         "parts": [((o or {}).get("timing") or {}) for o in ask.part_outs]}
    elif timing:
        # The first useful thing a spoken turn says: the answer, or the waiting line it says
        # FILLER_AFTER into a lookup when the answer isn't in by then (SpokenAnswer.filler).
        first_s, first = answer_s, out["said"]
        if fast.asks_job(ask.heard):
            ask.marks["tool"] = 0.0
        if "tool" in ask.marks:
            line = "Getting that started." if fast.asks_job(ask.heard) else \
                next((x for e in ask.tools if (x := fast.waiting_line(e.split(" -> ")[0]))), None)
            at = max(ask.marks["tool"], FILLER_AFTER) + 0.1
            if line and at < answer_s:
                first_s, first = at, line
        out["timing"] = {"first_line_s": round(first_s, 2), "answer_s": round(answer_s, 2), "first_line": first,
                         "by": ask.marks.get("by"), "steps": {k: round(v, 2) for k, v in ask.marks.items() if k != "by"}}
    return out


ask_pool: list = []      # /ask's own warm sessions, out of the voice pool: their conversations are never the speaker's
asking: set = set()      # the ones answering an /ask now
ASK_POOL = env_int("VOICE_ASK_POOL", THREADS)   # as many as questions that can be worked on at once
ASK_USES = 6             # a session is swapped for a fresh one after this many questions


async def new_ask_session() -> "Claude":
    s = Claude()
    s.folds, s.ask_uses = False, 0
    await s.start()
    ask_pool.append(s)
    return s


async def ask_session() -> "Claude":
    """A warm session for a timed /ask, so it measures what a spoken turn costs, not a cold
    start: an idle one, else a new one, the way the voice pool has a free session for each
    question being worked on. The caller discards it from `asking` when done. A session that
    has answered ASK_USES questions is replaced, its successor started a question ahead."""
    for s in [s for s in ask_pool if s not in asking and
              (s.ask_uses >= ASK_USES or (s.proc is not None and s.proc.returncode is not None))]:
        ask_pool.remove(s)
        if s.proc and s.proc.returncode is None:
            s.proc.kill()
    idle = [s for s in ask_pool if s not in asking]
    if idle:
        s = idle[0]
    elif len(ask_pool) < ASK_POOL + 1:
        s = await new_ask_session()
    else:
        s = min(ask_pool, key=lambda x: x.ask_uses)
    asking.add(s)
    s.ask_uses += 1
    if s.ask_uses == ASK_USES - 1 and len(ask_pool) <= ASK_POOL:
        spawn(new_ask_session())
    try:
        await s.ensure()
    except BaseException:
        asking.discard(s)
        raise
    return s


# The iPhone has no ear of its own: a Vocal Shortcut hears "Sunday", the shortcut it runs
# dictates the question and asks GET /phone?text=.. with this key in X-Sunday-Key, and it
# plays the WAV that comes back. The key keeps a guest on the home network from asking.
PHONE_KEY = DATA / "phone_key"
# How long the phone waits for the answer before it hears that the answer will follow. An
# answer still coming then is not dropped: the phone hears a line that says so (phone_working),
# and once the answer is in it goes to the Sunday app on the phone (FollowUpService.py), which shows it
# and notifies, and says it only while the speaker is still talking to it. It is not said in the
# house: the question came from the phone.
PHONE_ANSWER_S = 15
# That line is one sentence, worded differently from the last one (phone_working). One that
# names what was asked names it in the speaker's own words (phone_topic: a small model picks a few of them
# while the answer runs, after PHONE_TOPIC_AFTER, and a pick with a word the speaker didn't say is
# dropped), so it can't answer the question or claim anything. Without a topic it is a plain one.
PHONE_WORKING_ON = (
    "I'm still working on {t}, so I'll send it to your phone when it's ready.",
    "Still digging into {t}; the answer will land on your phone.",
    "Give me a bit longer on {t}, and I'll send it to your phone.",
    "I need a little more time on {t}, so watch your phone for the answer.",
    "Still checking on {t}; I'll send what I find to your phone.",
)
PHONE_WORKING_PLAIN = (
    "This one needs a little longer, so I'll send the answer to your phone.",
    "Still on it; the answer will come to your phone.",
    "Give me a bit longer, and I'll send it to your phone.",
    "I'll send that to your phone as soon as it's ready.",
    "That one's taking some digging, so watch your phone for the answer.",
)
PHONE_WORKING_RE = re.compile("|".join("^" + re.escape(x).replace(re.escape("{t}"), ".+") + "$"
                                       for x in PHONE_WORKING_ON + PHONE_WORKING_PLAIN))
PHONE_TOPIC_AFTER = 6.0     # an answer not in by now is likely late: name what was asked meanwhile
PHONE_TOPIC_GRACE = 2.0     # how much longer than PHONE_ANSWER_S the phone waits for that name
PHONE_TOPIC_PROMPT = ("Name the topic of the question you are given in two to six words taken from the question "
                      "itself, as a phrase that reads right after \"I'm still working on\". Turn my, me and I into "
                      "your and you. Never answer it, and add nothing that isn't in it. Only the phrase.")
phone_working_last = {"line": ""}
# "What did you find": the phone's latest late answer, or that it's still coming.
PHONE_RECALL = re.compile(r"\bwhat (?:did|have) you (?:find|found)\b|\bwhat(?:'s| is| was) the answer\b"
                          r"|\bany answer\b|\bdid you find\b|\bwhat you found\b", re.I)
phone_recall: dict = {"work": None, "said": "", "job": None}
PHONE_NO_ANSWER = "Sorry, I couldn't get you an answer just now."
# A phone question whose answer came to nothing (every answer broke the speech gate's rules,
# or the answer failed) is not left there: a job finds the answer, and its report goes to the
# phone as the follow-up.
PHONE_JOB = ("A question asked on {his} phone, still waiting on its answer: \"%s\". The quick answer couldn't "
             "find it, so find the real answer now. Check live sources (the web, status pages, the services "
             "themselves) rather than going by memory. End with the answer itself in one to three plain "
             "sentences, as you'd tell {him}: what you found, or plainly that it isn't known yet and what you "
             "checked. No promises of more work.")
PHONE_GAVE_UP = "I couldn't find an answer to that one."
PHONE_FIND_LABEL = "finding that answer"
phone_jobs: dict = {}       # job id -> the phone question it answers, so its report goes to the phone
phone_live: set = set()     # the ids of phone questions still being answered, for the popups' sync
phone_work: set = set()     # their answers still coming after the phone stopped waiting


def phone_working(topic: str = "") -> str:
    """The one sentence the phone hears when its answer will come to the phone later: worded
    differently from the last one, and naming `topic` (the speaker's own words for the question) if any."""
    lines = PHONE_WORKING_ON if topic else PHONE_WORKING_PLAIN
    pick = random.choice([x for x in lines if x != phone_working_last["line"]] or list(lines))
    phone_working_last["line"] = pick
    line = pick.format(t=topic)
    return line[0].upper() + line[1:]


def phone_waiting(line: str) -> bool:
    """Whether `line` is one phone_working says."""
    return bool(PHONE_WORKING_RE.match(line or ""))


_TOPIC_SWAP = {"my": "your", "me": "you", "i": "you", "mine": "yours", "myself": "yourself", "i'm": "you're"}
_TOPIC_FREE = {"the", "a", "an", "your", "you", "yours", "of", "on", "for", "to", "about", "whether", "how", "what",
               "why", "when", "where", "which", "who", "and", "with", "in", "is", "are", "it", "its", "that", "this",
               "number", "status", "you've", "you're", "we've", "we're", "is", "are", "was", "were", "do", "does",
               "did", "has", "have", "had"}


def _stem(word: str) -> str:
    return re.sub(r"(?:'s|ing|ed|es|s)$", "", word) or word


def phone_topic_from(heard: str, raw: str) -> str:
    """The topic a small model named for `heard`, kept only when it is two to nine words that are
    all the speaker's (or plain joining words), with my and I turned to your and you; otherwise ""."""
    text = (raw or "").strip().splitlines()[0] if (raw or "").strip() else ""
    text = re.sub(r"^(?:i'?m |i am )?(?:still )?(?:working on|looking into|checking on)\s+", "", text, flags=re.I)
    text = text.strip(" \"'.!?,;:")
    words = re.findall(r"[a-z0-9']+", text.lower())
    if not 2 <= len(words) <= 9:
        return ""
    his = {_stem(_TOPIC_SWAP.get(w, w)) for w in re.findall(r"[a-z0-9']+", (heard or "").lower())}
    if any(w not in _TOPIC_FREE and _stem(w) not in his for w in words):
        return ""
    first = text.split()[0]
    # A word said with a capital (a name) keeps it; anything else starts the phrase lowercase.
    return text if re.search(rf"\b{re.escape(first)}\b", heard or "") and first[:1].isupper() else text[:1].lower() + text[1:]


async def phone_topic(heard: str) -> str:
    """A few of the speaker's own words naming the question, from the quick model, or "" if it can't."""
    try:
        out = await claude_cli.ask_async(f"Question: {heard}", QUICK_MODEL, PHONE_TOPIC_PROMPT, timeout=20,
                                         cwd=str(DATA))
        return phone_topic_from(heard, out)
    except (asyncio.TimeoutError, RuntimeError, OSError) as e:
        log.info("phone: no topic for %r: %s", heard[:80], f"{type(e).__name__}: {e}"[:160])
        return ""
    except Exception:
        log.exception("phone: no topic for %r", heard[:80])
        return ""


def phone_topic_got(topic) -> str:
    """The topic task's name for the question if it is in, and the task stopped if it isn't."""
    if topic is None:
        return ""
    if not topic.done():
        topic.cancel()
        return ""
    return "" if topic.cancelled() or topic.exception() else topic.result()


def phone_key() -> str:
    """The shortcut's key, made the first time it is asked for and readable only by this account."""
    try:
        if key := PHONE_KEY.read_text().strip():
            return key
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("phone: the key could not be read, so a new one is made: %s: %s", type(e).__name__, e)
    key = secrets.token_urlsafe(24)
    fd = os.open(PHONE_KEY, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    return key


async def phone_answer(heard: str, chat: bool = False) -> str:
    """A question from the iPhone, answered the way ask_text answers it on a warm session from
    the pool and kept in the conversation like a spoken turn, so the cube and the Mac follow on
    from it. The popups show it like one, the question and then the answer. What the phone
    plays: the answer, phone_working's line when it is still coming, or "" when it failed."""
    if PHONE_RECALL.search(heard) and phone_recall["work"] is not None:
        work = phone_recall["work"]
        if not work.done() or phone_recall["job"] in phone_jobs:
            return "Not yet, I'm still on it."
        return phone_recall["said"] or "Sorry, that one didn't come back."
    notes.log("user", heard)
    inflight[heard] = asked = time.time()
    qid = new_qid()
    note_turn(qid, source="phone", heard=heard)
    phone_live.add(qid)
    broadcast(type="heard", id=qid, text=heard)
    broadcast(type="status", id=qid, text="Thinking", kind="thinking")
    work = asyncio.ensure_future(ask_text(heard, free_thread(), qid, chat=chat))
    topic = None
    await asyncio.wait({work}, timeout=min(PHONE_TOPIC_AFTER, PHONE_ANSWER_S))
    if not work.done():
        topic = asyncio.ensure_future(phone_topic(heard))
        await asyncio.wait({work}, timeout=max(0, PHONE_ANSWER_S - PHONE_TOPIC_AFTER))
        if not work.done() and not topic.done():
            await asyncio.wait({work, topic}, timeout=PHONE_TOPIC_GRACE, return_when=asyncio.FIRST_COMPLETED)
    if not work.done():
        line = phone_working(phone_topic_got(topic))
        log.info("phone: %r still being answered after %d s: said late (%r)", heard[:80], PHONE_ANSWER_S, line)
        phone_promise(qid, heard, asked)
        phone_shown(qid, line)
        phone_recall.update(work=work, said="", job=None)
        later = spawn(phone_late(heard, work, asked, qid))
        phone_work.add(later)
        later.add_done_callback(phone_work.discard)
        return line
    said = phone_said(heard, work)
    if phone_unanswered(said) and phone_find(heard, qid):
        line = phone_working(phone_topic_got(topic))
        phone_recall.update(work=work, said="")
        phone_shown(qid, line)
        return line
    phone_topic_got(topic)
    said = chat_rules(said) if chat else brevity.enforce(said)
    phone_shown(qid, said or PHONE_NO_ANSWER)
    return said


def phone_noted(heard: str, said: str) -> bool:
    """A phone exchange answered without this server (the car gateway's own truck commands and
    status), into the conversation and the popups as phone_answer keeps its own, so what is asked
    next follows on from it. False when either side is empty."""
    heard, said = " ".join((heard or "").split()), " ".join((said or "").split())
    if not re.search(r"\w", heard) or not said:
        return False
    notes.log("user", heard)
    notes.log("assistant", said + " [on the iPhone]")
    qid = new_qid()
    broadcast(type="heard", id=qid, text=heard)
    broadcast(type="reply", id=qid, text=said)
    broadcast(type="done", id=qid)
    return True


def phone_unanswered(said: str) -> bool:
    """The answer path came to nothing: no answer, or the gate's line for when every answer broke its rules."""
    flat = " ".join((said or "").split()).lower()
    return not flat or flat in {speech_gate.fallback_line().lower(), voice_rules(speech_gate.fallback_line(), True).lower()}


def phone_find(heard: str, qid: str) -> bool:
    """Start a job that finds the answer to a phone question; its report goes to the phone
    (job_report). False when none could be started."""
    if job_runner is None:
        return False
    try:
        rec = job_runner.start(PHONE_JOB % heard.replace('"', "'"), asked=heard, qid=qid, label=PHONE_FIND_LABEL,
                               source="phone")
    except Exception:
        log.exception("phone: no job could be started to answer %r", heard[:80])
        return False
    phone_jobs[rec["id"]] = heard
    phone_recall["job"] = rec["id"]
    log.info("phone: %r came to no answer; job %s is finding it", heard[:80], rec["id"])
    return True


def phone_said(heard: str, work: asyncio.Future) -> str:
    """The answer a finished phone question came to, kept in the conversation; "" when it failed."""
    inflight.pop(heard, None)
    try:
        said = work.result().get("said", "").strip()
    except Exception as e:
        log.warning("phone: no answer to %r: %s", heard[:80], f"{type(e).__name__}: {e}"[:200], exc_info=True)
        said = ""
    notes.log("assistant", (said or "[no answer reached the phone]") + " [on the iPhone]")
    log.info("phone: %r -> %r", heard[:80], said[:120])
    return said


def phone_shown(qid: str, line: str):
    """The popups' card for a phone question ends with what the phone said."""
    broadcast(type="reply", id=qid, text=line)
    broadcast(type="done", id=qid)
    phone_live.discard(qid)


async def phone_late(heard: str, work: asyncio.Future, asked: float, qid: str = ""):
    """An answer the phone stopped waiting for, sent to the phone (and shown) once it is in.
    One that came to nothing is never sent: a job finds the answer, and that is sent. The
    promise stays on disk until then, so a restart in between picks it back up (phone_pickup)."""
    with contextlib.suppress(Exception):
        await work
    said = phone_said(heard, work)
    try:
        if phone_unanswered(said):
            if not phone_find(heard, qid):
                await tell_late(heard, PHONE_GAVE_UP, asked, source="phone")
        else:
            if phone_recall["work"] is work:
                phone_recall["said"] = said
            await tell_late(heard, said, asked, source="phone")
    except Exception:
        log.exception("phone: the late answer to %r could not be sent", heard[:80])
    phone_kept(qid)


# A phone question promised a later answer on the phone is kept here until that answer is
# sent or a job has it, so a restart in between (a deploy, a job restarting the server) doesn't
# leave the promise unkept: the next start hands it to a job that finds the answer.
PHONE_OPEN = DATA / "phone_open.json"
PHONE_OPEN_HOURS = 6        # older than this, a promise isn't picked back up


def _phone_open() -> dict:
    return read_json(PHONE_OPEN)


def _phone_open_put(open_: dict):
    try:
        write_json(PHONE_OPEN, open_)
    except OSError:
        log.exception("phone: the open questions could not be kept")


def phone_promise(qid: str, heard: str, asked: float):
    if qid:
        _phone_open_put({**_phone_open(), qid: {"heard": heard, "asked": asked}})


def phone_kept(qid: str):
    open_ = _phone_open()
    if qid and open_.pop(qid, None) is not None:
        _phone_open_put(open_)


def phone_pickup():
    """At start: each phone question the last run promised an answer to and never sent one is
    handed to a job that finds the answer, which goes to the phone like any other. One that
    already has a job of its own (a request that started work) is left to that job."""
    open_ = _phone_open()
    if not open_ or job_runner is None:
        return
    for qid, q in list(open_.items()):
        heard, asked = str((q or {}).get("heard") or ""), float((q or {}).get("asked") or 0)
        if heard and time.time() - asked < PHONE_OPEN_HOURS * 3600 and not job_runner.for_question(qid):
            if phone_find(heard, qid):
                log.info("phone: %r was cut off by a restart before its answer was sent: picked back up", heard[:80])
            else:
                continue            # no job could start: tried again at the next start
        open_.pop(qid, None)
    _phone_open_put(open_)


# The rates a phone WAV may be asked for. Both voices are made at 24 kHz, so 24 kHz loses
# nothing and is half the 48 kHz file the phone has to download (the streaming shortcut's pieces).
PHONE_RATES = (16000, 24000, OUT_RATE)


phone_voices: "OrderedDict[tuple, bytes]" = OrderedDict()   # (text, rate) -> its WAV in the ElevenLabs voice
PHONE_VOICES_KEPT = 64
PHONE_VOICE_KEPT_CHARS = 240     # only short lines are kept: the ones said again and again


async def phone_voice(text: str, rate: int = OUT_RATE) -> bytes:
    """text as one WAV (48 kHz unless `rate` asks for less) in the ElevenLabs voice whatever the
    house's voice mode, a slow or busy start tried once more, and in the local voice
    only when ElevenLabs can't make it. The phone plays a finished file, so it is read whole. A short
    line made in the ElevenLabs voice is kept, so the lines the phone hears again and again
    ("Still on it; the answer will come to your phone.") play at once. No text is a tenth of a second of silence,
    which the phone plays as nothing."""
    if text and (kept := phone_voices.get((text, rate))) is not None:
        phone_voices.move_to_end((text, rate))
        return kept
    pcm = b"" if text else b"\0\0" * (OUT_RATE // 10)
    made_by_eleven = False
    if text and eleven_tts.KEY and time.time() >= eleven.backoff_until:
        try:
            pcm = b"".join([chunk async for chunk in eleven.clause(pronounce.respell(text, "eleven"))])
            made_by_eleven = True
        except ElevenFail as e:
            eleven.fell_back(str(e), text)
    if not pcm:
        pcm = await asyncio.get_running_loop().run_in_executor(
            None, synthesize, pronounce.respell(text, "kokoro"))
    if rate != OUT_RATE and pcm:
        pcm = talk.pcm16(soxr.resample(talk.pcm_float(pcm), OUT_RATE, rate))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    wav = out.getvalue()
    if made_by_eleven and len(text) <= PHONE_VOICE_KEPT_CHARS:
        phone_voices[(text, rate)] = wav
        while len(phone_voices) > PHONE_VOICES_KEPT:
            phone_voices.popitem(last=False)
    return wav


# What the phone hears while an answer is still coming, made ahead in Sunday's voice: each
# sentence as the streaming shortcut and the app ask for it (24 kHz), and the whole line as
# the plain shortcut does (48 kHz).
PHONE_LINES = (*PHONE_WORKING_PLAIN, PHONE_NO_ANSWER, "Not yet, I'm still on it.")


async def warm_phone_lines():
    for line in PHONE_LINES:
        for text, rate in [(s, 24000) for s in re.findall(r"[^.!?]+[.!?]+", line)] + [(line, OUT_RATE)]:
            try:
                await phone_voice(voice_rules(text.strip(), True), rate)
            except Exception as e:
                log.warning("phone: a line could not be made ahead (%s: %s): %s", type(e).__name__, e, text.strip(),
                            exc_info=True)


def phone_rate(q: dict) -> int:
    """The rate a phone request asked for (rate=24000), or 48 kHz."""
    try:
        rate = int(q.get("rate", [OUT_RATE])[0])
    except ValueError:
        return OUT_RATE
    return rate if rate in PHONE_RATES else OUT_RATE


def shared_context(heard: str) -> str:
    """The new question, after what the other threads have heard and said, so each one
    follows the whole conversation (history.context)."""
    return history.context(turns_since(history.WITHIN)[-24:], heard, list(inflight))


LATE_SENTENCES = 4     # a late answer longer than this is said as its first four sentences; the phone gets it whole


def late_words(answer: str) -> str:
    """What is said for a late answer: its own sentences, the first LATE_SENTENCES of them. A late
    answer is only ever what was found, in the words it was found in: a model rewording it with
    nothing new to say makes up progress."""
    flat = " ".join(answer.split())
    sentences = re.findall(r"[^.!?]+(?:[.!?]+|$)", flat)
    return voice_rules(" ".join(s.strip() for s in sentences[:LATE_SENTENCES] if s.strip()) or flat[:400], True)


# A follow-up's notification on the phone is a summary of at most two sentences, packed with
# the words that carry it, and never a copy of the question. The quick model writes it from the
# answer alone (an answer already that short is its own), and code holds it to two sentences; if
# the model can't, it is the answer's first two.
NOTE_PROMPT = ("You write the notification for an answer a voice assistant sends to {user}'s phone. Summarize the "
               "answer you are given in one or two sentences, never more, packing in the words that carry its "
               "meaning: names, numbers, what happened or was found, and what comes next. Add nothing the answer "
               "doesn't say, and don't repeat the question. Plain text, no Markdown, no preamble. Only the summary.")
NOTE_CHARS = 240


def note_cut(text: str) -> str:
    """`text` plain and held to two sentences and NOTE_CHARS."""
    flat = re.sub(r"(?m)^\s*(?:[-*+•]|\d+[.)]|#+)\s+", "", text or "")
    flat = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", flat)
    flat = " ".join(re.sub(r"[*_`~]+", "", flat).split())
    sentences = [s.strip() for s in re.findall(r"[^.!?]+(?:[.!?]+[\"')\]]*|$)", flat) if s.strip()]
    out = " ".join(sentences[:2]) or flat
    if len(out) > NOTE_CHARS:
        out = out[:NOTE_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return out


async def phone_note(answer: str) -> str:
    """The notification's words for `answer` (see NOTE_PROMPT)."""
    plain = note_cut(answer)
    if plain == " ".join(answer.split()) and len(plain) <= NOTE_CHARS:
        return plain
    try:
        out = await claude_cli.ask_async(f"The answer:\n{answer[:3000]}", QUICK_MODEL, _render(NOTE_PROMPT),
                                         timeout=30, cwd=str(DATA))
        return note_cut(out) or plain
    except (asyncio.TimeoutError, RuntimeError, OSError) as e:
        log.info("follow-up: no summary for the notification (%s); its first sentences instead",
                 f"{type(e).__name__}: {e}"[:160])
        return plain
    except Exception:
        log.exception("follow-up: no summary for the notification; its first sentences instead")
        return plain


follow_ups_out: set = set()     # follow-ups being summarized for the phone, kept until they are added


async def follow_up_on_phone(about: str, answer: str, source: str = ""):
    """A late answer goes to the Sunday app on the phone as well as into the house: it took
    longer than its question could wait, so the speaker hears or sees it wherever they are."""
    if followups is None:
        return
    text = voice_rules(answer, True) or " ".join(answer.split())
    try:
        item = followups.add(about, text, source, data=DATA, brief=await phone_note(text))
        if item:
            log.info("follow-up %s for the phone: %s", item["n"], text[:120])
    except Exception:
        log.exception("a follow-up could not be kept for the phone: %s", text[:160])


async def tell_late(about: str, answer: str, asked: float, source: str = ""):
    """Say a late lookup on its own, the way an announcement is said, and send it to the
    phone. It answers a question the speaker asked, so it is never dropped for being old news. In the
    house it is dropped only when the same answer already reached the speaker there since the question:
    the chat that answered can read it out itself through /say while RelayService.py is still
    holding the lookup open. Then the two are one late answer, said once (late_find). The
    phone gets it either way, since nothing said in the house reached the phone. `source` is
    "phone" for a question asked on the phone, whose answer goes to the phone alone."""
    out = spawn(follow_up_on_phone(about, answer, source))
    follow_ups_out.add(out)
    out.add_done_callback(follow_ups_out.discard)
    if source == "phone":
        notes.log("late", f"{about} -> (sent to the phone)")
        return
    qid = new_qid()
    if (item := late_find(answer)) is not None:
        late_join(item, "/late")
        return
    # Every sentence of the answer already said word for word since the question: nothing to say.
    kept, refused = await precheck(answer, asked, qid, "late", use_judge=False, quiet=True)
    if not kept:
        if refused:
            repeat_refused(refused[0], repeats.Line(" ".join(answer.split()), 0, qid, "", "content", "late"),
                           {"question": about}, asked)
        notes.log("late", f"{about} -> (already said)")
        return
    line, _ = await precheck(late_words(answer), asked, qid, "late")
    if not line:
        notes.log("late", f"{about} -> (already said)")
        return
    prog = in_progress()
    verdict = await speech_gate.check(line, about, [], prog, "late answer")
    gate_log(verdict, line, qid, "late", 0, about, [], prog)
    if verdict["verdict"] == "broken":
        # Never worded again: a rewording can claim work that never happened. The phone
        # already has the answer itself.
        log.error("late answer not said in the house: refused by the speech gate: %s", line[:160])
        return
    # The chat may have read the same answer out through /say while this was being worded.
    if (item := late_find(answer, line)) is not None:
        late_join(item, "/late")
        return
    log.info("late answer: %s", line[:120])
    late_add(LateItem(qid, line, answer, "late", asked, about, asked))


class Speaking:
    """Where one run of CubeSession.speak has got to."""

    def __init__(self, turn, qid: str | None, utt: dict | None):
        self.turn, self.qid, self.utt = turn, qid, utt
        self.holding = False     # the speaker is held
        self.said = False        # some of it has been sent to play
        self.before = ""         # the sentence said just before, in this answer
        self.last_tail = 0.0     # the silence the last clip sent ended on


class Overheard:
    """What an open ear heard over its speech, read and scored."""

    def __init__(self, seg: dict, heard: str, mine: str, his, tails: list, rec: dict, spk, action: str, enforce, spk_done):
        self.seg, self.heard, self.mine, self.his, self.tails = seg, heard, mine, his, tails
        self.rec, self.spk, self.action, self.enforce = rec, spk, action, enforce
        self.spk_done = spk_done     # logs what came of the voice score


class TalkAnswer:
    """The talk brain's answer so far (CubeSession.talk_turn)."""

    def __init__(self, qid: str, me, sentences: asyncio.Queue, utt: dict):
        self.qid, self.me, self.sentences, self.utt = qid, me, sentences, utt
        self.stretches: list = []          # talk.Said, one per stretch of its speech
        self.current, self.t_ready = None, None

    def close_all(self):
        for st in self.stretches:
            st.close()


class HeardTurn:
    """One turn as it was heard (CubeSession.hear_turn): the speaker's words, whose voice, and what they are."""

    def __init__(self, cube, qid: str, followup: bool, barge: dict | None):
        self.cube, self.qid, self.followup, self.barge = cube, qid, followup, barge

    def spk_done(self, done: str) -> dict:
        rec = speaker_log(self.kind, self.cube.device, self.qid, self.spk, self.action, self.spk_why, done,
                          self.heard or "", self.spk_extra)
        self.cube.archive(self.spk_audio, {"qid": self.qid, "device": self.cube.device, "text": self.heard, **rec,
                                           "followup": self.followup, "barge": bool(self.barge)})
        return rec


class SpokenAnswer:
    """Sunday's own answer to one turn, worked out and said (the last part of CubeSession.turn)."""

    def __init__(self, cube, said: "HeardTurn", me, barge: dict | None, segment, playing: bool, redirect_note: str):
        self.cube, self.said, self.me, self.barge, self.segment = cube, said, me, barge, segment
        self.playing, self.redirect_note = playing, redirect_note
        self.qid, self.heard, self.spk = said.qid, said.heard, said.spk
        self.sentences, self.utt, self.speaker = cube.start_speaker(self.qid, self.heard, said.followup, me)
        self.spoken = []
        self.held = None         # what was written but not yet spoken, once a reply runs long
        self.message = ""        # the assistant message being written now
        self.looking = asyncio.Event()      # set once the agent goes to a tool: it is looking something up
        self.tools, self.uses = [], {}      # every tool this turn ran, with what it was asked and what came back
        self.started = {"n": 0}  # tools the agent has started, known or not yet
        self.said_early, self.quick_said, self.parts = "", "", []

    async def run(self):
        self.hold = asyncio.create_task(self.filler())
        try:
            question = self.question()
            self.thread = free_thread()
            if self.now_entry:
                self.tools.append(self.now_entry)
            answer, visual = await self.work_out(question)
            await self.finish(answer, visual)
        except asyncio.CancelledError:
            self.cut_off()
            raise
        except Exception as e:
            await self.failed(e)

    def question(self) -> str:
        """What the agent is asked: the speaker's words, with what it needs to know in front."""
        heard, qid, said, spk, redirect_note = self.heard, self.qid, self.said, self.spk, self.redirect_note
        question = shared_context(heard)
        if redirect_note:
            question = redirect_note + "\n\n" + question
        inflight[heard] = time.time()
        if self.cube.unsaid:
            question = (f"(Only this much of your last reply was spoken before asking if he wanted the rest: "
                        f"\"{self.cube.unsaid}\" If he wants more, carry on from there in the same short way.) {question}")
            self.cube.unsaid = None
        question, self.now_entry = with_now(question)
        # Whose words these were, for anything the answer sends, pays or deletes (action_gate).
        note_turn(qid, source="voice", heard=heard, device=self.cube.device, score=spk.get("score"), why=said.spk_why,
                  voice=whose_voice(spk, said.action))
        return question

    async def work_out(self, question: str) -> tuple:
        """(the answer left to say, the canvas) to the question."""
        heard, qid, tools = self.heard, self.qid, self.tools
        # Once a canvas starts, the sentences before it are the whole spoken answer: they are
        # checked and said while the rest is still being written, and the canvas fills in on
        # the screen as it comes, so the detail never holds up the answer.
        early = self.early = {"text": None, "seen": asyncio.Event(), "last": 0.0, "sig": "", "sent": False}
        collecting = asyncio.create_task(self.collect(question, early))
        seen = asyncio.create_task(early["seen"].wait())
        # The quick voice starts on the same question at the same moment (fast.Responder). A
        # question that needs no lookup it answers at once, under the same gate, and the
        # agent's turn is let go; anything else it passes on, and the agent answers.
        quick_q = stamped(question)
        quick = asyncio.create_task(responder.answer(quick_q)) if may_race(heard, self.redirect_note) else None
        # The split judge reads the same words at the same moment (SplitService.py). Several separate
        # things are answered as parts side by side, but only while nothing has been said or
        # done: the agent's turn has started nothing but reads, and no answer has begun.
        splitting = asyncio.create_task(splitter.judge(heard)) if may_split(heard, self.redirect_note) else None
        try:
            await self.race(collecting, seen, quick, splitting, quick_q)
            if splitting is not None and not splitting.done():
                splitting.cancel()
            if self.parts:
                await self.say_parts(collecting, seen, quick)
                answer, visual = "", None
            elif self.quick_said:
                # Said by the quick voice: the agent's turn on it is interrupted, not waited for.
                self.hold.cancel()
                seen.cancel()
                collecting.cancel()
                answer, visual = self.quick_said, None
            else:
                if quick is not None:
                    quick.cancel()
                seen.cancel()
                await self.say_early(collecting)
                answer, visual = shown_part(await collecting, qid)
        except BaseException:
            # Cut off, superseded or failed: the session's turn goes with it.
            seen.cancel()
            collecting.cancel()
            for t in (quick, splitting):
                if t is not None:
                    t.cancel()
            raise
        if self.said_early:
            answer = ""          # already said; only the canvas is left
            if not visual and early["sent"]:
                log.warning("canvas %s: the last of it was not worth a screen; leaving what is up", qid)
            elif not visual:
                log.warning("canvas %s: said the detail was on his screen, but no canvas came: %r",
                            qid, self.said_early[:160])
        elif early["sent"] and not visual:
            close_canvas("not part of the answer")
        if not self.quick_said and not self.parts:       # those answers have already passed the gate
            answer, visual = await gated(answer, visual, heard, tools, qid, self.collect, self.retrying, voice=True)
        return answer, visual

    async def race(self, collecting, seen, quick, splitting, quick_q: str):
        """The agent, the quick voice and the split judge side by side, until one of them has it.
        Left in self.parts or self.quick_said when it is not the agent."""
        qid, heard, tools, spoken, early = self.qid, self.heard, self.tools, self.spoken, self.early
        waiting = {collecting, seen} | ({quick} if quick else set()) | ({splitting} if splitting else set())
        while True:
            done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            if splitting is not None and splitting in done:
                waiting.discard(splitting)
                got = splitting.result()
                why_not = split_refused(collecting, tools, self.started["n"], self.now_entry,
                                        bool(spoken or early["text"])) if got["parts"] else ""
                split_verdict(qid, got, bool(got["parts"]) and not why_not, why_not)
                if got["parts"] and not why_not:
                    self.parts = got["parts"]
                    break
                if not done - {splitting}:
                    continue
            if quick is None or quick not in done:
                break
            waiting.discard(quick)
            got = quick.result()
            if got["text"] and not early["text"] and qid not in by_code:
                self.quick_said = await quick_checked(got["text"], heard, self.now_entry, qid, got["ms"], voice=True,
                                                      message=quick_q)
                if self.quick_said:
                    break
            else:
                log.info("quick voice on %s passed in %d ms (%s)", qid, got["ms"], got["why"] or "the agent answers")

    async def say_parts(self, collecting, seen, quick):
        """Answer the several things the speaker asked for, each on its own."""
        # The agent's turn on the whole of it is let go; the parts run side by side, each said
        # as it comes back.
        self.hold.cancel()
        seen.cancel()
        collecting.cancel()
        if quick is not None:
            quick.cancel()
        self.work = any(p["do"] == "work" for p in self.parts)
        outs = await answer_parts(self.parts, self.heard, self.qid, his_sessions, self.say_part)
        for o in outs:
            self.tools.extend((o or {}).get("tools") or [])

    async def say_early(self, collecting):
        """Say the sentences before a canvas while the canvas is still being written."""
        early, tools, heard, qid = self.early, self.tools, self.heard, self.qid
        if not collecting.done() and (early["text"] or "").strip():
            first = canvases.trim_spoken(early["text"])
            prog = in_progress() + lookups_out(tools)
            verdict = await speech_gate.check(voice_rules(first, True), heard, tools, prog, "reply",
                                              shown="a canvas, being written as this is said",
                                              context=just_before(heard))
            gate_log(verdict, first, qid, "reply", 0, heard, tools, prog)
            if verdict["verdict"] != "broken" and first.strip():
                self.said_early = first
                self.hold.cancel()
                await self.release(first)

    async def say_part(self, text, kind, unsaid):
        """One part of a split request, said as it comes back."""
        utt, spoken, qid, me, sentences = self.utt, self.spoken, self.qid, self.me, self.sentences
        if getattr(me, "cut_cause", ""):
            return
        if kind == "line" and not self.work:
            # Covers the wait, the way a lookup's line does; not part of the answer.
            if not spoken and not utt.get("_answered"):
                utt["filler"].append(text)
                await sentences.put(text)
                broadcast(type="status", id=qid, text=text, kind="filler")
            return
        await self.release(text, briefed=True)
        if unsaid and (shown := voice_rules(unsaid, False)):
            broadcast(type="reply", id=qid, text=" " + shown)

    async def filler(self):
        # The main agent stays quiet until it knows. Once it goes to look something up and
        # hasn't started its answer shortly, one line covers the wait: what it is looking at,
        # named from the command actually running ("Checking your calendar."), so it is true
        # and says something (fast.waiting_line). Nothing of the question is in it, and
        # nothing it might find. A command with no plain name gets no line at all. An answer
        # written from what it already has is never covered: a wait line in front of "No."
        # is longer than the answer.
        utt, spoken, heard, qid = self.utt, self.spoken, self.heard, self.qid
        sentences, tools, looking = self.sentences, self.tools, self.looking
        began = time.monotonic()
        # "Start a job: ..." in so many words is a job being started from the first moment.
        job = fast.asks_job(heard)
        if not job:
            await looking.wait()
        await asyncio.sleep(max(0.0, FILLER_AFTER - (time.monotonic() - began)))
        # A short answer already being written is usually done in a moment; give it
        # that moment rather than covering it with a line.
        for _ in range(20):
            if spoken or not self.message:
                break
            await asyncio.sleep(0.1)
        # The command is known a moment after the tool starts (its whole message).
        text = "Getting that started." if job else None
        for _ in range(0 if job else 8):
            text = next((x for e in reversed(tools) if (x := fast.waiting_line(e.split(" -> ")[0]))), None)
            if text or spoken or utt.get("_answered"):
                break
            await asyncio.sleep(0.1)
        # Not once the speaker has moved on to another question, or over another answer.
        if text and not spoken and not utt.get("_answered") and self.cube.vad is None and not self.cube.voice.locked():
            utt["filler"].append(text)
            await sentences.put(text)
            broadcast(type="status", id=qid, text=text, kind="filler")

    async def release(self, text, briefed: bool = False):
        """Speak the final answer, sentence by sentence, exactly once. briefed: already cut to
        what is said aloud (a part of a split request, by its own ask_text)."""
        utt, spoken, heard, qid, me, sentences = self.utt, self.spoken, self.heard, self.qid, self.me, self.sentences
        first = True
        utt["_answered"] = True       # a filler that has made no sound yet is never said now
        text, unsaid = text.strip(), ""
        if not spoken and self.held is None and not briefed:
            # The answer to a yes or no question is said as the word and a few words at most.
            # The rest goes to the screen with it and is never read out; the speaker can ask for it.
            text, unsaid = brief(text, heard)
        # The first chunk goes at the earliest clause, since time to first audio is
        # the latency people hear; the rest one sentence at a time.
        lead, rest = take_speakable(text, True)
        chunks = ([lead] if lead else []) + [c for c in re.split(r"(?<=[.!?])\s+|\n+", rest) if c.strip()]
        utt["intended"] = (utt["intended"] + " " + text).strip()
        for chunk in chunks:
            chunk = voice_rules(chunk, first)
            if not chunk:
                continue
            # Hard rule: at most four sentences in a reply, whatever the model wrote.
            if utt.get("_nsent", 0) >= brevity.MAX_SENTENCES:
                break
            chunk = brevity.enforce(chunk, brevity.MAX_SENTENCES - utt.get("_nsent", 0))
            utt["_nsent"] = utt.get("_nsent", 0) + max(1, len(brevity.sentences(chunk)))
            broadcast(type="reply", id=qid, text=(" " if spoken or self.held else "") + chunk)
            if self.held is not None:
                self.held.append(chunk)
                utt["held"].append(chunk)
                continue
            if getattr(me, "cut_cause", ""):
                return
            me.spoke = True
            spoken.append(chunk)
            utt["sentences"].append(chunk)
            await sentences.put(chunk)
            first = False
            if len(" ".join(spoken).split()) >= SPOKEN_WORD_CAP:
                # Long enough to stop being a conversation: finish this sentence,
                # keep the rest, and offer it instead of reading it all out.
                self.held = []
        if unsaid and (shown := voice_rules(unsaid, False)):
            broadcast(type="reply", id=qid, text=" " + shown)

    async def collect(self, prompt: str, watch: dict | None = None) -> str:
        """Run one message through the Sunday session and return its final answer (brain).
        watch: the answer's canvas, followed as it is written (watch_canvas)."""
        qid, heard = self.qid, self.heard

        def follow(kind, delta, writing, answered):
            self.message = writing
            if kind == "text" and watch is not None and not answered:
                watch_canvas(watch, self.message, qid, heard)
            elif kind == "tool":
                self.started["n"] += 1
                self.looking.set()
                broadcast(type="status", id=qid, text=TOOL_LABELS.get(delta, "Working"), kind="tool")
                task("update", "q-" + qid, status=TOOL_LABELS.get(delta, "Working"))
        try:
            return await brain(self.thread, prompt, qid, self.tools, self.uses, follow)
        finally:
            self.message = ""

    def retrying(self):
        # Quiet while it works it out again: no filler, but the popup keeps showing work.
        self.hold.cancel()
        broadcast(type="status", id=self.qid, text="Rewriting the answer", kind="retry")
        task("update", "q-" + self.qid, status="Working")

    async def finish(self, answer: str, visual):
        """Say the answer, then what is written down once all of it is out."""
        said, spk, qid, heard = self.said, self.spk, self.qid, self.heard
        me, utt, spoken, sentences = self.me, self.utt, self.spoken, self.sentences
        # The answer is decided: no filler goes in front of it from here.
        self.hold.cancel()
        t_ready = time.monotonic()
        if visual and (answer.strip() or self.said_early):
            # On the screen as the first words of it are said, so "it's on your screen" is true.
            show_canvas(visual, qid, "reply", heard, voice_rules(answer or self.said_early, True))
        if answer.strip():
            await self.release(answer)
        if self.held and " ".join(self.held).strip():
            utt["sentences"].append("Want the rest?")
            await sentences.put("Want the rest?")
            self.cube.unsaid = "".join(spoken).strip()
        self.hold.cancel()
        task("update", "q-" + qid, status="Answering")
        await sentences.put(None)
        await self.speaker
        # The stopwatch: every spoken turn's steps from the speaker's last word, in the speech log.
        stopwatch = self.cube.stopwatch(qid, heard, utt, said.t_end0, said.t_text, t_ready, said.end_why0,
                                        "split" if self.parts else "quick" if self.quick_said else "code" if qid in by_code else "agent")
        log.info("stopwatch %s: text %s ms, first sound %s ms, answer %s ms (%s)%s", qid, stopwatch["text_ms"],
                 stopwatch["first_sound_ms"], stopwatch["answer_ms"], stopwatch["by"],
                 f", said first: {stopwatch['waiting_line']!r}" if stopwatch["waiting_line"] else "")
        reply = "".join(spoken).strip()
        if utt.get("suppressed"):
            # Only what went out: a line the repeat guard refused was never said, and a reply
            # it refused whole is silence, with no follow-up window after it.
            reply = "".join(c for c in spoken if c in utt["sentences"]).strip()
        log_said(utt)
        broadcast(type="done", id=qid)
        task("end", "q-" + qid)
        notes.log("assistant", (reply if reply or not utt.get("suppressed")
                                else "[said nothing: all of it repeated what he had just heard]")
                  + (f" [on his screen: {visual['title'] or 'the detail'}]" if visual else ""))
        last_turn["heard"] = heard
        inflight.pop(heard, None)
        if reply and not self.barge and self.segment is not None and spk.get("emb") is not None \
                and (spk.get("speech_s") or 0) >= 1.0 and said.action != "reject" \
                and (voiceprint.centroid is not None or not (self.playing or computer_playing())):
            # Answered: the speaker's, if a follow-up comes and it sounds like the same voice (with a
            # computer playing, only once there is a voiceprint to check it against).
            passive["pending"] = {"answered_at": time.time(), "spk": spk,
                                  "meta": {"device": self.cube.device, "seconds": spk.get("speech_s"), "text": heard,
                                           "score": spk.get("score")}}
        await self.cube.follow_up(me, reply)

    def cut_off(self):
        """The turn was cancelled: what was said of it is written down."""
        qid, heard, me, utt, spoken = self.qid, self.heard, self.me, self.utt, self.spoken
        inflight.pop(heard, None)
        self.hold.cancel()
        self.speaker.cancel()
        cause = getattr(me, "cut_cause", "") or "disconnect"
        log_said(utt, cause)
        if cause == "superseded" and not spoken:
            log.info("dropped a stale answer to: %s", heard)
            notes.log("assistant", "[superseded by a newer question, not answered]")
        else:
            notes.log("assistant", "".join(spoken).strip() + " [interrupted]")
        broadcast(type="done", id=qid, interrupted=True, cause=cause)
        task("end", "q-" + qid)

    async def failed(self, e: Exception):
        """The turn failed: every screen is told."""
        qid, heard, utt = self.qid, self.heard, self.utt
        inflight.pop(heard, None)
        self.hold.cancel()
        self.speaker.cancel()
        log.exception("turn failed")
        log_said(utt, "error")
        broadcast(type="done", id=qid, error=str(e)[:200])
        task("end", "q-" + qid)
        await self.cube.send(type="error", text=str(e)[:200])


class CubeSession:
    def __init__(self, ws):
        self.ws = ws
        self.device = "cube"
        self.vad = None
        self.listen_started = 0.0
        self.last_audio = 0.0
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
        self.over_audio = deque()      # (first sample, samples) of the open ear, the last OVER_KEEP seconds
        self.over_n = 0                # samples heard by the open ear since it opened
        self.over_base = 0             # the sample the open ear's detector counts from
        self.over_seg = None           # what the speaker is saying over it now, until it is decided
        self.over_stats = {"from": 0, "speech": 0, "own": 0, "read": 0, "partials": 0}
        # Always listening: the open ear while it is quiet. Speech there opens a listen of its own.
        self.always_sent = None        # what this device was last told: listen all the time or not
        self.over_idle = False         # the open ear's last audio was heard while quiet
        self.idle_vad = None           # the speech detector on what the open ear hears while quiet
        self.idle_base = 0             # the sample idle_vad counts from
        self.idle_heard = None         # speech it is weighing before listening to it: {start, busy, score}
        self.idle_skip = False         # speech plainly not the owner's: passed over until it stops
        self.idle = False              # the open listen began from always listening
        self.over_levels = deque(maxlen=500)   # dBFS of each 20 ms the open ear heard, the last 10 s
        self.wake_info = None          # the last wake word's report: prob, level, the cube's echo figures
        self.preroll = None            # the wake word itself, the 1.5 s before it fired
        self.hold = False              # this wake's chime, ring and overlay wait for the speaker check
        self.spk_ok = False            # the speaker check has cleared this wake
        self.spk_busy = False
        self.spk_early = None          # the last score taken while the speaker was still talking
        self.spk_next = SPEAKER_EARLY_S   # seconds heard at which a held wake is scored next
        self.enroll_until = 0.0        # the next follow-up window here is the owner's enrollment, until then
        self.followup = False
        self.qid = None
        self.by_word = False           # this listen began with the wake word, which must be heard in it
        self.words_ok = False          # words have been heard: only then does it chime, light or show
        self.words_busy = False
        self.duck_later = []           # devices talking at the wake, turned down once words are heard
        self.sounding = None           # its speaker heard in the room, as it reports; None: it never has
        self.heard_until = -1e9        # when its speaker was last heard in the room, echo tail included
        self.turned_down = 0.0         # when what it was saying was last turned down or stopped
        self.turned_down_why = ""
        self.listen_due = 0.0          # when a reply last asked it for a follow-up window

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
        """A listen ends with nothing to answer: the mic closes and its card goes."""
        await self.send(type="stop_listening")
        await self.send(type="idle")
        broadcast(type="idle", id=qid)

    async def dropped(self, qid):
        """What the speaker said is not answered: its card goes, and the device idles if nothing else is on."""
        broadcast(type="idle", id=qid)
        await self.idle_if_done()

    async def confirm(self, qid, heard: str, line: str, followup: bool = False):
        """A command done: its question and the few words that confirm it, shown and said. In a
        follow-up or always-listening listen that did not open with its name, the command still
        runs, but the speaker's words are not shown: nothing has said they were for Sunday."""
        if not followup or nonspeech.opens_with_name(heard):
            broadcast(type="heard", id=qid, text=heard)
        broadcast(type="reply", id=qid, text=line)
        await self.announce(line, qid, "command")
        await self.idle_if_done()

    async def speech(self, data, seq=None):
        """Send one frame of speech through the outbox. It never waits on a lost link: the
        frame stays in the outbox, the voice goes on being made, and the cube is sent it
        when it reconnects."""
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
                        await self.on_audio(msg)
                    elif self.over_vad is not None:
                        seed = self.on_over_audio(msg)
                        if seed is not None and self.vad is not None:
                            # Always listening heard speech: what it held from just before it began
                            # goes into the listen first, then the live audio after it.
                            await self.on_audio(seed)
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
            self.over_open(False)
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
        self.over_open(bool(data.get("on")))

    async def _on_stopped(self, data: dict):
        # The speaker said "stop" or pressed the button: the cube has gone quiet, so stop
        # sending it the rest of whatever was being said.
        log.info("stopped on %s by %s", self.device, data.get("by", "stop"))
        self.box.forget()
        self.cut_off("stop")
        self.play_until = time.monotonic()

    async def _on_preroll(self, data: dict):
        # The Mac's wake word itself, sent once the wake was cleared.
        self.preroll = decode_pcm(data.get("pcm"))
        if self.hold and not self.spk_ok and self.vad is not None:
            spawn(self.early_check("wake word"))
        if self.by_word and not self.words_ok and self.vad is not None:
            spawn(self.word_check())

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
        if word:
            self.wake_info = {k: data.get(k) for k in ("prob", "level", "sure", "floor", "echo", "by", "lead")}
            self.preroll = decode_pcm(data.get("preroll"))
        if word and self.ear:
            # Never awaited here: audio held on the Mac only follows the verdict.
            spawn(self.ear_wake(data.get("sure", True)))
            return
        if self.ear and not self.away and (hearing := cubes_hearing()):
            # Its follow-up window would hear the cube's voice as the speaker's.
            await self.standdown(f"follow-up window: {', '.join(c.device for c in hearing)} is talking "
                                 "and hears him itself")
            return
        if word and not self.ear and await self.cube_yields():
            return
        await self.on_wake(word, data.get("sure", word))

    _ON = {"hello": _on_hello, "presence": _on_presence, "hw_mute": _on_hw_mute, "unmute": _on_unmute, "light": _on_light,
           "playing": _on_playing, "ear": _on_ear, "stopped": _on_stopped, "preroll": _on_preroll, "wake": _on_wake}


    async def standdown(self, why: str):
        log.info("%s stands down: %s", self.device, why)
        if self.vad is not None:
            self.vad = None
        if self.barge is not None:
            await self.release_barge(self.barge, go_on("stood down: " + why), "", getattr(self, "qid", None))
        await self.send(type="standdown", why=why)
        if any(c.barge and self in c.barge["devices"] for c in cubes if c is not self):
            # The other device took this wake and the speaker is talking over this one: stay ducked.
            await self.send(type="duck", on=True)

    async def cube_yields(self) -> bool:
        """A cube wake: the cube has priority, unless the Mac was already cleared for this
        same word or is still listening to the speaker, or the wake is the Mac saying "Sunday" in a
        reply."""
        now = time.monotonic()
        arb.cube_woke_at = now
        arb.cube_woke.set()
        at_mac = [c for c in cubes if at_it_now(c)]
        if at_mac and now - arb.ear_cleared_at >= EAR_LATE_CUBE:
            # The speaker is at a computer: its ear hears from a foot away and answers there. Its
            # report of this same word is waited for, as the Mac waits for the cube's otherwise.
            log.info("%s waits up to %d ms for %s: he is at it", self.device, EAR_WAIT * 1000, at_mac[0].device)
            arb.cube_waiting += 1
            arb.ear_went.clear()
            try:
                await asyncio.wait_for(arb.ear_went.wait(), EAR_WAIT)
            except asyncio.TimeoutError:
                pass
            finally:
                arb.cube_waiting -= 1
            now = time.monotonic()
        mac = arb.ear_dev
        # The listen the Mac went ahead with, still open: this is the speaker going on there.
        mac_listening = mac is not None and mac.vad is not None and not mac.followup and mac.is_open()
        if now - arb.ear_cleared_at < EAR_LATE_CUBE or mac_listening:
            if mac is not None and mac.vad is not None and not mac.words_ok and not at_it_now(mac):
                # The Mac went ahead on a sound or a far-off word and has heard nothing
                # yet; the cube heard the name itself, so the speaker is by the cube: it answers.
                await mac.standdown("the cube heard it, and the Mac had heard no words yet")
            else:
                await self.standdown("he is at the Mac, and it heard him" if mac is not None and at_it_now(mac)
                                     else "the Mac already took this wake" if now - arb.ear_cleared_at < EAR_LATE_CUBE
                                     else "the Mac is already listening to him")
                return True
        if others_saying_trigger(self):
            await self.standdown("heard another device say its own trigger word")
            return True
        return False

    async def ear_wake(self, sure: bool):
        """A wake from the Mac: held until the cube has had its chance, unless the speaker is at this
        computer now (at_it_now), when it answers where the speaker is."""
        now = time.monotonic()
        # The open ears' stretches are only taken over once the Mac goes ahead (on_wake): a
        # wake that stands down here leaves them to finish what they heard.
        if others_saying_trigger(self):
            await self.standdown("another device is saying its own trigger word")
            return
        cubes_here = [c for c in speakers() if not c.ear and not c.hw_muted]
        if self.away:
            why = "away from home"
        elif not cubes_here:
            why = "no cube listening"
        else:
            if hearing := cubes_hearing(now):
                await self.standdown(f"{', '.join(c.device for c in hearing)} could be heard when the word was said")
                return
            if listening := cubes_listening(now):
                await self.standdown(f"{', '.join(c.device for c in listening)} is already listening to him")
                return
        if not self.away and cubes_here and at_it_now(self):
            if now - arb.cube_woke_at < EAR_CUBE_BEFORE and not arb.cube_waiting:
                await self.standdown("the cube heard it first and is answering")
                return
            why = f"he is at it (used {time.time() - self.used_at:.0f} s ago)"
        elif not self.away and cubes_here:
            if now - arb.cube_woke_at < EAR_CUBE_BEFORE:
                await self.standdown("the cube heard it")
                return
            arb.cube_woke.clear()
            try:
                await asyncio.wait_for(arb.cube_woke.wait(), EAR_WAIT)
                await self.standdown(f"the cube heard it {(arb.cube_woke_at - now) * 1000:.0f} ms later")
                return
            except asyncio.TimeoutError:
                why = f"the cube did not hear it in {EAR_WAIT * 1000:.0f} ms"
            if hearing := cubes_hearing():
                await self.standdown(f"{', '.join(c.device for c in hearing)} started talking and hears him itself")
                return
        log.info("%s goes ahead: %s", self.device, why)
        arb.ear_cleared_at = time.monotonic()
        arb.ear_dev = self
        arb.ear_went.set()
        await self.on_wake(True, sure)
        # hold: the ding waits for the brain's "speech", which it sends once the wake word is
        # heard in what the Mac sends (and, enforcing, once the voice is the speaker's).
        await self.send(type="go", hold=True)


    async def on_wake(self, word: bool = True, sure: bool = True):
        # Waking it while it talks cuts that answer, or an announcement, off. A question
        # still being looked into carries on until the speaker asks a newer one.
        if not word and self.vad is not None:
            log.info("follow-up window already open; ignoring the second")
            return
        over_woken()
        if word:
            for c in list(cubes):
                if c is not self:
                    c.drop_idle(f"a wake on {self.device}")
        if not word and muted:
            await self.send(type="stop_listening")
            await self.send(type="idle")
            return
        if not word and AUDIO_GATE and computer_playing() and time.monotonic() >= self.enroll_until:
            log.info("discarded follow-up window: computer audio playing on %s", ", ".join(playing_machines()))
            await self.send(type="stop_listening")
            await self.send(type="idle")
            return
        # The speaker spoke to Sunday while it talks: nothing is cut off yet. Every device saying
        # something keeps saying it, ducked, until the speaker's words show whether they need it to
        # stop (BargeInService.py). This device ducks itself; the others are told to.
        # Words first: a cough turns nothing down (heard_words).
        talking = [d for d in [self] + [c for c in cubes if c is not self] if d.is_talking()]
        self.open_mic(followup=not word, sure=word and sure)
        self.duck_later = [d for d in talking if d is not self]
        if self.words_ok:
            await self.duck_others()
        self.barge = self.barge_context(talking) if talking else None
        if self.barge:
            log.info("barge-in on %s while %s talking: ducked once words are heard, not cut", self.device,
                     ", ".join(d.device for d in talking))
        if self.by_word and self.preroll is not None:
            spawn(self.word_check())
        if self.hold and self.preroll is not None:
            # The wake word alone may already be plainly the owner's: then the chime comes at once.
            spawn(self.early_check("wake word"))

    async def early_check(self, what: str):
        """While a held wake listens: score what there is so far, and clear it the moment it
        is plainly the owner's voice. Anything less waits for the whole utterance, unseen and unheard."""
        if self.spk_busy or self.spk_ok or not self.hold:
            return
        self.spk_busy = True
        qid = self.qid
        try:
            audio = self.preroll if what == "wake word" else self.wake_audio()
            spk = await speaker_score(audio)
            self.spk_early = spk
            if self.qid != qid or self.vad is None:
                return
            action, why = speaker_action(spk, barge=bool(self.barge), playback=own_playback(self.wake_info))
            if spk.get("verdict") == "accept" and action == "pass":
                log.info("speaker check (%s) on %s: %.3f, his voice: chime %.0f ms after the wake", what, self.device,
                         spk["score"], (time.monotonic() - self.listen_started) * 1000)
                await self.verified()
            else:
                log.info("speaker check (%s) on %s: %s %s, holding the chime (%s)", what, self.device,
                         spk.get("score"), spk.get("verdict"), why)
        finally:
            self.spk_busy = False

    async def verified(self):
        """The voice is the speaker's: once words have been heard too, the device chimes and lights,
        and the overlay shows."""
        if self.spk_ok:
            return
        self.spk_ok = True
        if self.words_ok:
            await self.show()

    async def word_check(self):
        """A wake word: is "Sunday" itself in the second before it fired? Then the words the speaker
        goes on to say clear it (words_in). Either way nothing chimes, lights, shows or turns
        down until the speaker's words are heard (partial()): a cough, a click, a dish set down or a
        television never get that far."""
        if self.words_ok or self.words_busy or self.preroll is None:
            return
        self.words_busy = True
        qid, began = self.qid, time.monotonic()
        try:
            text, scored = await asyncio.get_running_loop().run_in_executor(
                None, transcribe_scored, self.preroll[-int(WORD_CHECK_S * RATE):], False)
        except Exception:
            log.exception("wake word check failed")
            return
        finally:
            self.words_busy = False
        if self.qid != qid or self.vad is None or self.words_ok:
            return
        ms = (time.monotonic() - began) * 1000
        named = nonspeech.wake_word_heard(text, scored)
        if named and nonspeech.wake_word_heard(said_lately(began - 3.0)):
            named = False      # a word like its name, in what a device was just saying itself
        if named:
            # Its name alone is not a request: nothing chimes until the speaker's words are in (words_in).
            log.info("wake word heard on %s in %.0f ms: %s; nothing chimes until his words are in",
                     self.device, ms, text)
            self.named = True
        elif self.ear and self.barge and self in self.barge["devices"]:
            # Woken while it talks here, with no name in the wake word: that is its own reply. The
            # mic closes now rather than holding the open ear off for seconds, or still being open
            # when the reply ends and the speaker goes on without its name. The speaker's words over the reply are
            # the open ear's to hear.
            log.info("no wake word in the wake on %s over its own reply (%.0f ms, %r): the mic closes",
                     self.device, ms, text)
            self.log_heard(qid, text, discarded="no words: no name in a wake over its own reply")
            self.vad = None
            await self.release_barge(self.barge, go_on("no name over its own reply"), "", qid)
            await self.close_mic(qid)
        else:
            # Its name may still turn up in what the speaker goes on to say (words_in).
            log.info("no wake word in the wake on %s (%.0f ms, %r): nothing chimes, lights or shows until "
                     "words are heard", self.device, ms, text)

    async def words_in(self, text: str, scored: list):
        """A running transcript of a listen not yet cleared. A plain stop or mute clears it at
        once. Anything else takes real words besides its name: after its name in the wake word,
        or with its name in what the speaker goes on to say. A wake word wake with no name heard is never
        cleared, on the cube as on the Mac: whatever woke it, the speaker was not talking to Sunday. In a
        follow-up window real words are enough. Then those words must read as the speaker's and said to
        Sunday (words_for_sunday)."""
        plain = " ".join(text.split())
        if MUTE_SAID.match(plain) or STOP_SAID.match(plain) or bargein.STOP.match(plain):
            await self.heard_words("a stop")
            return
        if not words_past_name(text, scored):
            return
        if self.named:
            why = "words after its name"
        elif nonspeech.wake_word_heard(text, scored):
            self.named = True
            why = "its name, as he goes on"
        elif self.by_word:
            return     # a wake no name has cleared: a cough, a television or the room, until its name turns up
        else:
            why = "words"
        # Off the running transcripts, so a stop said meanwhile is still caught at once.
        self.ask_if_his(why, text)

    def ask_if_his(self, why: str, text: str):
        """Put these words to words_for_sunday: now, or next if it is already asking."""
        self.said_next = (why, text)
        if not self.said_busy:
            self.said_busy = True
            spawn(self.words_for_sunday())

    async def words_for_sunday(self):
        """The newest words that would clear this listen, put to the question whether they are
        the speaker's: the voice by the speaker check, or else words the directed judge reads as said to
        Sunday (a judge with no verdict in time lets them through). Until one says so nothing
        chimes, lights, turns down or shows. Words that came in while it asked are asked about
        next, so a first fragment never holds up the rest. Nothing is dropped here: what the speaker said
        is decided when the speaker stops."""
        qid, vad = self.qid, self.vad
        try:
            while self.said_next and self.qid == qid and self.vad is vad and not self.words_ok:
                (why, text), self.said_next = self.said_next, None
                n = len(nonspeech.words(text))
                if n <= self.said_upto:
                    continue
                self.said_upto = n
                spk = await speaker_score(self.wake_audio())
                score = spk.get("score")
                verdict = None
                if score is not None and score >= SPEAKER_HIS:
                    # The owner's voice clears the chime and the duck. With no name or wake (a follow-up,
                    # always listening), the speaker's words still show only with `heard`, once the final judge
                    # accepts them.
                    ok, by = True, f"his voice, {score:.2f}"
                elif n < 2:
                    continue        # one word is too little for the judge, which calls it overheard
                elif self.idle and score is not None and score < not_his_line(self):
                    continue        # always listening: plainly someone else's, dropped when it ends
                else:
                    verdict = await directed(text, self.idle)
                    ok, by = verdict is not False, "said to Sunday" if verdict else "no verdict in time"
                if self.qid != qid or self.vad is not vad or self.words_ok:
                    return
                if ok:
                    self.judged = by == "said to Sunday"
                    if verdict is True:
                        self.show_ok = True     # no verdict in time clears the listen, but shows nothing
                    await self.heard_words(f"{why}; {by}")
                    return
                log.info("words on %s read as overheard (voice %s): nothing shows yet: %s", self.device,
                         "unscored" if score is None else f"{score:.2f}", text[:80])
        finally:
            if self.qid == qid and self.vad is vad:
                self.said_busy = False      # otherwise the next listen has begun, and is its own

    async def heard_words(self, why: str):
        """Words, not a sound: whatever was talking turns down for the speaker now, and once the voice
        is the speaker's too (when that is checked) the device chimes and lights and the overlay shows."""
        if self.words_ok:
            return
        self.words_ok = True
        log.info("words on %s (%s), %.0f ms after the mic opened", self.device, why,
                 (time.monotonic() - self.listen_started) * 1000)
        await self.duck_others()
        if not self.hold or self.spk_ok:
            await self.show()

    async def duck_others(self):
        devs, self.duck_later = self.duck_later, []
        for dev in devs:
            await dev.send(type="duck", on=True)

    async def show(self):
        await self.send(type="speech")
        if self.show_pending and not self.unmute_only:
            broadcast(type="listening", id=self.qid, device=self.device, ear=self.ear, followup=self.followup)
        self.show_pending = False

    def wake_audio(self) -> np.ndarray:
        """The wake word, if the device sent it, and everything heard since."""
        parts = ([self.preroll] if self.preroll is not None else []) + \
            ([np.concatenate(self.heard_audio)[MIC_SETTLE:]] if self.heard_audio else [])
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def saying_now(self) -> list:
        """The answers and announcements this device is saying or still has to finish."""
        return [t for t in self.turns if not t.done() and (getattr(t, "talking", False) or getattr(t, "voiced", False))] \
            + [t for t in self.announcing if not t.done()]

    def is_talking(self) -> bool:
        return bool(self.saying_now()) or self.voice.locked() or self.play_until > time.monotonic() \
            or bool(self.sounding)

    def barge_context(self, devices: list) -> dict:
        tasks = [(d, t) for d in devices for t in d.saying_now()]
        utts = [getattr(t, "utt", None) or {} for _, t in tasks]
        # All sent and still playing on the device: what it is saying is its last utterance.
        utts += [d.last_utt for d in devices if d.last_utt and d.play_until > time.monotonic()
                 and not any(x is d for x, _ in tasks)]
        return {"at": time.time(), "devices": devices, "tasks": tasks, "early": "",
                "question": " / ".join(u.get("question", "") for u in utts if u.get("question")),
                "saying": " ".join((u.get("intended") or " ".join(u.get("sentences", []))) for u in utts).strip(),
                "talking": [{"qid": getattr(t, "qid", None), "device": d.device, "source": (getattr(t, "utt", None)
                             or {}).get("source", "")} for d, t in tasks]}

    async def stop_everything(self, why: str):
        """The speaker said stop: every answer still being written or said and every announcement
        is cancelled on every device, not only what looks like it is playing, so nothing
        more of it is sent after the stop."""
        me = asyncio.current_task()
        everyone = list(dict.fromkeys([self] + list(cubes)))
        cut = [(d, t) for d in everyone for t in list(d.turns) + list(d.announcing) if t is not me and not t.done()]
        log.info("%s: silencing %s; cancelling %d answer(s) and announcement(s)", why,
                 ", ".join(d.device for d in everyone), len(cut))
        await self.silence(everyone, "stop", cut)

    async def silence(self, devices: list, cause: str, tasks=()):
        """Stop at once: every answer and announcement speaking on these devices."""
        for _, t in tasks:
            if not t.done():
                t.cut_cause = cause
                t.cancel()
        for dev in devices:
            dev.cut_off(cause)
            await dev.send(type="stop_audio")
            dev.play_until = time.monotonic()

    async def release_barge(self, barge: dict, verdict: dict, heard: str, qid) -> str:
        """Act on a barge-in decision and log it: "stop" silences, "redirect" cuts what was
        being said so the speaker's correction is answered, "continue" puts the volume back."""
        if self.barge is barge:
            self.barge = None
        devices = list(dict.fromkeys(barge["devices"] + [self]))
        alive = [(d, t) for d, t in barge["tasks"] if not t.done()]
        decision = verdict["decision"]
        speech_log({"kind": "barge", "at": time.time(), "qid": qid, "device": self.device, "text": heard,
                    "decision": decision, "reason": verdict.get("reason", ""), "by": verdict.get("by", ""),
                    "ms": verdict.get("ms", 0), "echo_words": verdict.get("echo", 0), "talking": barge["talking"], "question": barge["question"],
                    "saying": barge["saying"][-300:], "still_talking": [d.device for d in devices if d.is_talking()],
                    "after_s": round(time.time() - barge["at"], 2), "wake": not barge.get("over")})
        log.info("barge-in %s (%s, by %s in %d ms): %s", decision.upper(), verdict.get("reason", ""),
                 verdict.get("by", ""), verdict.get("ms", 0), heard or "(nothing)")
        if decision == "stop":
            await self.silence(devices, "stop", alive)
            return decision
        if decision == "redirect":
            for _, t in alive:
                t.cut_cause = "redirect"
                t.cancel()
            for dev in devices:
                if any(d is dev for d, _ in alive) or (dev.play_until > time.monotonic() and not dev.voice.locked()):
                    await dev.send(type="stop_audio")
                    dev.play_until = time.monotonic()
            if alive:
                # Let what was cut record itself, so the correction is answered knowing it.
                await asyncio.wait([t for _, t in alive], timeout=3)
        for dev in devices:
            await dev.send(type="duck", on=False)
        return decision

    def cut_off(self, cause: str) -> list:
        """Stop every answer that is speaking and every announcement, recording why."""
        talking = [t for t in self.turns if getattr(t, "talking", False)] + list(self.announcing)
        for t in talking:
            t.cut_cause = cause
            t.cancel()
        return talking


    def over_open(self, on: bool):
        """The device started or stopped streaming its mic while it talks."""
        if on:
            if self.over_vad is None and OVER:
                self.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
                self.over_base = self.over_n
                self.over_stats = {"from": self.over_n, "speech": 0, "own": 0, "read": 0, "partials": 0}
            return
        if self.over_vad is None:
            return
        self.over_vad = None
        if self.over_seg is not None:
            # It stopped talking while the speaker was still speaking: decide on what was heard.
            self.over_end(self.over_seg, self.over_n)
        st = self.over_stats
        if self.over_n > st["from"]:
            keep_over(self.over_clip(st["from"], self.over_n), self.device, "", "last-ear")
        log.info("open ear on %s: %.1f s heard, %d stretch(es) of speech, %d only its own voice, %d read again "
                 "(%d running transcripts)", self.device, (self.over_n - st["from"]) / RATE, st["speech"], st["own"],
                 st["read"], st["partials"])

    def over_clip(self, a: int, b: int) -> np.ndarray:
        parts = [x[max(a - start, 0):b - start] for start, x in self.over_audio if start + len(x) > a and start < b]
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def on_over_audio(self, pcm: bytes) -> bytes | None:
        """The open ear's audio. While it talks: what the speaker says over it (BargeInService.py). While it is quiet
        and this device is listening all the time: speech that may be the speaker opens a listen, and the
        audio held from just before it began is returned, for the listen to hear first."""
        samples = talk.pcm_float(pcm)
        self.over_audio.append((self.over_n, samples))
        self.over_n += len(samples)
        while self.over_audio and self.over_n - self.over_audio[0][0] > OVER_KEEP * RATE:
            self.over_audio.popleft()
        self.over_levels.append(10 * np.log10(float(np.square(samples).mean()) + 1e-12))
        if self.idle_ok():
            return self.idle_audio(samples)
        if self.over_idle:
            # Quiet until now: the open ear's own detector starts afresh from this audio.
            self.over_idle, self.idle_vad, self.idle_heard, self.idle_skip = False, None, None, False
            self.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
            self.over_base = self.over_n - len(samples)
        vad = self.over_vad
        vad.accept_waveform(np.clip(samples * OVER_VAD_GAIN, -1.0, 1.0))
        seg = self.over_seg
        if seg is None and vad.is_speech_detected():
            seg = self.over_begin(self.over_base + vad.current_segment.start)
        ended = None
        while not vad.empty():
            ended = self.over_base + vad.front.start + len(vad.front.samples)
            vad.pop()
        if seg is None:
            return
        if ended is None and self.over_loud(seg):
            seg["loud_at"] = time.monotonic()
            spawn(self.over_duck(seg))
        elif seg["ducked"] and not seg["stopped"] and (seg["loud_at"] or seg["cue_at"]) and time.monotonic() - \
                max(seg["loud_at"], seg["cue_at"]) > (OVER_CUE_HOLD if seg["cue_at"] else OVER_LOUD_HOLD):
            # Turned down for a loud stretch that holds nothing for Sunday, or for its name a
            # while ago: back up now, without waiting for its own voice to let the stretch end.
            spawn(self.over_release(seg))
        if ended is not None:
            self.over_end(seg, ended)
        elif self.over_n - seg["from"] > OVER_MAX * RATE:
            # Sound that never pauses holds the detector open: decide on what is there and start afresh.
            self.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
            self.over_base = self.over_n
            self.over_end(seg, self.over_n)
        elif not seg["ignore"] and not seg["dropped"] and not seg["busy"] and not seg["stopped"] \
                and not kokoro["busy"] and time.monotonic() - seg["last_partial"] > OVER_PARTIAL_EVERY:
            seg["busy"] = True
            seg["last_partial"] = time.monotonic()
            tail = max(seg["from"], self.over_n - int(OVER_TAIL * RATE))
            if tail > seg["covered"]:
                seg["gap"] = True            # some of it was never read as it went
            seg["covered"] = self.over_n
            self.over_stats["partials"] += 1
            spawn(self.over_partial(
                seg, self.over_clip(tail, self.over_n), time.monotonic() - (self.over_n - tail) / RATE, tail))

    def idle_ok(self) -> bool:
        """Whether what the open ear hears now is always listening's: this device is the one
        listening all the time, nothing is talking anywhere, no other device is listening, and no
        computer is playing sound (then it takes its name, as a follow-up window does)."""
        if always_state["dev"] is not self or not listen_always.on or muted or self.hw_muted \
                or self.over_seg is not None or self.vad is not None:
            return False
        if any(d.is_talking() for d in speakers()) or any(c.vad is not None for c in cubes if c is not self):
            return False
        return not (AUDIO_GATE and computer_playing())

    def idle_audio(self, samples: np.ndarray) -> bytes | None:
        if not self.over_idle:
            self.over_idle, self.idle_heard, self.idle_skip = True, None, False
            self.idle_vad = new_vad()
            self.idle_base = self.over_n - len(samples)
        vad = self.idle_vad
        vad.accept_waveform(samples)
        ended = False
        while not vad.empty():
            vad.pop()
            ended = True
        if self.idle_skip:
            if ended or not vad.is_speech_detected():
                self.idle_skip, self.idle_heard = False, None
            return None
        h = self.idle_heard
        if h is None:
            if not vad.is_speech_detected():
                return None
            self.idle_heard = h = {"start": self.idle_base + vad.current_segment.start, "busy": False, "score": None,
                                   "done": False}
        if h["done"]:
            if h["score"] is not None and h["score"] < not_his_line(self):
                log.info("always listening on %s: a voice scoring %.2f, plainly not his: passed over",
                         self.device, h["score"])
                self.idle_skip, self.idle_heard = True, None
                return None
            return self.idle_listen(h["start"])
        if not h["busy"] and (ended or self.over_n - h["start"] >= ALWAYS_SCORE_S * RATE):
            if not (SPEAKER and voiceprint.enforcing):
                return self.idle_listen(h["start"])
            # Whose voice, before anything is spent on reading it: the recognizer, the judge.
            h["busy"] = True
            spawn(self.idle_score(h, self.over_clip(h["start"], self.over_n)))
        return None

    async def idle_score(self, h: dict, audio: np.ndarray):
        try:
            h["score"] = (await speaker_score(audio)).get("score")
        except Exception:
            log.exception("always listening: the speaker check failed")
        h["done"] = True

    def idle_listen(self, start: int) -> bytes:
        """Open a listen for what always listening heard, as a follow-up window: the words decide
        whether it was said to Sunday. Returns the audio from just before the speaker began."""
        first = self.over_audio[0][0] if self.over_audio else 0
        frm = max(start - int(ALWAYS_PAD * RATE) - MIC_SETTLE, first)
        clip = self.over_clip(frm, self.over_n)
        self.over_idle, self.idle_vad, self.idle_heard, self.idle_skip = False, None, None, False
        # The open ear's detector starts afresh after the listen, whatever happens then.
        self.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
        self.over_base = self.over_n
        self.wake_info, self.preroll, self.barge, self.duck_later = None, None, None, []
        self.open_mic(followup=True, idle=True)
        log.info("always listening on %s: speech %.1f s in, listening to it", self.device, (self.over_n - start) / RATE)
        return talk.pcm16(clip)

    def drop_idle(self, why: str):
        """A listen always listening opened, given up for a wake elsewhere that has the speaker."""
        if self.idle and self.vad is not None:
            log.info("always listening on %s: listen given up (%s)", self.device, why)
            self.vad, self.idle = None, False

    def over_loud(self, seg: dict) -> bool:
        """The last 0.3 s is plainly louder than its own residual voice over the 10 s before."""
        if seg["ignore"] or seg["dropped"] or seg["gated"] or seg["ducked"] or seg["loud_at"] or seg["stopped"]:
            return False
        lv = list(self.over_levels)
        if len(lv) < 125:
            return False
        recent = 10 * np.log10(np.mean(np.power(10, np.array(lv[-15:]) / 10)))
        return recent > np.percentile(lv[:-25], 90) + OVER_DUCK_DB

    def over_begin(self, start: int) -> dict:
        """Speech over its own voice. Nothing is cut or answered on the strength of it; the
        talking devices are turned down only once the words show it is the speaker."""
        now = time.monotonic()
        frm = max(start - int(OVER_PAD * RATE), self.over_audio[0][0] if self.over_audio else 0)
        talking = [d for d in dict.fromkeys([self] + list(cubes)) if d.is_talking()]
        ignore = "muted" if muted else "nothing is talking" if not talking else ""
        # Only a plain stop counts while a computer is playing sound, which can say anything,
        # or while another device has its mic open on a wake, which hears the same words and
        # answers them itself. A stop is the same whoever acts on it; anything else would be twice.
        stop_only = (OVER_AUDIO_GATE if AUDIO_GATE and computer_playing() else
                     "another device is listening" if any(c.vad is not None for c in cubes) else "")
        seg = {"from": frm, "t0": now - (self.over_n - frm) / RATE, "t1": now, "qid": new_qid(), "ignore": ignore,
               "ctx": {**self.barge_context(talking), "over": True} if not ignore else None,
               "gated": stop_only, "ducked": [], "stopped": "", "busy": False,
               "last_partial": now - OVER_PARTIAL_EVERY / 2, "ended_at": None, "dropped": "",
               "covered": frm, "gap": False, "his_seen": False, "loud_at": 0.0, "cue_at": 0.0,
               "quiet": 0, "quiet_from": 0, "his_from": None}
        self.over_seg = seg
        over_live[id(seg)] = seg
        if not ignore:
            self.over_stats["speech"] += 1
        return seg

    def over_mine(self, seg: dict, spans: list, at: float) -> tuple:
        """(the sentences of what the open ear heard that hold the speaker's words, those words, and
        the run of the speaker's words that ends each of those sentences).
        spans are the recognizer's sentences with their seconds into audio that began at
        time at. In each, runs of Sunday's own words are taken out first, then the sentence
        is dropped if every word left loosely matches what it was playing around that
        moment: its residual voice, its own "stop" or "Sunday" coming back through the mic,
        written down a little wrong."""
        ctx = seg["ctx"]
        kept, his, tails = [], [], []
        for sentence, a, b in spans:
            stripped, _ = bargein.strip_echo(sentence, ctx["saying"])
            around = said_around(ctx["devices"], at + a - OVER_WINDOW[0], at + b + OVER_WINDOW[1])
            words = bargein.his_words(stripped, around)
            if words:
                kept.append(" ".join(stripped.split()))
                his += words
                tails.append(bargein.his_tail(stripped, around))
        return " ".join(kept), his, [t for t in tails if t]

    async def over_duck(self, seg: dict):
        if seg["ducked"] or seg["dropped"]:
            return
        seg["ducked"] = [d for d in seg["ctx"]["devices"] if d.is_talking()]
        for d in seg["ducked"]:
            await d.send(type="duck", on=True, why="heard him over its speech")

    async def over_release(self, seg: dict):
        """Full volume again, wherever this segment turned it down and nothing else holds it down."""
        ducked, seg["ducked"] = seg["ducked"], []
        for d in ducked:
            if any(c.barge and not c.barge.get("unducked") and d in c.barge["devices"] for c in cubes) or \
                    any(c.over_seg is not None and c.over_seg is not seg and d in c.over_seg["ducked"] for c in cubes):
                continue
            await d.send(type="duck", on=False)

    async def over_partial(self, seg: dict, audio: np.ndarray, at: float, tail: int):
        """A running transcript of the last few seconds while the speaker talks over it: stop at once
        on a plain stop, turn it down once the speaker says its name, and decide what was said as
        soon as the speaker has finished, rather than when its own voice lets the detector end it."""
        try:
            text, spans = await asyncio.get_running_loop().run_in_executor(None, transcribe_timed, audio)
            if seg["dropped"] or seg["stopped"] or seg["ended_at"]:
                return
            mine, his, tails = self.over_mine(seg, spans, at)
            if not his:
                if seg["his_seen"] and self.over_seg is seg:
                    seg["quiet"] += 1
                    if seg["quiet"] == 1:
                        seg["quiet_from"] = tail
                    elif self.over_vad is not None:
                        # Two running transcripts in a row with nothing of the speaker's: finished.
                        self.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
                        self.over_base = self.over_n
                        self.over_end(seg, min(seg["quiet_from"] + int(0.6 * RATE), self.over_n))
                return
            seg["his_seen"] = True
            seg["quiet"] = 0
            if seg["his_from"] is None:
                seg["his_from"] = tail
            plain = any(bargein.PLAIN_STOP.match(x) for x in bargein.sentences(mine) + tails)
            if plain or (seg["gated"] in ("", OVER_AUDIO_GATE) and said_to_sunday(mine)):
                seg["cue_at"] = time.monotonic()
                await self.over_duck(seg)    # it could be for Sunday: turned down while it is decided
            if plain and over_claim(seg, self):
                seg["stopped"] = mine
                log.info("heard over its speech: stopped at once on %r, %.2f s into it", mine,
                         time.monotonic() - seg["t0"])
                await self.stop_everything("stop (heard over its speech)")
                seg["ducked"] = []
        finally:
            seg["busy"] = False

    def over_end(self, seg: dict, end: int):
        if self.over_seg is seg:
            self.over_seg = None
        if seg["ignore"] or seg["dropped"] or end - seg["from"] < int(0.3 * RATE):
            over_live.pop(id(seg), None)
            if seg["ducked"]:
                spawn(self.over_release(seg))
            return
        now = time.monotonic()
        seg["t1"] = now - (self.over_n - end) / RATE
        seg["ended_at"] = now
        if not (seg["his_seen"] or seg["gap"] or seg["busy"]) and seg["covered"] >= end:
            # Read all the way through as it went, and every word of it was its own: no
            # need to read it again. Most of what the open ear hears is this.
            self.over_stats["own"] += 1
            over_live.pop(id(seg), None)
            if seg["ducked"]:
                spawn(self.over_release(seg))
            return
        # Read from a little before the speaker's words were first seen, when every bit of it was read
        # as it went: the recognizer folds a few of the speaker's words into seconds of its own voice
        # read with them, and writes them as more of its sentence.
        frm = seg["from"] if seg["his_from"] is None or seg["gap"] else \
            max(seg["from"], seg["his_from"] - int(1.2 * RATE))
        audio = self.over_clip(frm, min(end + int(0.2 * RATE), self.over_n))
        self.over_stats["read"] += 1
        spawn(self.over_decide(seg, audio, seg["t0"] + (frm - seg["from"]) / RATE))

    async def over_decide(self, seg: dict, audio: np.ndarray, at: float):
        """The speaker said something while it talked, with no wake word. Its own voice and anything
        not for Sunday is dropped unanswered and changes nothing; an obvious stop stops
        everything; an explicit correction cuts it to answer; words that start with its
        name are taken as the wake-word barge-in they are."""
        ctx, qid = seg["ctx"], seg["qid"]
        spk_task = spawn(speaker_score(audio))
        try:
            try:
                heard, spans = await asyncio.get_running_loop().run_in_executor(None, transcribe_timed, audio)
            except Exception:
                log.exception("open ear: transcription failed")
                await self.over_release(seg)
                return
            t_text = time.monotonic()
            spk = await spk_task
            enforce = SPEAKER and voiceprint.enforcing
            action, spk_why = speaker_action(spk, barge=True)
            if not enforce and action != "pass":
                spk_why = f"shadow, would {'ignore' if action == 'reject' else 'judge the words'}: {spk_why}"

            def spk_done(done: str, text: str = "") -> dict:
                return speaker_log("open ear", self.device, qid, spk, action, spk_why, done, text or heard,
                                   {"kind": "open ear", "waited_ms": int(max(0.0, time.monotonic() - t_text) * 1000),
                                    "computer_audio": computer_playing()})

            keep_over(audio, self.device, heard)
            if seg["dropped"]:
                return
            mine, his, tails = self.over_mine(seg, spans, at)
            rec = {"kind": "overheard", "at": time.time(), "qid": qid, "device": self.device, "text": heard,
                   "talking": ctx["talking"], "seconds": round(len(audio) / RATE, 2),
                   "to_text_ms": int((t_text - seg["ended_at"]) * 1000)}
            if seg["stopped"]:
                speech_log({**rec, "command": "stop", "stopped_on": seg["stopped"],
                            "speaker": spk_done("stopped: a stop over its speech acts whoever says it")})
                self.over_log(seg, mine or heard, {"decision": "stop", "by": "partial", "ms": 0,
                                                   "reason": f"stopped at once on {seg['stopped']!r}"})
                return
            said = Overheard(seg, heard, mine, his, tails, rec, spk, action, enforce, spk_done)
            if await self.over_drop(said) or await self.over_named(said):
                return
            verdict = await self.over_verdict(said)
            if seg["dropped"]:
                return
            await self.over_act(said, verdict)
        finally:
            over_live.pop(id(seg), None)
            if seg["ducked"] and not seg["dropped"]:
                await self.over_release(seg)

    async def over_drop(self, said: "Overheard") -> bool:
        """Drops what is not the owner's words for Sunday: its own voice, no words, not the owner's voice. True when dropped."""
        seg, ctx, heard, mine, tails = said.seg, said.seg["ctx"], said.heard, said.mine, said.tails
        rec, spk_done = said.rec, said.spk_done
        if not said.his:
            await self.over_release(seg)
            speech_log({**rec, "discarded": "its own voice" if heard.strip() else "nothing",
                        "speaker": spk_done("its own voice")})
            log.info("heard over its speech, only its own voice: %s", heard or "(nothing)")
            return True
        no_words = nonspeech.junk(mine)
        if no_words and not any(bargein.STOP.match(x) for x in tails) \
                and not MUTE_SAID.match(" ".join(mine.split())):
            # A cough or a clatter over its speech, written down as a filler or a made-up word.
            await self.over_release(seg)
            speech_log({**rec, "discarded": "no words: " + no_words, "speaker": spk_done("no words: " + no_words, mine)})
            log.info("heard over its speech, no words (%s): %r", no_words, mine)
            return True
        if not over_claim(seg, self):
            await self.over_release(seg)
            speech_log({**rec, "discarded": "heard on another device too", "speaker": spk_done("another device has it")})
            return True
        if not any(bargein.STOP.match(x) for x in tails):
            # Its own voice, written down badly enough that a few words looked like the speaker's:
            # mostly its own words, so dropped whole.
            own = bargein.own_voice(mine, " ".join(x for x in (said_lately(
                seg["t0"] - ECHO_LAG), ctx["saying"]) if x))
            if own:
                await self.over_release(seg)
                self.over_stats["own"] += 1
                speech_log({**rec, "discarded": "its own voice", "reason": own["why"],
                            "speaker": spk_done("its own voice")})
                log.info("heard over its speech, only its own voice (%s): %s", own["why"], mine)
                return True
        plain_stop = any(bargein.STOP.match(x) for x in tails + bargein.sentences(mine)) \
            or bool(MUTE_SAID.match(" ".join(mine.split())))
        if said.enforce and said.action == "reject" and not plain_stop and not words_decide(said.spk, self):
            # Not the owner's voice: a TV, a phone, the other computer. It changes nothing.
            await self.over_release(seg)
            speech_log({**rec, "discarded": "not his voice", "speaker": spk_done("ignored", mine)})
            return True
        return False

    async def over_named(self, said: "Overheard") -> bool:
        """Words said to Sunday by name start a barge-in. True when they did."""
        seg, ctx, qid, mine = said.seg, said.seg["ctx"], said.seg["qid"], said.mine
        # Its name is enough over a computer's sound; a wake, here or on another device,
        # takes it itself.
        named = said_to_sunday(mine) if seg["gated"] in ("", OVER_AUDIO_GATE) else ""
        if named:
            # The speaker said its name: the barge-in a wake word starts, which may answer it.
            log.info("heard over its speech, said to Sunday: %s", named)
            await self.over_duck(seg)
            seg["ducked"] = []           # the barge-in owns the volume now
            self.t_end = seg["ended_at"]
            ctx["spk"] = said.spk
            self.over_turn(qid, ctx, named, seg["t0"])
            return True
        return False

    async def over_verdict(self, said: "Overheard") -> dict:
        """What the speaker's words over its speech ask for."""
        seg, ctx, mine, tails = said.seg, said.seg["ctx"], said.mine, said.tails
        if any(bargein.STOP.match(x) for x in tails):
            # A stop run into the sentence of its own voice around it.
            verdict = {"decision": "stop", "by": "regex", "ms": 0, "reason": "explicit stop", "text": mine, "echo": 0}
        elif seg["gated"]:
            stop = any(bargein.STOP.match(x) for x in bargein.sentences(mine))
            verdict = {"decision": "stop" if stop else "continue", "by": "regex" if stop else "code", "ms": 0,
                       "reason": "explicit stop" if stop else f"{seg['gated']}, and not plainly a stop",
                       "text": mine, "echo": 0}
        else:
            if bargein.may_want_sunday(mine):
                await self.over_duck(seg)    # quieter while the judge reads it
            verdict = await bargein.decide(mine, ctx["saying"], ctx["question"], addressed=False)
        return verdict

    async def over_act(self, said: "Overheard", verdict: dict):
        """Act on the verdict: stop everything, answer a correction, or let it go on."""
        seg, ctx, qid, mine = said.seg, said.seg["ctx"], said.seg["qid"], said.mine
        rec, spk_done = said.rec, said.spk_done
        decision = verdict["decision"] if verdict["by"] != "echo" else "echo"
        if decision == "redirect" and said.enforce and said.action in ("borderline", "reject") \
                and await directed(mine) is False:
            verdict = {**verdict, "decision": "continue", "by": "speaker",
                       "reason": "not plainly his voice, and not said to Sunday"}
            decision = "continue"
        if decision != "redirect":
            self.over_log(seg, mine, verdict)     # a redirect is logged where it is acted on
        if decision == "stop":
            speech_log({**rec, "command": "stop",
                        "speaker": spk_done("stopped: a stop over its speech acts whoever says it", mine)})
            await self.stop_everything("stop (heard over its speech)")
            seg["ducked"] = []
            return
        if decision == "redirect":
            # An explicit correction: cut what is being said and answer it, as a barge-in would.
            spk_done("redirect", mine)
            ctx["verdict"] = verdict
            ctx["spk"] = said.spk
            await self.over_duck(seg)
            seg["ducked"] = []
            self.t_end = seg["ended_at"]
            self.over_turn(qid, ctx, verdict.get("text") or mine, seg["t0"])
            return
        await self.over_release(seg)
        why = "its own voice" if decision == "echo" else "heard while talking, not addressed"
        speech_log({**rec, "discarded": why, "reason": verdict.get("reason", ""),
                    "speaker": spk_done("dropped: " + why, mine)})
        log.info("%s (%s, by %s): %s", why, verdict.get("reason", ""), verdict.get("by", ""), mine)

    def over_log(self, seg: dict, heard: str, verdict: dict):
        ctx = seg["ctx"]
        speech_log({"kind": "barge", "at": time.time(), "qid": seg["qid"], "device": self.device, "text": heard,
                    "decision": verdict["decision"], "reason": verdict.get("reason", ""), "by": verdict.get("by", ""),
                    "ms": verdict.get("ms", 0), "echo_words": verdict.get("echo", 0), "talking": ctx["talking"],
                    "question": ctx["question"], "saying": ctx["saying"][-300:], "wake": False,
                    "after_s": round(time.time() - ctx["at"], 2)})
        log.info("heard over its speech: %s (%s, by %s in %d ms): %s", verdict["decision"].upper(),
                 verdict.get("reason", ""), verdict.get("by", ""), verdict.get("ms", 0), heard)

    def over_turn(self, qid: str, ctx: dict, heard: str, began: float = 0.0):
        """Hand what the speaker said over it to the barge-in path, as if it had been said after a wake."""
        task = spawn(self.turn(None, qid, False, computer_playing(), ctx, heard=heard,
                               began=began or None, spk=ctx.get("spk")))
        task.qid = qid
        self.turns.add(task)
        task.add_done_callback(self.turns.discard)
        task.add_done_callback(lambda _t: end_owned(qid))

    def start_turn(self, segment, heard: str | None = None, scored=None, spk_future=None):
        barge, self.barge = self.barge, None
        if self.unmute_only:
            task = spawn(self.unmute_check(segment))
            if barge:
                spawn(self.release_barge(barge, go_on("muted"), "", self.qid))
        elif self.followup and time.monotonic() < self.enroll_until:
            self.enroll_until = 0.0
            task = asyncio.create_task(self.enroll_capture(segment, self.qid))
        else:
            began = self.t_end - len(segment) / RATE if segment is not None else None
            # Woken while it was talking, its own voice can be in what it heard; woken quiet,
            # only the last moment of it; a follow-up window opens once its playback is over.
            own_after = None if barge else self.listen_started - (0.0 if self.followup else OWN_TAIL)
            wake = {"preroll": self.preroll, "info": self.wake_info, "hold": self.hold, "cleared": self.spk_ok,
                    "prob": (self.wake_info or {}).get("prob"), "words": self.words_ok, "by_word": self.by_word,
                    "judged": getattr(self, "judged", False),
                    "named": getattr(self, "named", False), "idle": self.idle}
            task = spawn(self.turn(segment, self.qid, self.followup, computer_playing(), barge,
                                   heard=heard, began=began, own_after=own_after, wake=wake,
                                   pre_scored=scored, spk_future=spk_future))
        task.qid = self.qid
        self.turns.add(task)
        task.add_done_callback(self.turns.discard)
        # However the turn ends (answered, cut off, failed, its cube gone), nothing it
        # started stays in the queue.
        qid = self.qid
        task.add_done_callback(lambda _t: end_owned(qid))

    def open_mic(self, followup: bool = False, sure: bool = True, idle: bool = False):
        self.followup = followup       # opened after a reply, without the wake word
        self.idle = idle               # opened by always listening, for speech it heard
        self.no_speech_timeout = convo.window(FOLLOWUP_WINDOW) if followup else NO_SPEECH_TIMEOUT
        enrolling = followup and time.monotonic() < self.enroll_until
        if enrolling:
            # The answer to the voiceprint request: more time to start, and pauses between
            # sentences don't end it.
            self.no_speech_timeout = 12.0
        # A normal listen is checked for its end after a short pause (end_check, TurnEndService.py), and
        # ends for certain at END_SILENCE. Enrolling, and muted, keep the long wait.
        self.short_vad = turn_ender is not None and not enrolling and not muted and TURN_CHECK < END_SILENCE
        self.vad = new_vad(3.0, 40.0) if enrolling else new_vad(TURN_CHECK) if self.short_vad else new_vad()
        self.end_busy, self.end_until, self.end_spoke, self.end_why = False, 0.0, False, ""
        self.partial_read, self.partial_len = None, 0
        self.listen_started = time.monotonic()
        self.last_audio = time.monotonic()
        self.heard_speech = False
        self.audio_bytes = 0
        self.heard_audio = []
        self.received = 0          # samples since the mic opened
        self.last_partial = 0.0
        self.partial_busy = False
        self.qid = new_qid()           # this question's id, on every event about it
        self.unmute_only = muted       # muted: listen for "unmute" and nothing else
        if followup:
            self.preroll, self.wake_info = None, None
        # Enforcing, a wake is quiet and unseen until the voice is the speaker's (verified()).
        # A follow-up window has no chime to hold, but what shows of it waits the same way.
        self.hold = SPEAKER and voiceprint.enforcing and not self.unmute_only \
            and (self.wake_info or {}).get("by") != "button"
        self.spk_ok, self.spk_busy, self.spk_early, self.spk_next = False, False, None, SPEAKER_EARLY_S
        # Nothing chimes, lights, turns down or shows until words are heard: the wake word's
        # own name in it (word_check), or words as the speaker goes on (words_in). A cough, a click or
        # a dish has neither. The button is someone at the cube, and needs no words.
        button = (self.wake_info or {}).get("by") == "button"
        self.by_word = not followup and not button
        self.words_ok, self.words_busy, self.duck_later = button, False, []
        self.said_busy, self.said_upto, self.said_next = False, 0, None   # words_for_sunday: asking now, how much it asked about, what is next
        self.judged = False            # the judge read words of this listen as said to Sunday
        self.show_ok = False           # the judge said yes to words of this listen: its captions may show
        self.named = False             # "Sunday" itself was heard in this listen
        self.last_said = None          # the newest running transcript, (text, scored)
        self.name_busy, self.name_wait_until = False, 0.0   # name_only: deciding, and open for the speaker's words until
        self.show_pending = True
        if self.words_ok and not self.hold and not self.unmute_only:
            broadcast(type="listening", id=self.qid, device=self.device, ear=self.ear, followup=followup)
            self.show_pending = False
        spawn(self.mic_watchdog(self.vad))

    async def mic_watchdog(self, vad):
        """Close the mic even if the cube stops sending audio, so it never waits forever."""
        await asyncio.sleep(self.no_speech_timeout + 1)
        while self.vad is vad:
            stalled = time.monotonic() - self.last_audio > 1.5
            if self.heard_speech and (stalled or time.monotonic() - self.listen_started > MAX_UTTERANCE):
                # Background sound can keep the detector from ever hearing the speaker stop, and
                # the cube stops sending when muted. Answer what was heard rather than drop it.
                log.info("ending the utterance (%s): %d bytes of audio", "audio stopped" if stalled else "time limit",
                         self.audio_bytes)
                segment = np.concatenate(self.heard_audio)[MIC_SETTLE:]
                self.vad = None
                self.t_end = time.monotonic()
                await self.send(type="stop_listening")
                self.start_turn(segment)
                return
            if not self.heard_speech:
                log.info("closing the mic: %d bytes of audio arrived, speech %s", self.audio_bytes, self.heard_speech)
                self.vad = None
                if self.barge:
                    await self.release_barge(self.barge, go_on("no speech heard"), "", self.qid)
                await self.close_mic(self.qid)
                return
            await asyncio.sleep(1)

    async def unnamed_check(self, qid, vad):
        """A Mac listen its name has not cleared after UNNAMED_CLOSE_S: read the wake word and
        everything since as one stretch, which holds "Sunday, what time is it" far better than
        the wake word's second alone. The name there clears it; otherwise it was a television
        or the room, and the mic closes now instead of staying open on that talk."""
        parts = ([self.preroll] if self.preroll is not None else []) + [np.concatenate(self.heard_audio)[MIC_SETTLE:]]
        try:
            text, scored = await asyncio.get_running_loop().run_in_executor(
                None, transcribe_scored, np.concatenate(parts), False)
        except Exception:
            log.exception("name check over the first seconds failed; leaving the mic open")
            return
        if self.qid != qid or self.vad is not vad or self.words_ok:
            return
        if self.named:
            return      # its name turned up meanwhile (name_only): the mic is open for the speaker's words
        if nonspeech.wake_word_heard(text, scored) and not nonspeech.wake_word_heard(said_lately(time.monotonic() - 3.0)):
            self.named = True
            if words_past_name(text, scored):
                log.info("its name in the first seconds on %s: %s", self.device, text[:80])
                self.ask_if_his("its name, with what followed", text)
            else:
                log.info("its name in the first seconds on %s, and no words yet: the mic stays open for them",
                         self.device)
            return
        log.info("closing the mic on %s: no name in its first %.0f s (%r), so not said to Sunday",
                 self.device, UNNAMED_CLOSE_S, text[:80])
        try:
            # Kept for reading back what a closed Mac wake really held: the last 30 of them.
            import soundfile
            keep = DATA / "closed-wakes"
            keep.mkdir(exist_ok=True)
            soundfile.write(keep / f"{time.strftime('%Y%m%d-%H%M%S')}-{self.device}.wav", np.concatenate(parts), RATE)
            for old in sorted(keep.glob("*.wav"))[:-30]:
                old.unlink()
        except (ImportError, OSError, RuntimeError) as e:
            log.warning("a closed wake's audio could not be saved: %s: %s", type(e).__name__, e)
        except Exception:
            log.exception("a closed wake's audio could not be saved")
        self.log_heard(qid, text, discarded="no words: no name in the first seconds")
        self.vad = None
        if self.barge:
            await self.release_barge(self.barge, go_on("no name heard"), "", qid)
        await self.close_mic(qid)

    async def end_utterance(self, heard: str | None = None, scored=None, spk_future=None):
        """The speaker has stopped: the utterance is everything since the mic opened. The speaker starts talking
        right after the wake word, and the detector notices speech too late to mark where it
        began, so it is only trusted for "the speaker has stopped". Given what end_check already read
        (the transcript and the voiceprint's score), the turn starts from those."""
        segment = np.concatenate(self.heard_audio)[MIC_SETTLE:]
        self.vad = None
        self.t_end = time.monotonic()
        if not getattr(self, "t_last_word", 0) or self.t_last_word < self.listen_started:
            self.t_last_word = self.t_end - (END_SILENCE if not self.short_vad else TURN_CHECK)
        await self.send(type="stop_listening")
        self.start_turn(segment, heard, scored, spk_future)

    async def read_all(self, audio: np.ndarray) -> tuple:
        """(text, scored) for `audio`, which ends TURN_CHECK into the speaker's pause. The recognizer is
        the slow part, and a running transcript (partial) is often already reading all the speaker said:
        one that started after the speaker's last word is waited for and used, so the two never run side
        by side on the same words."""
        last_word = len(audio) - int(max(0.0, TURN_CHECK - 0.1) * RATE)

        def covering():
            pr = self.partial_read
            return (pr[1], pr[2]) if pr is not None and pr[0] >= last_word else None
        if (got := covering()) is not None:
            return got
        if self.partial_busy and self.partial_len >= last_word:
            # Its transcript is what is waited for, not the rest of its work: a running
            # transcript goes on to ask whether the words were said to Sunday, which can take
            # a second, and the speaker's answer never waits on that.
            for _ in range(75):
                if (got := covering()) is not None:
                    return got
                if not self.partial_busy:
                    break
                await asyncio.sleep(0.02)
        if (got := covering()) is not None:
            return got
        return await asyncio.get_running_loop().run_in_executor(None, transcribe_scored, audio)

    async def end_check(self, qid, vad, read: tuple | None = None, snap: tuple | None = None):
        """The speaker paused for TURN_CHECK: finished, or only thinking? Read now, while the mic stays
        open: the transcript of everything the speaker said (handed on to the turn, so it isn't read
        twice), the voice's score alongside, and TurnEndService.py's verdict on the words and the way
        they ended. Finished, it ends here, well before the long wait. Unfinished ("and then...",
        "um", a trailing voice), it waits out the rest of END_SILENCE, and anything said
        meanwhile is read again at the next pause."""
        loop = asyncio.get_running_loop()
        # snap: (the audio as it was at the pause, when) - name_only's, read before this.
        audio, paused = snap if snap is not None else (np.concatenate(self.heard_audio)[MIC_SETTLE:], time.monotonic())
        self.t_last_word = paused - TURN_CHECK
        pre = self.preroll
        spk_task = loop.create_task(speaker_score(np.concatenate([pre, audio]) if pre is not None else audio))
        text, scored, verdict, text_ms = None, None, {"done": False, "why": "not read"}, 0
        # How the speaker sounded is read beside the transcript, not after it; decide() then finds it
        # remembered. The snapshot ends TURN_CHECK into the silence.
        sounded = loop.run_in_executor(None, turn_ender.probability, audio, TURN_CHECK) \
            if turn_ender.has_model else None
        try:
            # What name_only already read is used as it is (read).
            text, scored = read if read is not None else await self.read_all(audio)
            text_ms = int((time.monotonic() - paused) * 1000)
            if sounded is not None:
                with contextlib.suppress(Exception):
                    await sounded
            verdict = await loop.run_in_executor(None, turn_ender.decide, audio, text or "",
                                                 TURN_CHECK + time.monotonic() - paused, TURN_CHECK)
        except Exception:
            log.exception("reading his pause failed; waiting out the full pause")
            verdict = {"done": False, "why": "the check failed"}
        if self.qid != qid or self.vad is not vad:
            spk_task.cancel()            # the listen ended another way meanwhile
            return
        self.end_busy = False
        if self.end_spoke:
            spk_task.cancel()
            self.end_text = None
            return                       # the speaker went on: the next pause is read again
        took = int((time.monotonic() - paused) * 1000)
        if verdict.get("done"):
            self.end_why = f"finished ({verdict.get('why', '')}), read in {took} ms (text at {text_ms} ms)"
            log.info("end of his turn on %s at a %.1f s pause: %s: %s", self.device, TURN_CHECK, self.end_why,
                     (text or "")[:80])
            await self.end_utterance(text, scored, spk_task)
            return
        # The voice score is kept for the turn the wait may end in, so it isn't read twice.
        self.end_spk = spk_task
        # Words that read finished, said in a voice that sounded mid-thought, wait less than words
        # that plainly go on: the voice model misses some finished questions, and real thinking
        # pauses come mostly after words that read unfinished ("set a timer for...").
        words_done = bool(text) and turn_end.explain(text)[0]
        wait = WORDS_DONE_S if words_done else END_SILENCE
        self.end_why = f"sounded unfinished ({verdict.get('why', '')}), waited {wait:.1f} s"
        self.end_text = (text, scored)
        self.end_until = paused + (wait - TURN_CHECK)
        log.info("his pause on %s sounded unfinished (%s, %d ms): %s", self.device, verdict.get("why", ""), took,
                 (text or "")[-60:])

    def may_wait_for_words(self) -> bool:
        """The speaker paused in a Mac listen that nothing has cleared and that has its name in it: it
        may hold its name and nothing else yet (name_only)."""
        if not (self.ear and self.by_word and not self.words_ok and not self.unmute_only and not self.barge):
            return False
        said = self.last_said
        return self.named or bool(said and nonspeech.wake_word_heard(*said))

    async def name_only(self, qid, vad):
        """The speaker paused in a Mac listen its name opened. With the speaker's words after its name in it, it
        ends here as any utterance does. With its name and nothing after it ("Sunday." and a
        wait for the chime, which waits for the speaker's words, or "Sunday" said again), the mic stays
        open NAME_WAIT_S for what the speaker wants, and nothing chimes, lights or shows until it is in
        (words_in). No name anywhere in it, the wake word and everything since read as one
        stretch, and it was a sound: it ends, and is dropped as one."""
        loop = asyncio.get_running_loop()
        audio = np.concatenate(self.heard_audio)[MIC_SETTLE:]
        snapped = time.monotonic()
        text, scored, name = "", [], False
        try:
            text, scored = await self.read_all(audio) if self.short_vad else \
                await loop.run_in_executor(None, transcribe_scored, audio, False)
            name = nonspeech.wake_word_heard(text, scored)
            if not name and not self.named and self.preroll is not None and not words_past_name(text, scored):
                name = nonspeech.wake_word_heard(*await loop.run_in_executor(
                    None, transcribe_scored, np.concatenate([self.preroll, audio]), False))
        except Exception:
            log.exception("reading a pause after its name failed; ending the utterance")
        if self.qid != qid or self.vad is not vad:
            return
        self.name_busy = False
        if name and not nonspeech.wake_word_heard(said_lately(time.monotonic() - 3.0)):
            self.named = True
        if self.words_ok or not self.named or words_past_name(text, scored):
            if self.short_vad and (self.words_ok or words_past_name(text, scored)):
                # The speaker's words after its name, at a short pause: finished, or only thinking? The
                # same reading as any other pause (end_check).
                # What was read here is all that was said, unless the speaker went on meanwhile.
                spoke = self.end_spoke
                self.end_busy, self.end_spoke, self.end_until = True, False, 0.0
                if spoke:
                    await self.end_check(qid, vad)
                else:
                    await self.end_check(qid, vad, (text, scored), (audio, snapped))
                return
            await self.end_utterance()
            return
        self.name_wait_until = time.monotonic() + NAME_WAIT_S
        log.info("its name and nothing after it yet on %s (%r): the mic stays open %.0f s for what he wants, "
                 "and nothing chimes until it is in", self.device, text[:60], NAME_WAIT_S)

    async def on_audio(self, pcm: bytes):
        self.audio_bytes += len(pcm)
        self.last_audio = time.monotonic()
        samples = talk.pcm_float(pcm)
        self.heard_audio.append(samples)
        self.received += len(samples)
        self.vad.accept_waveform(samples)
        if self.vad.is_speech_detected() and not self.heard_speech:
            # The detector calls a cough speech too: what clears the wake is the words in the
            # running transcripts (words_in), never this.
            self.heard_speech = True
        self.score_held()
        self.read_so_far()
        if (self.end_busy or self.name_busy) and self.vad.is_speech_detected():
            self.end_spoke = True        # the speaker went on while the pause was being read: it wasn't the end
        if await self.paused() or await self.pause_ended() or await self.name_wait_ended():
            return
        self.check_unnamed()
        if not self.heard_speech and time.monotonic() - self.listen_started > self.no_speech_timeout:
            await self.no_speech()

    def score_held(self):
        """Whose voice a held wake is, while the speaker is still talking."""
        if self.hold and not self.spk_ok and self.heard_speech and not self.spk_busy \
                and self.received - MIC_SETTLE >= self.spk_next * RATE:
            # Held: score the wake word and what the speaker has said so far, again a little later if
            # the first try was not plainly the owner.
            self.spk_next += SPEAKER_EARLY_S
            spawn(self.early_check("so far"))

    def read_so_far(self):
        """The next running transcript, when one is due."""
        if self.heard_speech and (viewers or self.barge or not self.words_ok) and not self.unmute_only \
                and not self.partial_busy and not self.end_busy and not self.name_busy \
                and time.monotonic() - self.last_partial > PARTIAL_EVERY:
            self.partial_busy = True
            self.last_partial = time.monotonic()
            so_far = np.concatenate(self.heard_audio)[MIC_SETTLE:]
            self.partial_len = len(so_far)
            spawn(self.partial(so_far, self.qid))

    async def paused(self) -> bool:
        """The detector heard the speaker pause: read whether the turn is over. True when the listen ends here."""
        if not self.vad.empty() and not self.name_busy and not self.end_busy:
            if self.may_wait_for_words():
                # A pause after its name, perhaps with nothing else said: read it before the mic
                # closes on the speaker (name_only), and keep listening meanwhile.
                self.name_busy, self.end_spoke = True, False
                while not self.vad.empty():
                    self.vad.pop()
                spawn(self.name_only(self.qid, self.vad))
            elif self.short_vad:
                # A short pause: whether the speaker has finished is read from the words and how they were
                # said (end_check), while the mic stays open.
                while not self.vad.empty():
                    self.vad.pop()
                self.end_busy, self.end_spoke, self.end_until = True, False, 0.0
                spawn(self.end_check(self.qid, self.vad))
            else:
                await self.end_utterance()
                return True
        return False

    async def pause_ended(self) -> bool:
        """The wait after a pause that sounded unfinished. True when the listen ends here."""
        if self.end_until and not self.end_busy:
            # The speaker sounded unfinished: the rest of the long wait, unless speech resumes.
            if self.vad.is_speech_detected():
                self.end_until = 0.0
                if (spk := getattr(self, "end_spk", None)) is not None:
                    spk.cancel()         # the speaker went on: the turn is scored on all of it
                    self.end_spk = None
            elif time.monotonic() >= self.end_until:
                # Nothing said since the pause was read, so what was read then is all of it,
                # and so is the voice scored then.
                text, scored = getattr(self, "end_text", None) or (None, None)
                spk, self.end_spk = getattr(self, "end_spk", None), None
                await self.end_utterance(text, scored, spk if text is not None else None)
                return True
        return False

    async def name_wait_ended(self) -> bool:
        """The wait for the speaker's words after its name. True when the listen ends here."""
        if self.name_wait_until and not self.name_busy and time.monotonic() > self.name_wait_until \
                and not self.vad.is_speech_detected():
            log.info("nothing after its name on %s in %.0f s: the mic closes", self.device, NAME_WAIT_S)
            await self.end_utterance()
            return True
        return False

    def check_unnamed(self):
        """A Mac listen its name has not cleared in time is read for it once (unnamed_check)."""
        if self.ear and self.by_word and not self.words_ok and not self.named and not self.unmute_only \
                and not getattr(self, "unnamed_qid", None) == self.qid \
                and time.monotonic() - self.listen_started > UNNAMED_CLOSE_S:
            self.unnamed_qid = self.qid
            spawn(self.unnamed_check(self.qid, self.vad))

    async def no_speech(self):
        """The speaker said nothing before the window ran out: the mic closes."""
        self.vad = None
        await self.send(type="stop_listening")
        audio = np.concatenate(self.heard_audio)[MIC_SETTLE:]
        frames = audio[: len(audio) // 800 * 800].reshape(-1, 800) if len(audio) >= 800 else audio.reshape(1, -1)
        peak = 20 * np.log10(max(float(np.sqrt((frames ** 2).mean(axis=1)).max()), 1e-9))
        if peak > NO_SPEECH_RETRY_DB:
            # The detector can miss the speaker right after a reply, while the echo canceller
            # settles. If there was real sound, let speech recognition decide.
            log.info("wake with no speech detected, peak %.0f dBFS: transcribing anyway", peak)
            self.t_end = time.monotonic()
            self.start_turn(audio)
            return
        if self.barge:
            await self.release_barge(self.barge, go_on("no speech heard"), "", self.qid)
        await self.send(type="idle")
        broadcast(type="idle", id=self.qid)
        log.info("wake with no speech, peak %.0f dBFS", peak)
        if self.followup and not self.idle:
            convo.end("a window passed with nothing said")
        if self.followup and self.enroll_until:
            self.enroll_until = 0.0
            log.info("voiceprint: no answer to the request for his voice")

    async def partial(self, audio: np.ndarray, qid: str):
        """A running transcript while the speaker is still talking: what clears a wake that has not
        been cleared yet (words_in), and the popup's."""
        try:
            text, scored = await asyncio.get_running_loop().run_in_executor(None, transcribe_scored, audio, False)
            if self.qid == qid:
                self.partial_read = (len(audio), text, scored)   # end_check takes it when it holds all the speaker said
            if text and self.vad is not None and self.qid == qid:
                self.last_said = (text, scored)
                if not self.words_ok:
                    await self.words_in(text, scored)
                if self.words_ok and not (self.hold and not self.spk_ok) \
                        and (self.show_ok or self.named or not (self.followup or self.idle)):
                    # Held: nothing shows until it is the speaker's. With no name and no wake (a follow-up
                    # window, always listening), nothing shows until the judge says it was said to Sunday.
                    broadcast(type="partial", id=qid, text=text)
                barge = self.barge
                if barge and self not in barge["devices"] and not barge["early"] and self.words_ok:
                    await self.barge_volume(barge, text)
                if barge and not barge["early"] and bargein.EARLY_STOP.match(" ".join(text.split())):
                    # "Stop", "hold on", "never mind" stay instant: cut now, while the speaker is still
                    # talking, and let the whole transcript decide whether anything follows.
                    barge["early"] = text
                    log.info("barge-in: stopped at once on %r", text)
                    await self.silence(list(dict.fromkeys(barge["devices"] + [self])), "stop", barge["tasks"])
        finally:
            self.partial_busy = False

    async def barge_volume(self, barge: dict, text: str):
        """This device woke while another one talks, so its mic hears that one's voice
        for as long as it goes on, and the speaker's turn is decided only once it stops. The voice
        it is listening over goes back to full volume while all it has heard is that
        voice, and down again once the speaker's words show up."""
        rest, _ = bargein.strip_echo(text, barge["saying"])
        his = bargein.his_words(rest, barge["saying"])
        if not his and time.time() - barge["at"] > 1.5 and not barge.get("unducked"):
            barge["unducked"] = True
            log.info("barge-in on %s: only %s's voice so far, full volume while it listens", self.device,
                     ", ".join(d.device for d in barge["devices"]))
            for d in barge["devices"]:
                if not any(c.over_seg is not None and d in c.over_seg["ducked"] for c in cubes):
                    await d.send(type="duck", on=False)
        elif his and barge.get("unducked"):
            barge["unducked"] = False
            log.info("barge-in on %s: his words over it (%s), ducked while they are decided", self.device,
                     " ".join(his))
            for d in barge["devices"]:
                if d.is_talking():
                    await d.send(type="duck", on=True)

    async def enroll_capture(self, segment: np.ndarray, qid: str):
        """The answer to the one spoken request for voice samples: kept as samples, never
        answered as a question. Stretches unlike the rest (a TV underneath) are left out."""
        loop = asyncio.get_running_loop()
        try:
            heard = await loop.run_in_executor(None, transcribe, segment, False)
            kept = []
            for c in speaker_id.chunks(segment):
                emb, secs = await loop.run_in_executor(None, voiceprint.embed, c)
                if emb is not None:
                    kept.append((emb, secs))
            if len(kept) >= 3:
                e = np.stack([x for x, _ in kept])
                sims = e @ speaker_id._norm(e.mean(axis=0))
                kept = [k for k, s in zip(kept, sims) if s >= float(np.median(sims)) - 0.15]
            before = voiceprint.state.get("mode")
            for emb, secs in kept:
                voiceprint.add_sample(emb, {"device": self.device, "seconds": round(secs, 2), "text": heard}, "enroll")
            mode_changed(before)
            total = sum(s for _, s in kept)
            log.info("voiceprint: enrollment on %s, %d stretch(es), %.1f s of speech: %s", self.device, len(kept),
                     total, heard[:200])
            speech_log({"kind": "enroll", "at": time.time(), "qid": qid, "device": self.device, "text": heard,
                        "samples": len(kept), "speech_s": round(total, 1), "voiceprint": voiceprint.status()})
            self.archive(segment, {"qid": qid, "device": self.device, "text": heard, "kind": "enrollment",
                                   "done": f"kept {len(kept)} stretch(es) as his"})
            line = ("Thanks, I have your voice now." if total >= 6 else
                    "Thanks. I'll learn the rest of your voice as we talk." if kept else
                    "I didn't catch that, so I'll learn your voice as we talk instead.")
            await self.announce(line, new_qid(), "command")
        except Exception:
            log.exception("enrollment failed")
        finally:
            await self.idle_if_done()

    async def ask_for_voice(self):
        """The one spoken request for a few sentences of the owner's voice."""
        qid = new_qid()
        broadcast(type="announce", id=qid, text=ENROLL_ASK)
        await self.announce(ENROLL_ASK, qid, "enroll")
        self.enroll_until = time.monotonic() + 90
        await self.send(type="listen")   # the mic opens once it has finished saying it

    async def unmute_check(self, segment: np.ndarray):
        """Muted: a wake is only for "unmute". Anything else is dropped, unheard by Claude."""
        heard = await asyncio.get_running_loop().run_in_executor(None, transcribe, segment)
        if heard and UNMUTE_SAID.search(heard):
            set_muted(False, "voice")
        else:
            log.info("muted; dropped: %s", heard or "(nothing)")
        await self.send(type="idle")

    def archive(self, audio, meta: dict):
        """Keep this wake's audio and what was decided, for setting the threshold from real wakes."""
        if SPEAKER and audio is not None and len(audio):
            asyncio.get_running_loop().run_in_executor(None, voiceprint.keep_wake, audio, meta)

    async def ignore(self, qid, heard: str, followup: bool, why: str, spk_rec: dict):
        """Not the owner's voice: nothing is said, nothing chimes, nothing shows."""
        log.info("ignored (%s): %s", why, heard)
        self.log_heard(qid, heard, followup=followup, discarded=why, speaker=spk_rec)
        await self.dropped(qid)

    async def hear_turn(self, segment, qid: str, followup: bool, playing: bool, barge: dict | None, heard: str | None,
                        wake: dict | None, spk: dict | None, pre_scored, spk_future) -> "HeardTurn":
        """What was said and whose voice it is: the transcription and the voice score, side by side."""
        loop = asyncio.get_running_loop()
        said = HeardTurn(self, qid, followup, barge)
        said.heard, said.spk = heard, spk
        # The last word and how the end of the turn was read, for this turn's stopwatch (the next
        # listen moves both).
        said.t_end0 = getattr(self, "t_last_word", 0) or self.t_end
        said.end_why0 = getattr(self, "end_why", "")
        said.enforce = SPEAKER and voiceprint.enforcing
        # Held, nothing shows until the voice is the owner's; the same while enforcing for anything else.
        # And nothing shows for a listen no words have cleared yet, until these are found to be words.
        said.words = not wake or wake.get("words", True)
        said.quiet = (said.enforce and not (wake and wake.get("cleared"))) or not said.words
        if not said.quiet:
            broadcast(type="status", id=qid, text="Thinking", kind="thinking")
        # Whose voice, scored alongside the transcription: the wake word and what followed it.
        said.spk_audio = None
        if segment is not None:
            pre = (wake or {}).get("preroll")
            said.spk_audio = np.concatenate([pre, segment]) if pre is not None else segment
        spk_task = spk_future or (loop.create_task(speaker_score(said.spk_audio)) if said.spk is None else None)
        said.scored = pre_scored        # how sure the recognizer was of each word (NonspeechService.py)
        try:
            if said.heard is None:      # already transcribed when the open ear heard it, or at the pause
                said.heard, said.scored = await loop.run_in_executor(None, transcribe_scored, segment)
        except BaseException:
            if spk_task:
                spk_task.cancel()
            if barge:
                await self.release_barge(barge, go_on("transcription failed"), "", qid)
            raise
        said.t_text = time.monotonic()
        if spk_task:
            said.spk = await spk_task
        said.spk = said.spk or {"score": None, "verdict": "off", "speech_s": 0.0, "ms": 0, "emb": None}
        waited = max(0.0, time.monotonic() - said.t_text)
        said.idle = bool((wake or {}).get("idle"))
        said.kind = "open ear" if segment is None else "always listening" if said.idle else "follow-up" if followup else \
            "wake over its speech" if barge else "wake"
        info = (wake or {}).get("info") or {}
        said.action, said.spk_why = speaker_action(said.spk, barge=bool(barge), playback=own_playback(info))
        if info.get("by") == "button":
            said.action, said.spk_why = "pass", "the button: someone at the cube"
        plain = " ".join((said.heard or "").split())
        said.always = bool(MUTE_SAID.match(plain) or STOP_SAID.match(plain) or bargein.STOP.match(plain)
                           or (barge and barge.get("early")))
        # "Close that", "got it", "thanks": with a canvas on screen, words that take it down.
        said.dismiss = bool(showing) and canvases.is_dismissal(plain)
        said.spk_extra = {"kind": said.kind, "waited_ms": int(waited * 1000), "prob": info.get("prob"),
                          "echo": info.get("echo"), "computer_audio": playing or computer_playing(),
                          "early": (self.spk_early or {}).get("score") if wake else None}
        return said

    async def wordless(self, said: "HeardTurn", wake: dict | None, segment) -> str:
        """Why what was said has no words in it for Sunday, or ""."""
        # No words, no answer and no sound: a cough, a click or a dish written down as nothing,
        # a filler, an annotation or a word the recognizer made up. A wake word no words have
        # cleared needs its own name in what it heard too, or what woke it was a sound. A
        # plain stop or mute always acts.
        no_words = "" if said.always else nonspeech.junk(said.heard or "", said.scored)
        if no_words == "a phrase the recognizer makes up from noise" and said.dismiss and said.scored \
                and all(c >= nonspeech.SURE for _, c in said.scored):
            # A plain "thanks" is what the recognizer writes for noise, so on its own it is dropped.
            # With a canvas up and every word of it heard clearly, it closes the canvas.
            no_words = ""
        if not no_words and not said.always and not said.dismiss and not said.words and (wake or {}).get("by_word") \
                and not words_past_name(said.heard or "", said.scored):
            no_words = "its name and nothing after it"     # its name alone asks for nothing
        # A wake word wake is answered only if its name was heard: in the wake word's own second,
        # or in what was said, read on its own or with the wake word before it. Otherwise a cough
        # or a television woke it during talk to someone else, and the voice or how the words
        # read does not change that. The same on the cube and the Mac. A loud word and then a
        # pause ("Huh?", "Sit.") is not its name either.
        if not no_words and not said.always and not said.words and (wake or {}).get("by_word") \
                and not (wake or {}).get("named") \
                and not nonspeech.wake_word_heard(said.heard, said.scored):
            pre = wake.get("preroll")
            whole = await asyncio.get_running_loop().run_in_executor(
                None, transcribe_scored, np.concatenate([pre, segment]), False) \
                if pre is not None and segment is not None else ("", [])
            if not nonspeech.wake_word_heard(*whole):
                no_words = "woken by a sound: its name is not in what it heard"
        return no_words

    def own_echo(self, said: "HeardTurn", barge: dict | None, recent: str) -> str:
        """Why what was heard is Sunday's own voice, or ""."""
        said_cmd = MUTE_SAID.match(said.heard.strip()) or STOP_SAID.match(said.heard.strip()) or UNMUTE_SAID.search(said.heard) \
            or talk.asked_mode(said.heard) or talk.asked_always(said.heard) is not None \
            or ELEVEN_ON_SAID.match(said.heard.strip()) or ELEVEN_OFF_SAID.match(said.heard.strip()) \
            or OVERLAY_ON_SAID.match(said.heard.strip()) or OVERLAY_OFF_SAID.match(said.heard.strip()) or said.dismiss
        own = None if said_cmd else bargein.own_voice(said.heard, " ".join(
            x for x in (recent, barge["saying"] if barge else "") if x))
        return own["why"] if own else ""

    async def turn_barge(self, said: "HeardTurn", barge: dict, recent: str) -> str | None:
        """Someone talked over Sunday. None when that ends the turn; otherwise the note that goes in front of
        a correction, or ""."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        enforce, always, spk, action, spk_why = said.enforce, said.always, said.spk, said.action, said.spk_why
        redirect_note = ""
        if enforce and action == "reject" and not always and not words_decide(spk, self):
            # Not the owner's voice over Sunday's: it keeps talking at full volume, and nothing is answered.
            await self.release_barge(barge, {"decision": "continue", "reason": "not his voice: " + spk_why,
                                             "by": "speaker", "ms": spk.get("ms", 0)}, heard, qid)
            await self.ignore(qid, heard, followup, "not his voice", spk_done("ignored"))
            return None
        # Only an explicit stop or a correction of what it is
        # saying cuts it off; anything else waits its turn behind it. A device that woke
        # on its own speech while it talked heard its own voice as often as the owner's: only a
        # plain stop or a plain correction acts then, unless the voice is plainly the owner's.
        strict = self in barge["devices"] and not (enforce and spk.get("verdict") == "accept")
        if MUTE_SAID.match(heard.strip()):
            verdict = {"decision": "stop", "reason": "mute", "by": "regex", "ms": 0}
        elif barge["early"]:
            rest, _ = bargein.strip_echo(heard, barge["saying"])
            stop = bool(bargein.STOP.match(" ".join(rest.split()))) or not rest.strip()
            verdict = {"decision": "stop" if stop else "redirect", "by": "partial", "ms": 0,
                       "reason": f"stopped at once on {barge['early']!r}" + ("" if stop else ", then answering the rest")}
        elif barge.get("verdict"):
            verdict = barge["verdict"]     # the open ear already decided: a correction
        else:
            verdict = await bargein.decide(heard, barge["saying"], barge["question"], recent=recent,
                                           strict=strict)
        decision = await self.release_barge(barge, verdict, heard, qid)
        if verdict.get("by") == "echo":
            # Nothing was said: the mic heard Sunday's own voice. Never answered.
            log.info("discarded (its own voice): %s", heard)
            self.log_heard(qid, heard, followup=followup, discarded="its own voice coming back through the mic",
                           speaker=spk_done("its own voice"))
            await self.dropped(qid)
            return None
        if verdict.get("echo"):
            log.info("took its own words out of what was heard: %s -> %s", heard, verdict["text"])
            heard = said.heard = verdict["text"]
        if decision == "stop":
            await self.stop_everything("stop" if verdict["reason"] != "mute" else "mute")
        if decision == "stop" and verdict["reason"] != "mute":
            self.log_heard(qid, heard, followup=followup, command="stop",
                           speaker=spk_done("stopped: a stop over its speech acts whoever says it"))
            broadcast(type="done", id=qid, command="stop")
            await self.send(type="idle")
            return None
        if decision != "redirect" and enforce and action in ("borderline", "reject") \
                and verdict.get("by") != "echo" and (heard or "").strip():
            # Over its speech, with a voice that may not be the owner's: what was said waits its turn
            # only if it was said to Sunday.
            # With no name to open it (a follow-up window), no verdict in time is not a yes either.
            verdict = await directed(heard)
            if verdict is False or (verdict is None and followup):
                why = "not plainly his voice, and " + ("not said to Sunday" if verdict is False else "no verdict")
                await self.ignore(qid, heard, followup, why, spk_done("ignored after the directed check"))
                return None
        if decision == "redirect":
            was = barge["question"]
            redirect_note = ("(He cut you off mid-answer to correct you. You were "
                             + (f"answering \"{was}\"" if was else "making an announcement")
                             + (f" and had got as far as: \"{barge['saying'][-300:]}\"" if barge["saying"] else "")
                             + ". Take what he says now as a correction of that, and answer what he actually means.)")
        return redirect_note

    async def said_own_voice(self, said: "HeardTurn", barge: dict | None, recent: str) -> bool:
        """Its own voice, written down as if the speaker had said it. True when that ends the turn."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        own = self.own_echo(said, barge, recent)
        if own:
            # Dropped whole. No answer, and nothing said about it either: no "didn't catch that", no apology.
            log.info("discarded (its own voice: %s): %s", own, heard)
            self.log_heard(qid, heard, followup=followup, discarded="its own voice", reason=own,
                           speaker=spk_done("its own voice"))
            await self.dropped(qid)
            return True
        return False

    async def not_his_voice(self, said: "HeardTurn") -> bool:
        """Plainly not the owner's voice, or borderline and not said to Sunday. True when that ends the turn."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        enforce, spk, action, idle = said.enforce, said.spk, said.action, said.idle
        # Whose voice: plainly not the owner's is ignored without a sound; a borderline score goes
        # ahead only if the words were said to Sunday.
        if enforce and action == "reject" and not words_decide(spk, self):
            await self.ignore(qid, heard, followup, "not his voice", spk_done("ignored"))
            return True
        if enforce and action in ("borderline", "reject"):
            # In a follow-up or always-listening listen, which no name opened, no verdict in time
            # is not a yes either.
            verdict = await directed(heard, idle)
            if verdict is False or (verdict is None and followup):
                why = "not plainly his voice, and " + ("not said to Sunday" if verdict is False else "no verdict")
                await self.ignore(qid, heard, followup, why, spk_done("ignored after the directed check"))
                return True
        return False

    async def said_talk_mode(self, said: "HeardTurn") -> bool:
        """Who holds the conversation. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        talk_to = talk.asked_mode(heard)
        if talk_to:
            # Switching to a brain that can't be had yet still switches: until it connects, answers come
            # the usual way, and the line says so.
            self.log_heard(qid, heard, followup=followup, command="talk " + talk_to,
                           speaker=spk_done("talk mode switched"))
            got = await switch_talk(talk_to, "voice")
            await self.confirm(qid, heard, talk.switch_line(talk_to, got["changed"], got["why_not"] or ""), followup)
            return True
        return False

    async def said_always(self, said: "HeardTurn") -> bool:
        """Listening all the time or only for its name. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        always_to = talk.asked_always(heard)
        if always_to is not None:
            self.log_heard(qid, heard, followup=followup, command="always " + ("on" if always_to else "off"),
                           speaker=spk_done("always listening switched"))
            line = talk.always_line(always_to, set_always(always_to, "voice"))
            await self.confirm(qid, heard, line, followup)
            return True
        return False

    async def said_voice(self, said: "HeardTurn") -> bool:
        """Which voice it speaks in. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        voice = "elevenlabs" if ELEVEN_ON_SAID.match(heard.strip()) else \
            "local" if ELEVEN_OFF_SAID.match(heard.strip()) else ""
        if voice:
            # Confirmed in the voice it switched to.
            self.log_heard(qid, heard, followup=followup, command="voice " + voice,
                           speaker=spk_done("voice switched"))
            changed = eleven.set(voice == "elevenlabs", "voice")
            if voice == "local":
                line = "Okay, back to my normal voice." if changed else "I'm already using my normal voice."
            elif not eleven_tts.KEY:
                line = "I don't have an ElevenLabs key, so I'll keep my normal voice."
            else:
                await eleven.warm()
                line = "Okay, this is my ElevenLabs voice." if changed else "I'm already using ElevenLabs."
            await self.confirm(qid, heard, line, followup)
            return True
        return False

    async def said_overlay(self, said: "HeardTurn") -> bool:
        """The Windows overlay, on or off. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        overlay = "on" if OVERLAY_ON_SAID.match(heard.strip()) else \
            "off" if OVERLAY_OFF_SAID.match(heard.strip()) else ""
        if overlay:
            # Heard and answered the same either way; only that screen changes.
            self.log_heard(qid, heard, followup=followup, command="overlay " + overlay,
                           speaker=spk_done("overlay switched"))
            line = overlay_line(overlay == "on")
            log.info("overlay %s by voice", overlay)
            broadcast(type="overlay", on=overlay == "on", by="voice")
            await self.confirm(qid, heard, line, followup)
            return True
        return False

    async def said_command(self, said: "HeardTurn") -> bool:
        """Closing the canvas, mute and stop. True when one was said."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        command = "mute" if MUTE_SAID.match(heard.strip()) else \
            "stop" if STOP_SAID.match(heard.strip()) or bargein.STOP.match(" ".join(heard.split())) else ""
        if said.dismiss and not command:
            # The canvas comes down on every screen, without a model turn and without a word.
            self.log_heard(qid, heard, followup=followup, command="close canvas",
                           speaker=spk_done("closed the canvas"))
            close_canvas("voice")
            if not followup:
                # Shown only after a name or the button: in a follow-up or always listening, an
                # overheard "thanks" still closes the canvas, but its words never show.
                broadcast(type="heard", id=qid, text=heard)
            broadcast(type="done", id=qid, command="close")
            await self.idle_if_done()
            return True
        if command:
            # Done without a word: "mute" turns the microphone off, "stop" silences Sunday.
            self.log_heard(qid, heard, followup=followup, command=command,
                           speaker=spk_done(f"{command}: acts whoever says it"))
            if command == "mute":
                set_muted(True, "voice")
            # Either way every speaker goes quiet now, whichever one heard it.
            await self.stop_everything(command)
            broadcast(type="done", id=qid, command=command)
            await self.send(type="idle")
            return True
        return False

    async def not_said_to_it(self, said: "HeardTurn", wake: dict | None, playing: bool) -> bool:
        """Whether the words were for Sunday. True when they were not, which ends the turn."""
        qid, followup, heard, barge, spk_done = said.qid, said.followup, said.heard, said.barge, said.spk_done
        words, idle, spk = said.words, said.idle, said.spk
        # Its name opened this listen: what follows is said to Sunday, whatever
        # the computer is playing.
        why = "" if ((wake or {}).get("named") and not followup) else \
            await not_for_sunday(heard, followup, playing or computer_playing())
        if not why and followup and not (wake or {}).get("judged") and not nonspeech.opens_with_name(heard) \
                and (verdict := await directed(heard, idle)) is not True:
            # After a reply it listens without its name, so what it heard there is a decision: put
            # to the judge with what it just said, an answer to it or more for it is answered, and
            # talk to someone else, or the room, is not. No verdict in time is not a yes.
            # Words that open with its name ("Someday, that was wrong", as the recognizer
            # wrote "Sunday") are said to it, and are never put to the judge.
            why = "not said to Sunday: " + ("what always listening heard" if idle else "the follow-up") \
                + (" read as overheard" if verdict is False else ": no verdict")
        if not why and not words and wake and wake.get("by_word") and not barge \
                and spk.get("score") is not None and spk["score"] < not_his_line(self) \
                and await directed(heard) is False:
            # A wake nothing cleared while it listened, its name in it or not ("Sunday" and then
            # a television talking straight on): a television or the room, by both the words and
            # the voice. Either alone keeps it, and it is answered.
            why = f"not said to Sunday: the words read as overheard and the voice scored {spk['score']:.2f}"
        spk_rec = spk_done("dropped: " + why if why else "answered")
        self.log_heard(qid, heard, followup=followup, computer_audio=playing or computer_playing(),
                       discarded=why or None, speaker=spk_rec)
        if why:
            log.info("discarded (%s): %s", why, heard)
            if len(nonspeech.real_words(heard)) >= 3 and (not idle or (spk.get("score") or 0) >= SPEAKER_HIS):
                # Into the conversation as heard and set aside, so "did you hear that?" gets the
                # truth and the words can still be answered. Of what always listening sets aside,
                # only what sounds like the owner: the rest is the room, all day.
                notes.log("dropped", heard)
            await self.dropped(qid)
            return True
        return False

    async def take_turn(self, said: "HeardTurn", me, wake: dict | None, segment) -> bool:
        """These words are for Sunday: the newest question wins, and talk mode answers it when it is on.
        True when talk mode has answered."""
        qid, followup, heard, spk = said.qid, said.followup, said.heard, said.spk
        quiet, action, spk_why = said.quiet, said.action, said.spk_why
        t_end0, end_why0, t_text = said.t_end0, said.end_why0, said.t_text
        if quiet:
            # Nothing cleared it while the speaker talked, and it is answered: the held chime and ring,
            # late but not lost, and only now anything on the overlay.
            if wake and self.vad is None:
                await self.send(type="speech")
            broadcast(type="status", id=qid, text="Thinking", kind="thinking")
        # The talk went on: the answered turn before this one was the owner's.
        followed_up(spk)
        broadcast(type="heard", id=qid, text=heard)
        close_canvas("next question")     # a new question: the last answer's detail comes down
        # The newest question is the only one worth answering: an older one still being
        # worked on, with nothing said yet, is dropped rather than answered late.
        me.heard_at = time.time()
        for t in list(self.turns):
            if t is not me and getattr(t, "heard_at", 0) and not getattr(t, "spoke", False) \
                    and not getattr(t, "voiced", False):
                t.cut_cause = "superseded"
                t.cancel()
                inflight.pop(getattr(t, "heard", ""), None)
        me.heard = heard
        task("start", "q-" + qid, "Question", heard, "Thinking")
        notes.log("user", heard)
        if talk.ends(heard):
            convo.end("he said goodbye")
            me.goodbye = True        # answered, and no window after it
        elif followup or talk.opens(heard):
            convo.engaged("he went on without its name" if followup else "he asked to talk")
        else:
            convo.touch()
        if talk_mode.mode != "local" and await self.talk_turn(heard, qid, me, followup, spk, action, spk_why,
                                                              segment, t_end0, end_why0, t_text):
            return True
        return False

    async def turn(self, segment: np.ndarray, qid: str, followup: bool = False, playing: bool = False,
                   barge: dict | None = None, heard: str | None = None, began: float | None = None,
                   own_after: float | None = None, wake: dict | None = None, spk: dict | None = None,
                   pre_scored=None, spk_future=None):
        asyncio.current_task().qid = qid
        said = await self.hear_turn(segment, qid, followup, playing, barge, heard, wake, spk, pre_scored, spk_future)
        t_text, heard = said.t_text, said.heard
        enforce, spk = said.enforce, said.spk
        action, spk_why, always, spk_done = said.action, said.spk_why, said.always, said.spk_done

        no_words = await self.wordless(said, wake, segment)
        if no_words:
            log.info("dropped, no words (%s): %r", no_words, heard or "")
            self.log_heard(qid, heard or "", followup=followup, discarded="no words: " + no_words,
                           speaker=spk_done("no words: " + no_words))
            if barge:
                await self.release_barge(barge, go_on("no words: " + no_words), heard or "", qid)
            await self.dropped(qid)
            return

        if not enforce and action != "pass":
            spk_why = said.spk_why = f"shadow, would {'ignore' if action == 'reject' else 'judge the words'}: {spk_why}"
        # What any device was playing while the speaker talked: a transcript that is mostly that is its
        # own voice coming back through a mic, and is dropped whole, never answered.
        recent = said_lately((began if began is not None else self.t_end - 10) - ECHO_LAG, self, own_after)
        redirect_note = ""
        if barge:
            redirect_note = await self.turn_barge(said, barge, recent)
            if redirect_note is None:
                return
            heard = said.heard
        if not heard:
            spk_done("nothing heard")
            broadcast(type="idle", id=qid)
            await self.send(type="idle")
            return
        if await self.said_own_voice(said, barge, recent):
            return
        if not barge and not always and await self.not_his_voice(said):
            return
        log.info("heard (%d ms to text): %s", (t_text - self.t_end) * 1000, heard)
        if await self.said_talk_mode(said) or await self.said_always(said) or await self.said_voice(said) \
                or await self.said_overlay(said) or await self.said_command(said):
            return
        if await self.not_said_to_it(said, wake, playing):
            return
        me = asyncio.current_task()
        if await self.take_turn(said, me, wake, segment):
            return

        await SpokenAnswer(self, said, me, barge, segment, playing, redirect_note).run()

    def start_speaker(self, qid, heard: str, followup: bool, me) -> tuple:
        """(the queue an answer's sentences go into, its utterance record, the task saying them)."""
        sentences: asyncio.Queue = asyncio.Queue()
        utt = utterance(qid, "followup" if followup else "reply", heard, me.heard_at)
        utt["device"] = self.device
        me.utt = utt
        speaker = asyncio.create_task(self.speak(sentences, qid, utt))
        speaker.turn = me
        return sentences, utt, speaker

    def stopwatch(self, qid, heard: str, utt: dict, t_end0: float, t_text: float, t_ready, end_check: str,
                  by: str, **extra) -> dict:
        """A spoken turn's steps from the last word, into the speech log."""
        ms = lambda t: int((t - t_end0) * 1000) if t else None   # noqa: E731
        rec = {"kind": "timing", "at": time.time(), "qid": qid, "device": self.device, "heard": heard,
               "text_ms": ms(t_text), "first_sound_ms": ms(utt.get("_first")), "answer_ms": ms(t_ready),
               "by": by, "waiting_line": (utt.get("filler") or [""])[0], "end_check": end_check, **extra}
        speech_log(rec)
        return rec

    async def follow_up(self, me, reply: str):
        """After a reply: a window to keep talking without the wake word, FOLLOWUP_WINDOW seconds,
        or TALK_WINDOW once the speaker and Sunday are talking (talk.Conversation). None after a goodbye.
        A Mac listen over the reply that no words have cleared does not cost it: the Mac opens
        the window once that listen closes, and drops it if the words were taken."""
        if reply:
            last_spoke_to.update(device=self.device, at=time.monotonic())   # always listening stays here
        if FOLLOWUP and reply and not getattr(me, "goodbye", False) and not (AUDIO_GATE and computer_playing()) \
                and not (self.turns - {me}) \
                and (self.vad is None or (self.ear and self.barge is not None and not self.words_ok)):
            await self.send(type="listen")   # the cube answers with "wake" once it has finished speaking

    async def talk_turn(self, heard: str, qid: str, me, followup: bool, spk: dict, action: str, spk_why: str,
                        segment, t_end0: float, end_why0: str, t_text: float) -> bool:
        """Answered by the talk brain (TalkModeService.py): Grok or an ElevenLabs agent, in its own
        voice, with Claude behind its sunday tool. Everything before this (whose voice, the
        commands, whether it was said to Sunday) has already run. False, before a sound of it,
        when it can't be had: then Sunday's own answer path answers, as if the mode were local."""
        brain = talk_brains.get(talk_mode.mode)
        if brain is None:
            return False
        if why := brain.unavailable():
            log.info("talk: %s can't be had (%s); Sunday answers", brain.name, why)
            return False
        # Whose words these were, for anything Claude's answer sends, pays or deletes (action_gate).
        note_turn(qid, source="voice", heard=heard, device=self.device, score=spk.get("score"), why=spk_why,
                  voice=whose_voice(spk, action))
        sentences, utt, speaker = self.start_speaker(qid, heard, followup, me)
        answer = TalkAnswer(qid, me, sentences, utt)
        tools_ran: list = []          # (name, args, what it was told)
        audio = talk.pcm16(segment) if segment is not None and len(segment) else None

        async def run_tool(name, args):
            out = await self.talk_tool(name, args, heard, qid, me)
            tools_ran.append((name, args, out))
            return out

        rules = talk.instructions(_render, "a computer's microphone" if self.ear else "the speaker cube", live_now(),
                                  history.just_before(turns_since(history.WITHIN)[-24:], heard, 6))

        try:
            async with contextlib.aclosing(brain.turn(audio=audio, text=heard, instructions=rules,
                                                      run_tool=run_tool, wait_played=self.played_out)) as stream:
                async for ev in stream:
                    await self.talk_event(ev, answer)
        except talk.Unavailable as e:
            answer.close_all()
            speaker.cancel()
            log.info("talk: %s couldn't answer (%s); Sunday answers", brain.name, e)
            return False
        except asyncio.CancelledError:
            answer.close_all()
            speaker.cancel()
            cause = getattr(me, "cut_cause", "") or "disconnect"
            log_said(utt, cause)
            notes.log("assistant", " ".join(st.text.strip() for st in answer.stretches).strip() + " [interrupted]")
            broadcast(type="done", id=qid, interrupted=True, cause=cause)
            task("end", "q-" + qid)
            raise
        except Exception as e:
            answer.close_all()
            log.warning("talk: %s failed mid-answer: %s", brain.name, f"{type(e).__name__}: {e}"[:200],
                        exc_info=True)
            if not any(st.played for st in answer.stretches):
                said = getattr(me, "talk_said", "")
                if not said:
                    speaker.cancel()
                    return False
                # Claude has answered and the brain never said it: Sunday says it in its own voice.
                utt["sentences"].append(said)
                await sentences.put(said)
                answer.stretches.append(type("Line", (), {"text": said, "played": 1})())
        await sentences.put(None)
        await speaker
        reply = " ".join(st.text.strip() for st in answer.stretches if st.text.strip()).strip()
        stopwatch = self.stopwatch(qid, heard, utt, t_end0, t_text, answer.t_ready, end_why0, brain.name,
                                   tools=[name for name, _, _ in tools_ran])
        log.info("stopwatch %s: text %s ms, first sound %s ms (%s%s)", qid, stopwatch["text_ms"],
                 stopwatch["first_sound_ms"], brain.name, ", asked Claude" if tools_ran else "")
        utt["intended"] = reply
        log_said(utt)
        broadcast(type="done", id=qid)
        task("end", "q-" + qid)
        notes.log("assistant", reply or "[said nothing]")
        last_turn["heard"] = heard
        await self.follow_up(me, reply)
        return True

    async def talk_event(self, ev: tuple, answer: "TalkAnswer"):
        """One thing the talk brain sent: its speech starting, sound, words, the end of a stretch, or a tool."""
        if ev[0] == "start":
            answer.current = talk.Said()
            answer.stretches.append(answer.current)
            answer.me.spoke = True
            await answer.sentences.put(answer.current)
        elif ev[0] == "audio" and answer.current is not None:
            answer.t_ready = answer.t_ready or time.monotonic()
            answer.current.feed(ev[1])
        elif ev[0] == "text" and answer.current is not None:
            lead = " " if not answer.current.text and len(answer.stretches) > 1 else ""
            answer.current.text += ev[1]
            # Kept current as it is written, so a barge-in knows what it was saying
            # (barge_context) and its own voice coming back is known for what it is.
            answer.utt["intended"] += lead + ev[1]
            broadcast(type="reply", id=answer.qid, text=lead + ev[1])
        elif ev[0] == "end" and answer.current is not None:
            answer.current.close()
            if answer.current.text.strip():
                answer.utt["sentences"].append(answer.current.text.strip())
            answer.current = None
        elif ev[0] == "tool":
            status = "Working on it" if ev[1] == "sunday" else "Wrapping up"
            broadcast(type="status", id=answer.qid, text=status, kind="tool")
            task("update", "q-" + answer.qid, status=status)

    async def played_out(self):
        # Its next words wait until the last ones have played out.
        for _ in range(600):
            if time.monotonic() >= self.live().play_until - 0.2:
                return
            await asyncio.sleep(0.05)

    async def talk_tool(self, name: str, args: dict, heard: str, qid: str, me) -> str:
        """The talk brain's tools. `sunday` is Claude on the Pi, through the answer path a spoken
        question takes (ask_text): its lookups, jobs, action check and speech gate. An answer not
        in by TALK_TOOL_WAIT is said in Sunday's own voice when it lands, as a late answer."""
        if name == "end_conversation":
            convo.end("he said he was done")
            me.goodbye = True
            return "ok"
        if name != "sunday":
            return f"There is no tool named {name}."
        request = " ".join(str(args.get("request") or heard).split())[:2000] or heard
        log.info("talk: %s asks Claude: %s", talk_mode.mode, request[:160])
        work = asyncio.ensure_future(ask_text(request, free_thread(), qid))
        try:
            out = await asyncio.wait_for(asyncio.shield(work), TALK_TOOL_WAIT)
        except asyncio.TimeoutError:
            asked = time.time()

            def landed(t):
                if not t.cancelled() and not t.exception() and (said := (t.result() or {}).get("said")):
                    spawn(tell_late(request, said, asked))
            work.add_done_callback(landed)
            return "Still working on it. The answer will be said on its own when it lands; tell him you're on it."
        except asyncio.CancelledError:
            work.cancel()
            raise
        except Exception as e:
            log.warning("talk: Claude's answer failed: %s", e, exc_info=True)
            return "That couldn't be done just now."
        said, unsaid = (out.get("said") or "").strip(), (out.get("unsaid") or "").strip()
        me.talk_said = said
        if out.get("error"):
            return "That couldn't be done just now."
        return (said or "There's nothing to say about that.") + (f" (More, only if he asks: {unsaid})" if unsaid else "")

    async def speak_said(self, chunk, qid, utt, turn, holding: bool) -> tuple:
        """One stretch of the talk brain's own speech (talk.Said): its audio as it comes, through
        the same speaker, clock, timeline and outbox as a line voiced here. It is already sound,
        so nothing voices or vets it. Returns (whether the speaker is held, whether any of it played)."""
        stream = chunk.audio()
        pcm = await anext(stream, b"")
        if not pcm:
            return holding, False
        if not holding:
            while self.live().vad is not None:      # never into an open mic
                await asyncio.sleep(0.2)
            await self.voice.acquire()
            holding = True
            await self.begin_speech(turn, utt, qid, talk_mode.mode)
        seq = next(_seqs)
        await self.speech(json.dumps({"type": "sentence", "text": "", "seq": seq, "boot": BOOT}), seq)
        began = max(time.monotonic(), self.live().play_until)
        while pcm:
            dev = await self.play(pcm, seq)
            if utt is not None:
                dev.last_utt = utt
            chunk.played += len(pcm)
            pcm = await anext(stream, b"")
        text = chunk.text.strip()
        dev = self.live()
        dev.timeline.append((began, dev.play_until, text))
        if TRIGGER_SAID.search(text.lower()):
            dev.trigger_until = dev.play_until + 1.0
        await self.speech(json.dumps({"type": "clause_end", "seq": seq}), seq)
        await self.speech(json.dumps({"type": "sentence_end", "seq": seq}), seq)
        if utt is not None:
            utt["_sent"].append((text, "sentence", dev.play_until))
        return holding, True

    async def announce(self, text: str, qid: str, source: str = "say", since: float | None = None):
        """Speak an announcement. The caller has already put it on the popup under qid.
        since: where the repeat guard starts comparing (repeat_guard.since_for); left out,
        a command's confirmation or the voice request only refuses what is said with it."""
        me = asyncio.current_task()
        me.qid = qid
        self.announcing.add(me)
        utt = utterance(qid, source)
        utt["device"] = self.device
        utt["intended"] = text
        utt["since"] = since if since is not None else repeats.since_for(guard, source, time.time())
        me.utt = utt
        self.t_end = time.monotonic()
        try:
            await self.speak(queued(utt, text), qid, utt)
            log_said(utt)
        except asyncio.CancelledError:
            log_said(utt, getattr(me, "cut_cause", "") or "disconnect")
            raise
        finally:
            self.announcing.discard(me)
            broadcast(type="done", id=qid)

    async def say_late(self, item: "LateItem") -> str:
        """Say a late answer here, and follow it until the last of it has played: sent is not
        heard. "heard" when every sound of it played at full volume, "repeat" when the listener had
        already heard all of it and nothing went out, "stop" when the listener stopped it; otherwise
        what kept the listener from hearing it, and then none of it counts as said, so it can be said
        again in full."""
        me = asyncio.current_task()
        me.qid = item.qid
        self.announcing.add(me)
        utt = utterance(item.qid, item.source, item.about, item.asked or 0.0)
        utt.update(device=self.device, intended=item.text, since=item.since, late_try=item.tries,
                   came=list(item.came))
        # Up to its first sound it also waits for a newer question to be answered.
        waited = time.monotonic()
        utt["_wait"] = lambda: bool(late_busy(waited))
        me.utt = utt
        self.t_end = time.monotonic()
        why = ""
        try:
            await self.speak(queued(utt, item.text), item.qid, utt)
            began = utt.get("_first")
            if began is None:
                log_said(utt)
                return "repeat"
            while True:
                dev = self.live()
                now = time.monotonic()
                if dev.turned_down >= began:
                    why = f"{dev.turned_down_why} {dev.turned_down - began:.1f} s in"
                elif dev.vad is not None and dev.words_ok:
                    why = f"he spoke to it {now - began:.1f} s in"
                elif self.lost_at >= began or dev.lost_at >= began or not dev.is_open():
                    why = "its link dropped"
                elif now >= dev.play_until and not dev.sounding or now > dev.play_until + 10:
                    break
                if why:
                    break
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            cause = getattr(me, "cut_cause", "") or "disconnect"
            log_said(utt, cause, unheard=True)
            broadcast(type="done", id=item.qid, interrupted=True, cause=cause)
            return "stop" if cause in ("stop", "mute") else f"cut off ({cause})"
        finally:
            self.announcing.discard(me)
        if why:
            log_said(utt, "talked over: " + why, unheard=True)
            broadcast(type="done", id=item.qid, interrupted=True, cause="talked over")
            return why
        log_said(utt)
        broadcast(type="done", id=item.qid)
        return "heard"

    async def spoken(self, qid: str, until: float):
        """Tell the popup when this query's reply has finished playing on the cube, or
        was cut off, so its card stays up for as long as it is being heard."""
        sounding[qid] = sounding.get(qid, 0) + 1
        try:
            while (left := min(until, self.live().play_until) - time.monotonic()) > 0:
                await asyncio.sleep(min(left, 0.5))
        finally:
            sounding[qid] -= 1
            if sounding[qid] <= 0:
                sounding.pop(qid, None)
        broadcast(type="spoken", id=qid)

    async def hush(self, seconds: float, seq: int):
        """A pause in what the cube plays, sent as silence in the same stream."""
        if seconds < 0.02:
            return
        await self.play(bytes(int(seconds * OUT_RATE) * 2), seq)

    async def play(self, pcm: bytes, seq) -> "CubeSession":
        """Send audio for sentence seq, and move on the clock its playback runs by (the cube says
        nothing when playback ends). Returns the connection the cube is on now."""
        for i in range(0, len(pcm), 8192):
            await self.speech(pcm[i:i + 8192], seq)
        dev = self.live()
        dev.play_until = max(time.monotonic(), dev.play_until) + len(pcm) / (OUT_RATE * 2)
        self.box.ends[seq] = dev.play_until
        return dev

    async def begin_speech(self, turn, utt: dict | None, qid, how: str = ""):
        """The speaker is taken: the stopwatch's first sound, and speak_start to the cube."""
        if turn:
            turn.talking = True
            turn.voiced = True
        ms = int((time.monotonic() - self.t_end) * 1000)
        last_turn.update(at=time.time(), latency_ms=ms)
        log.info("audio %d ms after end of speech%s", ms, f" ({how})" if how else "")
        if utt is not None:
            utt.setdefault("_first", time.monotonic())
        await self.speech(json.dumps({"type": "speak_start", "rate": OUT_RATE}))
        broadcast(type="speaking", id=qid, device=self.device, ear=self.ear)

    async def let_go(self, turn):
        """Give the speaker back: speak_end to the cube."""
        await self.speech(json.dumps({"type": "speak_end"}))
        if turn:
            turn.talking = False
        self.voice.release()

    async def speak(self, sentences: asyncio.Queue, qid: str | None = None, utt: dict | None = None):
        """Speak sentences as they arrive. The speaker is taken only while there is
        something to say and never while the speaker is talking, so a slow answer can wait
        while another question is asked and answered."""
        me = asyncio.current_task()
        turn = getattr(me, "turn", None)
        qid = qid or getattr(turn, "qid", None)
        line = Speaking(turn, qid, utt)
        try:
            while (chunk := await sentences.get()) is not None:
                if isinstance(chunk, talk.Said):
                    # The talk brain's own speech: sound it made, not words to voice here.
                    line.holding, played = await self.speak_said(chunk, qid, utt, turn, line.holding)
                    line.said = line.said or played
                    if line.holding and sentences.empty():
                        await self.let_go(turn)
                        line.holding = False
                    continue
                await self.speak_line(line, chunk, sentences)
            if line.holding:
                await self.speech(json.dumps({"type": "speak_end"}))
        finally:
            if line.holding:
                if turn:
                    turn.talking = False
                self.voice.release()
            if line.said and qid:
                spawn(self.spoken(qid, self.live().play_until))
        if not self.turns - {turn} and self.live().vad is None:
            await self.send(type="idle")
            broadcast(type="idle")

    async def speak_line(self, line: "Speaking", chunk, sentences: asyncio.Queue):
        """One sentence of the answer, vetted and then played a piece at a time."""
        utt = line.utt
        text = speakable(chunk)
        if not text:
            return
        # The repeat guard: a line that repeats what the listener has already heard is never said,
        # whichever path sent it. First the free check, before any voice is made for it.
        if not await vet_line(chunk, text, utt, self.device, final=False):
            return
        # The voice is given the line the way a person says it (SpokenFormUtility.py); the guard,
        # the logs and the popup keep it as written.
        said_text = spoken.form(text)
        # ElevenLabs streams a whole sentence as soon as a clause and phrases it better
        # whole, pausing at its commas as a reader would; Kokoro makes each piece before
        # any of it plays, so it is given the sentence a clause at a time.
        pieces = [said_text] if not eleven.unavailable() else clauses(said_text)
        cursor = 0
        seq = None
        vetted = refused = False
        for n, piece in enumerate(pieces):
            # Made while the cube is still playing the piece before it. ElevenLabs
            # arrives in chunks and each goes to the cube as it lands; the local voice in one.
            at = max(said_text.find(piece, cursor), 0)
            cursor = at + len(piece)
            audio = prefetched_stream(piece) if piece == said_text and piece in prefetched \
                else tts_stream(piece, said_text, at, line.before)
            continuing = line.holding and n == 0
            pcm = await anext(audio, b"")
            if not pcm:
                continue
            if not line.holding:
                # The speaker is talking, or another device in the room is listening:
                # either way this answer waits rather than playing into an open mic.
                # A late answer also waits while a newer question is being answered.
                await self.wait_to_speak(utt)
                if utt is not None and chunk in utt.get("filler", ()) and utt.get("_answered"):
                    # The answer was ready before the filler made a sound: it is never said.
                    with contextlib.suppress(Exception):
                        await audio.aclose()
                    refused = True
                    break
                vetted = True
                refused = await self.take_speaker(line, chunk, text)
            elif not vetted:
                vetted = True
                refused = not await vet_line(chunk, text, utt, self.device)
            if refused:
                with contextlib.suppress(Exception):
                    await audio.aclose()
                break
            if seq is None:
                seq = next(_seqs)
            following = pieces[n + 1] if n + 1 < len(pieces) else None
            await self.play_piece(line, piece, following, pcm, audio, seq, continuing)
        if refused:
            # Not a sound of it went out. The speaker goes back if nothing else is ready.
            if line.holding and sentences.empty():
                await self.let_go(line.turn)
                line.holding = False
            return
        if seq is not None:
            # The cube plays a sentence it holds whole, and drops one it lost half of.
            await self.speech(json.dumps({"type": "sentence_end", "seq": seq}), seq)
        line.before = said_text
        if utt is not None:
            utt["_sent"].append((text, "filler" if chunk in utt["filler"] else "sentence",
                                 self.live().play_until))
        if sentences.empty():
            # Nothing more ready: give the speaker back while the rest is worked out.
            await self.let_go(line.turn)
            line.holding = False

    async def wait_to_speak(self, utt: dict | None):
        """Holds an answer back while the speaker must stay quiet."""
        since = time.monotonic()
        while self.live().vad is not None or (others_listening(self.live()) and
                                              time.monotonic() - since < OTHER_MIC_WAIT) \
                or (utt is not None and "_wait" in utt and utt["_wait"]()):
            await asyncio.sleep(0.2)

    async def take_speaker(self, line: "Speaking", chunk, text: str) -> bool:
        """Take the speaker and check the line a last time. True when the line is refused."""
        await self.voice.acquire()
        line.holding = True     # from here a cancel gives the speaker back (finally)
        # Then the deciding check, with the speaker held and just before the
        # first sound, against everything really said by now on every speaker.
        refused = not await vet_line(chunk, text, line.utt, self.device)
        if refused:
            line.holding = False
            self.voice.release()
        else:
            await self.begin_speech(line.turn, line.utt, line.qid)
        return refused

    async def play_piece(self, line: "Speaking", piece: str, following: str | None, pcm: bytes, audio, seq: int,
                         continuing: bool):
        """Play one clause as its audio arrives."""
        # Tell the cube what it is about to say, so its own "Sunday" or "stop" is never taken for the speaker's.
        await self.speech(json.dumps({"type": "sentence", "text": piece, "seq": seq, "boot": BOOT}), seq)
        if continuing:
            # The pause between two sentences of one answer, less any the cube has
            # already sat through waiting for this one.
            waited = max(0.0, time.monotonic() - self.live().play_until)
            await self.hush(PAUSE_SENTENCE - line.last_tail - waited, seq)
        tagged = bool(TRIGGER_SAID.search(piece.lower()))
        began = max(time.monotonic(), self.live().play_until)
        tail = 0.0
        while pcm:
            tail = quiet_tail(pcm, tail)
            dev = await self.play(pcm, seq)
            if tagged:
                # Another device's wake word can hear this one say "Sunday".
                dev.trigger_until = dev.play_until + 1.0
            line.said = True
            if line.utt is not None:
                dev.last_utt = line.utt
            pcm = await anext(audio, b"")
        if following is not None:
            await self.hush(pause_between(piece, following) - tail, seq)
        line.last_tail = tail
        # When each clause plays, so what the open ear hears can be checked against it.
        self.live().timeline.append((began, self.live().play_until, piece))
        await self.speech(json.dumps({"type": "clause_end", "seq": seq}), seq)


TOOL_LABELS = {
    "Bash": "Running a command", "WebSearch": "Searching the web", "WebFetch": "Reading a page",
    "Read": "Reading a file", "Grep": "Searching files", "Glob": "Searching files",
    "Edit": "Editing a file", "Write": "Writing a file", "Task": "Starting a helper", "Agent": "Starting a helper",
}


# Muted by voice ("mute", "mute the microphone"). While muted the cube still hears its wake
# word, but the only thing acted on after it is "unmute"; everything else is dropped unanswered.
# The state is kept on disk, so a restart stays muted.
MUTE_FILE = DATA / "muted.json"
MUTE_SAID = re.compile(r"^(?:hey )?(?:sunday[,.!]? )?(?:please )?(?:mute|go mute|be muted)"
                       r"(?: (?:the|your) (?:microphone|mic)| (?:the |your )?(?:microphone|mic)| yourself)?(?: please)?[.!]?$", re.I)
UNMUTE_SAID = re.compile(r"\bun-?mute\b|\bunmuted\b", re.I)
# "Sunday, use ElevenLabs" / "Sunday, switch to the normal voice". The recognizer writes the
# name several ways: ElevenLabs, Eleven Labs, 11 Labs, eleven lab.
_EL = r"(?:eleven|11)[ -]?labs?"
_PRE = r"^(?:hey )?(?:sunday[,.!]? )?(?:please |okay,? |ok,? )?(?:can you |could you )?"
_POST = r"(?: (?:now|instead|again))?(?: please)?[.!?]?$"
ELEVEN_ON_SAID = re.compile(
    _PRE + r"(?:use|switch(?:ed)? to|change(?:d)? to|go to|turn(?:ed)? on|switch(?:ed)? on|enable|try) (?:the |your )?" + _EL
    + r"(?: voice| mode)?" + _POST, re.I)
ELEVEN_OFF_SAID = re.compile(
    _PRE + r"(?:(?:use|switch(?:ed)?(?: back)? to|change(?:d)?(?: back)? to|go back to|back to|go to) "
    r"(?:the |your |my )?(?:normal|regular|usual|old|local|default|original|own|kokoro) voice"
    r"|(?:turn(?:ed)? off|switch(?:ed)? off|disable|stop using) (?:the )?" + _EL + r"(?: voice| mode)?)" + _POST, re.I)
# "Sunday, turn the overlay off" / "overlay on": the popup on the Windows computer. It goes
# dark there, or comes back, even over a game, until it is turned off or the game ends.
_OVL = (r"(?:the |your |my |sunday'?s )?(?:windows |computer |pc |desktop |screen )?(?:overlay|over ?lay|pop-? ?up)"
        r"(?: on (?:the |my )?(?:windows|windows computer|pc|computer|desktop|screen))?")
_SET = r"(?:turn(?:ed)?|switch(?:ed)?|put|set)"
_WHERE = r"(?: on (?:the |my )?(?:windows|windows computer|pc|computer|desktop|screen))?"
OVERLAY_ON_SAID = re.compile(
    _PRE + r"(?:" + _SET + r" (?:back )?on " + _OVL + r"|" + _SET + r" " + _OVL + r" (?:back )?on"
    r"|(?:show|enable|unhide|bring back) " + _OVL + r"|bring " + _OVL + r" back|" + _OVL + r" (?:back )?on)"
    + _WHERE + r",?" + _POST, re.I)
OVERLAY_OFF_SAID = re.compile(
    _PRE + r"(?:" + _SET + r" off " + _OVL + r"|" + _SET + r" " + _OVL + r" off|(?:hide|disable) " + _OVL
    + r"|" + _OVL + r" off)" + _WHERE + r",?" + _POST, re.I)
STOP_SAID = re.compile(r"^(?:hey )?(?:sunday[,.!]? )?(?:stop|stop (?:it|that|talking)|quiet|be quiet|shut up|"
                       r"that's enough|enough)(?: please)?[.!]?$", re.I)


muted = bool(read_json(MUTE_FILE).get("muted"))


def set_muted(on: bool, by: str):
    """Mute or unmute by voice, endpoint, popup or button, and tell everyone."""
    global muted
    if on == muted:
        return
    muted = on
    try:
        write_json(MUTE_FILE, {"muted": on, "at": time.time(), "by": by})
    except OSError as e:
        log.warning("could not save the mute state: %s", e)
    log.info("%s by %s", "muted" if on else "unmuted", by)
    broadcast(type="mute", muted=on)
    for cube in list(cubes):
        spawn(cube.send(type="mute", muted=on))
        if on:
            cube.cut_off("mute")
            if cube.vad is not None:
                cube.vad = None
                spawn(cube.send(type="stop_listening"))
            spawn(cube.send(type="stop_audio"))


async def announce_news(text: str, targets: list, checked: bool = False, answer: bool = False,
                        asked: float | None = None) -> tuple:
    """Speak an announcement, less whatever of it the listener has already heard. Returns (what is being
    said, why nothing is), so the caller learns whether it was heard. A plain announcement
    answers no question, so it is checked against everything said in the last half hour.
    answer: it answers a question just asked, so only what was said aloud since that
    question counts against it (the latest request, or `asked` when the caller gives it). It is
    a late answer then: it waits in the late answers (late_worker) rather than going
    out at once, and the same answer handed on through /late as well is said once."""
    if (said := spoken.machine(text)):
        # Machine text is never said, whoever sent it and whatever checked it before.
        log.warning("announcement not said: it holds machine text (%s): %s", said[:80], text[:160])
        return "", (f"refused: rule F, {speech_gate.RULES['F']}: \"{said[:120]}\". Say what happened in plain "
                    f"words and send it again.")
    if answer and (item := late_find(text)) is not None:
        return late_join(item, "/say")
    raw = text
    now = time.time()
    since = (asked or guard.last_request(now) or now - repeats.NEWS_WINDOW) if answer else \
        repeats.since_for(guard, "say", now)
    qid = new_qid()
    text, refused = await precheck(text, since, qid, "say")
    if not text:
        if not refused:
            return "", "empty"
        m = refused[0]["matched"]
        return "", f"repeat: he already heard it at {clock(m.at)}: \"{m.text[:200]}\""
    prog = in_progress()
    # checked=1: the caller already judged it against the rules with the full record of the
    # work, which this judge cannot see.
    verdict = {"verdict": "ok", "rule": "", "why": "checked on the Mac", "by": "hook", "flags": [], "ms": 0} \
        if checked else await speech_gate.check(text, "", [], prog, "announcement")
    gate_log(verdict, text, qid, "say", 0, "", [], prog)
    if verdict["verdict"] == "broken":
        log.warning("announcement not said: it broke the speech rules: %s", text[:160])
        return "", f"refused: rule {verdict['rule']}, {speech_gate.RULES[verdict['rule']]}. {verdict['why']} Reword it and send it again."
    source = "relay" if re.match(r"(Reply from the|The new chat about)", text) else "say"
    if answer:
        if (item := late_find(raw, text)) is not None:
            return late_join(item, "/say")
        late_add(LateItem(qid, text, raw, source, since, "", asked))
        return text, ""
    broadcast(type="announce", id=qid, text=text, source=source)
    if targets:
        reserve(text, qid, source)
    for cube in targets:
        spawn(cube.announce(text, qid, source, since=since))
    return text, ""


showing: dict | None = None    # the canvas up on the screens: {"id", "title", "at", "source"}
canvas_screens: dict = {}      # canvas id -> {machine: "shown" | "held: why"}, as the popups report it


def shown_part(answer: str, qid: str) -> tuple:
    """(what is said, the canvas to show or None). The canvas is cut out of the model's answer
    before the speech gate, the repeat guard or a voice sees a word of it. One too slight to need
    a screen is not shown; one that was the whole answer leaves a short line to say."""
    spoken, visual, problems = canvases.split(answer)
    if problems:
        log.warning("canvas %s: %s", qid, "; ".join(problems)[:300])
    if visual:
        worth, why = canvases.worth_showing(visual)
        if not worth:
            log.info("canvas %s not shown (%s): %s", qid, why, visual["title"][:80])
            spoken = spoken or canvases.plain_text(visual)
            visual = None
    if visual:
        # The detail is on screen, so what is said stays a sentence or two.
        spoken = brevity.enforce(canvases.trim_spoken(spoken)) or "It's on your screen."
    return spoken, visual


def canvas_brief(visual: dict | None) -> str:
    """What the speech gate is told went to the screen with an answer."""
    if not visual:
        return ""
    kinds = sorted({b["type"] for b in visual["blocks"]} - {"text", "heading", "divider"}) or ["text"]
    return f"\"{visual['title'] or 'untitled'}\", with {', '.join(kinds)}"


def show_canvas(payload: dict, qid: str, source: str, question: str = "", said: str = "",
                partial: bool = False) -> None:
    """Put a canvas on the user's screens. Each popup decides which screen the user is at, and the Windows
    one holds it back over a game unless the overlay is on, like everything else it draws.
    partial: still being written; the same id comes again as it grows, and last whole."""
    global showing
    first = not showing or showing["id"] != qid
    showing = {"id": qid, "title": payload["title"], "at": time.time(), "source": source}
    if first:
        canvas_screens[qid] = {}
        for old in list(canvas_screens)[:-20]:
            canvas_screens.pop(old, None)
    broadcast(type="canvas", id=qid, source=source, question=" ".join(question.split())[:300],
              said=canvases.said_line(said)[:600], partial=partial, **payload)
    if first or not partial:
        log.info("canvas %s %s (%s): %s, %s", qid, "filling in" if partial else "up", source, payload["title"][:80],
                 ", ".join(b["type"] for b in payload["blocks"])[:200])
    if not partial:
        speech_log({"kind": "canvas", "at": time.time(), "qid": qid, "source": source, "title": payload["title"],
                    "blocks": [b["type"] for b in payload["blocks"]]})


def watch_canvas(watch: dict, message: str, qid: str, heard: str):
    """Follow an answer's canvas as the model writes it: what comes before it is the spoken part,
    and the canvas goes to the user's screen as it grows, a few times a second, once it holds enough to
    be worth a screen."""
    low = message.lower()
    at = min((i for i in (low.find("<canvas"), low.find("```canvas")) if i >= 0), default=-1)
    if at < 0:
        return
    if watch["text"] is None:
        watch["text"] = message[:at]
        watch["seen"].set()
    now = time.monotonic()
    if now - watch["last"] < 0.4:
        return
    watch["last"] = now
    _, visual, _ = canvases.split(message)
    if not visual or not canvases.worth_showing(visual)[0]:
        return
    sig = json.dumps(visual, sort_keys=True)
    if sig != watch["sig"]:
        watch["sig"], watch["sent"] = sig, True
        show_canvas(visual, qid, "reply", heard, voice_rules(canvases.trim_spoken(watch["text"]), True), partial=True)


def close_canvas(by: str) -> bool:
    """Take the canvas down on every screen: asked by voice, closed it on one screen, or asked again."""
    global showing
    if not showing:
        return False
    log.info("canvas %s down (%s)", showing["id"], by)
    broadcast(type="canvas_close", id=showing["id"], by=by)
    showing = None
    return True


def canvas_reopened(qid: str):
    """A closed canvas brought back from its card: "close that" closes it again."""
    global showing
    if not showing:
        showing = {"id": qid, "title": "", "at": time.time(), "source": "reopened"}
        log.info("canvas %s up again from its card", qid)


def devices_now() -> dict:
    return {"cubes": sorted({c.device for c in cubes if not c.ear}), "ears": sorted({c.device for c in cubes if c.ear}),
            "hw_muted": sorted({c.device for c in cubes if c.hw_muted})}
TASK_MAX_AGE = 5 * 3600    # a reporter that died without saying "end" is dropped after this


def owner_of(pid: int) -> str | None:
    """The question being answered by the Claude process that pid runs under, if any."""
    procs = {c.proc.pid: c for c in pool if c.proc and c.proc.returncode is None}
    for _ in range(40):
        if pid in procs:
            return procs[pid].owner
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat[stat.rindex(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            return None
        if pid <= 1:
            return None
    return None


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat[stat.rindex(")") + 2] != "Z"    # exited, waiting on its parent
    except (OSError, ValueError, IndexError):
        return True


def task(state: str, tid: str, kind: str = "", label: str = "", status: str = "", pid: int = 0):
    """Start, update or end one item of work in the popup's queue."""
    now = time.time()
    for k in [k for k, e in active.items() if now - e["started"] > TASK_MAX_AGE]:
        active.pop(k)
        broadcast(type="task", state="end", id=k)
    if state == "start":
        owner = tid[2:] if tid.startswith("q-") else owner_of(pid) if pid else None
        if owner and not tid.startswith("q-") and "q-" + owner not in active:
            return      # its question has already ended; its work goes with it
        active[tid] = {"type": "task", "state": "start", "id": tid, "kind": kind,
                       "label": " ".join(label.split())[:120], "status": status or "Working", "started": now,
                       "pid": pid, "owner": owner}
        broadcast(**active[tid])
    elif state == "update" and tid in active:
        active[tid]["status"] = status
        broadcast(type="task", state="update", id=tid, status=status)
    elif state == "end" and active.pop(tid, None) is not None:
        broadcast(type="task", state="end", id=tid)


def end_owned(qid: str):
    """A question has ended, however it ended: so has everything it started."""
    for k, e in list(active.items()):
        if k == "q-" + qid or e.get("owner") == qid:
            task("end", k)


def live_ids() -> list:
    """Every card still in progress: an open mic, a question being worked on, an announcement."""
    ids = set()
    for c in cubes:
        if c.vad is not None and getattr(c, "qid", None):
            ids.add(c.qid)
        for t in list(c.turns) + list(c.announcing):
            if getattr(t, "qid", None):
                ids.add(t.qid)
    return sorted(ids | phone_live)


def snapshot() -> dict:
    return {"active": list(active.values()), "live": live_ids(), "playing": sorted(sounding), "devices": devices_now(),
            "chats": chat_list.rows if chat_list else [], "mind": mind.view() if mind else None}


chat_list = None
mind = None


def chats_changed(rows):
    broadcast(type="chats", chats=rows)
    if mind is not None:
        mind.saw_chats(rows)


def start_rhythm():
    """Sunday's own rhythm: what it looks into on its own between exchanges (RhythmService.py)."""
    global mind
    try:
        mind = rhythm.Rhythm(DATA, chats=lambda: chat_list.rows if chat_list else [],
                             jobs=lambda: job_runner.status() if job_runner else [],
                             on_change=lambda view: broadcast(type="mind", mind=view), log=log)
    except Exception:
        log.exception("the rhythm could not start")
        mind = None
        return
    spawn(mind.keep())


def start_chats():
    """Every Claude chat on the Pi, the Mac and the PC, kept fresh and sent to the popups."""
    global chat_list
    try:
        chat_list = chats.Chats(chats.hosts_from_config(mtoa_config),
                                jobs=lambda: job_runner.status() if job_runner else [],
                                on_change=chats_changed, log=log)
    except Exception:
        log.exception("the chat list could not start")
        chat_list = None
        return
    spawn(chat_list.keep())


SYNC_EVERY = env_float("VOICE_SYNC_EVERY", 10)


async def keep_in_sync():
    """Drop items whose reporter died without saying so, and send every popup the
    truth, so nothing it shows can outlive the work behind it."""
    while True:
        await asyncio.sleep(SYNC_EVERY)
        for k, e in list(active.items()):
            if e.get("pid") and not alive(e["pid"]):
                log.info("dropping %s: its process %d is gone", k, e["pid"])
                task("end", k)
        if viewers:
            broadcast(type="sync", **snapshot())


def seed_repeats():
    """After a restart, the repeat guard reads back what was heard and said in the speech log,
    so a restart is never the reason a line heard a minute ago is said again."""
    rows = []
    for p in (SPEECH_LOG.with_name(SPEECH_LOG.name + ".1"), SPEECH_LOG):
        try:
            for raw in p.read_text(errors="ignore").splitlines():
                with contextlib.suppress(ValueError):
                    rows.append(json.loads(raw))
        except OSError:
            continue
    guard.seed([r for r in rows if isinstance(r, dict) and time.time() - r.get("at", 0) < repeats.KEEP_FOR])
    log.info("repeat guard: %d lines said and %d requests read back from the speech log",
             len(guard.lines), len(guard.requests))


def reserve(text: str, qid: str, source: str):
    """An announcement just sent to the speakers counts as said from now, so a second copy
    arriving a second later is refused at once rather than queued behind it. Whatever of it
    never plays is taken back when the speaker finishes (Guard.settle). A late answer is never
    reserved: its second copy joins it in the late answers, and it counts as said only once
    it has played."""
    now = time.time()
    for part in sentences(text):
        guard.said(repeats.Line(speakable(part), now, qid, "",
                                "greeting" if repeats.is_greeting(part) else "content", source))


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


def respond(status: int, body, ctype: str = "application/json", length: bool = False) -> Response:
    """An HTTP response: body as JSON unless it is bytes already."""
    data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
    headers = {"Content-Type": ctype, **({"Content-Length": str(len(data))} if length else {})}
    return Response(status, http.HTTPStatus(status).phrase, Headers(headers), data)


def phone_keyed(request) -> bool:
    """The request carries the phone's key (X-Sunday-Key)."""
    return hmac.compare_digest(request.headers.get("X-Sunday-Key", "").encode(), phone_key().encode())


async def route_say(q: dict) -> Response:
    """/say: an announcement from another service on this machine, said aloud."""
    # Said whole: an announcement answers no question, so nothing cuts it to a yes or no.
    text = voice_rules(q.get("text", "").strip(), True)
    # Said where the owner is (late_targets): the cubes, unless the owner is at a computer or away from
    # home. A cube whose link has just dropped still gets it once it is back.
    targets = late_targets() or [c for c in speakers() if not c.ear or c.away]
    # answer=1: it answers a question just asked. Asking again is never a reason to
    # say less, so only what was said aloud since that question counts against it: since the
    # latest request, or since asked=<epoch seconds> when the caller knows.
    try:
        asked = float(q.get("asked") or 0) or None
    except ValueError:
        asked = None
    said, reason = "", "empty" if not text else ""
    if text:
        # One announcement is one card, spoken once on each speaker however many connections
        # a cube has open while it reconnects, and only the part not already heard. The
        # caller waits for the verdict, so a refusal, a repeat or a drop comes back to it.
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
    if job_runner is None:
        status, body = 503, {"ok": False, "reason": "the job runner is not running"}
    else:
        try:
            got = await job_runner.handle(path, q)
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
        out = await asyncio.wait_for(ask_text(text, timing=q.get("timing") == "1", chat=q.get("chat") == "1"),
                                     85) if text else {"error": "no text"}
    except asyncio.TimeoutError as e:
        log.info("ask: no answer in time to %r", text[:80])
        out = {"error": f"{type(e).__name__}: {e}"[:300]}
    except Exception as e:
        log.exception("ask: no answer to %r", text[:80])
        out = {"error": f"{type(e).__name__}: {e}"[:300]}
    return respond(200, out)


async def route_show(q: dict) -> Response:
    """/show: a canvas on the owner's screen."""
    # From any of the owner's sessions, the way /say speaks: ?spec=<canvas JSON>
    # (CanvasService.py), or ?md=<markdown>&title=.., or ?close=1. It answers with where it landed,
    # so a caller only says "it's on your screen" when a screen actually shows it.
    if q.get("close"):
        return respond(200, {"ok": True, "closed": close_canvas(q.get("by") or "endpoint")})
    if not q.get("spec") and not q.get("md"):
        return respond(200, {"ok": True, "showing": showing})
    try:
        payload = json.loads(q["spec"]) if q.get("spec") else \
            canvases.from_markdown(q["md"], q.get("title") or "", q.get("subtitle") or "")
    except ValueError as e:
        return respond(400, {"ok": False, "reason": f"spec is not JSON: {e}"})
    if isinstance(payload, dict) and q.get("title") and q.get("spec"):
        payload["title"] = q["title"]
    clean, problems = canvases.sanitize(payload)
    if not clean:
        return respond(400, {"ok": False, "reason": "; ".join(problems)})
    qid = new_qid()
    show_canvas(clean, qid, "show")
    want = len(viewers)
    for _ in range(25):
        if len(canvas_screens.get(qid, {})) >= want:
            break
        await asyncio.sleep(0.1)
    screens = dict(canvas_screens.get(qid, {}))
    return respond(200, {"ok": True, "id": qid, "shown": any(v == "shown" for v in screens.values()),
                         "screens": screens, "problems": problems})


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
    elif muted:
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
        spawn(dev.ask_for_voice())
    return respond(200, {"ok": dev is not None, "reason": reason, "device": dev.device if dev else None})


async def route_stop() -> Response:
    """/stop: the same as saying "stop"."""
    # Every speaker goes quiet and nothing pending is said.
    devs = list(cubes)
    if devs:
        await devs[0].stop_everything("stop by endpoint")
    return respond(200, {"ok": bool(devs), "devices": [d.device for d in devs]})


def route_mute(path: str) -> Response:
    """/mute and /unmute."""
    set_muted(path == "/mute", "endpoint")
    return respond(200, {"ok": True, "muted": muted})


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
    wav = await phone_voice(said or (PHONE_NO_ANSWER if heard else ""))
    return respond(200, wav, "audio/wav", length=True)


async def route_phone_text(q: dict) -> Response:
    """/phone/text: /phone's answer as text."""
    # For the car gateway's streaming shortcut, which speaks it a sentence at a time through
    # /speak: the same answer path, gate and conversation as /phone.
    heard = q.get("text", "").strip()
    heard = heard if re.search(r"\w", heard) else ""
    said = await phone_answer(heard, chat=q.get("chat") == "1") if heard else ""
    return respond(200, {"said": said or (PHONE_NO_ANSWER if heard else "")}, length=True)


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


def route_chats() -> Response:
    """/chats: every Claude chat running on the owner's machines, as one list (ChatService.py)."""
    return respond(200, {"ok": chat_list is not None, "chats": chat_list.rows if chat_list else []})


async def route_chats_history() -> Response:
    """/chats/history: every conversation of the last month that is not live, on every machine (ChatService.py)."""
    past = []
    if chat_list is not None:
        try:
            past = await chat_list.history()
        except Exception:
            log.exception("chats: the history could not be read")
    return respond(200, {"ok": chat_list is not None, "chats": chat_list.rows if chat_list else [], "past": past})


async def route_chats_log(q: dict) -> Response:
    """/chats/log: the whole of one conversation."""
    # Read off the machine it is on (ChatService.py).
    msgs = []
    if chat_list is not None:
        try:
            msgs = await chat_list.conversation(q.get("id", ""), q.get("on", ""))
        except Exception:
            log.exception("chats: a conversation could not be read")
    return respond(200, {"ok": chat_list is not None, "log": msgs})


async def route_routines() -> Response:
    """/routines: every routine, on the Core and in Claude."""
    # The Core's crontab and timers, and the ones in Claude (RoutineService.py).
    try:
        body = await asyncio.to_thread(routines.view) if routines else {"ok": False, "core": [], "cloud": []}
    except Exception:
        log.exception("routines: the list could not be read")
        body = {"ok": False, "core": [], "cloud": []}
    return respond(200, body)


async def route_routines_log(q: dict) -> Response:
    """/routines/log: the end of one routine's latest log."""
    # GET /routines/log?id=core:<id>
    lines = await asyncio.to_thread(routines.log_tail, q.get("id", "")[:80]) if routines else None
    return respond(200, {"ok": lines is not None, "lines": lines or []})


async def route_routines_change(path: str, q: dict) -> Response:
    """/routines/chat and /routines/delete: the app changing a routine."""
    # From this machine only (RoutineService.py): the car gateway, with the phone's key, is the way
    # in. GET /routines/chat?id=core:<id>|new[&text=..][&reset=1]
    # answers one chat message about a routine, making the change once it is agreed to,
    # or with no text gives the conversation so far. GET /routines/delete?id=core:<id> removes
    # a crontab routine.
    rid, text = q.get("id", "")[:80], q.get("text", "")
    if routines is None or not re.fullmatch(r"new|core:[A-Za-z0-9_.-]{1,70}", rid):
        return respond(200, {"ok": False, "reason": "That routine can't be changed from the app."})
    try:
        if path == "/routines/delete":
            if rid != "new":
                await asyncio.to_thread(routines.delete_routine, rid[5:])
            routines.chat_reset(rid)
            return respond(200, {"ok": True})
        if q.get("reset") == "1":
            routines.chat_reset(rid)
        if not text.strip():
            return respond(200, {"ok": True, "thread": routines.chat_thread(rid)})
        return respond(200, {"ok": True, **await asyncio.to_thread(routines.chat, rid, text)})
    except routines.Refused as e:
        return respond(200, {"ok": False, "reason": str(e)})
    except Exception:
        log.exception("routines: %s failed", path)
        return respond(200, {"ok": False, "reason": "That didn't work. Try again in a moment."})


def route_mind() -> Response:
    """/mind: what Sunday has been looking into on its own (RhythmService.py)."""
    return respond(200, {"ok": mind is not None, "mind": mind.view() if mind else None})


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
        "muted": muted,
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
    if path == "/show" and local:
        return await route_show(q)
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
    if path == "/phone" and home:
        return await route_phone(q)
    if path == "/phone/text" and local:
        return await route_phone_text(q)
    if path == "/phone/note" and local:
        return route_phone_note(q)
    if path == "/speak" and local:
        return await route_speak(q, qs)
    if path == "/chats" and home:
        return route_chats()
    if path == "/chats/history" and home:
        return await route_chats_history()
    if path == "/chats/log" and home:
        return await route_chats_log(q)
    if path == "/routines" and home:
        return await route_routines()
    if path == "/routines/log" and home:
        return await route_routines_log(q)
    if path in ("/routines/chat", "/routines/delete") and local:
        return await route_routines_change(path, q)
    if path == "/mind" and home:
        return route_mind()
    if path == "/health":
        return route_health()
    return None


async def handler(ws):
    if ws.request.path.startswith("/events"):
        # A popup: it says whether its computer is playing sound, how its overlay stands (Windows),
        # and what was switched or closed there.
        viewers.add(ws)
        try:
            await ws.send(json.dumps({"type": "hello", "cubes": len(cubes), **snapshot(),
                                      "muted": muted, "elevenlabs": eleven.on, "talk": talk_mode.mode,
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
                elif d.get("type") == "react" and mind is not None:
                    mind.react(str(d.get("id") or "")[:40], str(d.get("how") or ""))
                elif d.get("type") == "audio":
                    set_computer_audio(ws, str(d.get("machine", "computer"))[:40], bool(d.get("playing")))
                elif d.get("type") == "overlay":
                    set_overlay_state(ws, d)
                elif d.get("type") == "canvas_closed":
                    # Closed on one screen (Esc, a click, its button): down on the others too.
                    if showing and showing["id"] == d.get("id"):
                        close_canvas(str(d.get("by") or "screen")[:20])
                elif d.get("type") == "canvas_state" and d.get("id") in canvas_screens:
                    if d.get("reopened") and d.get("shown"):
                        canvas_reopened(d["id"])
                    machine = str(d.get("machine") or "computer")[:40]
                    canvas_screens[d["id"]][machine] = "shown" if d.get("shown") else \
                        "held back: " + str(d.get("why") or "")[:80]
                    log.info("canvas %s on %s: %s", d["id"], machine, canvas_screens[d["id"]][machine])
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
    await session.send(type="mute", muted=muted)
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
        start_jobs()
        phone_pickup()
    if chats is not None:
        start_chats()
    if rhythm is not None:
        start_rhythm()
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
