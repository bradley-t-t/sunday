#!/usr/bin/env python3
"""The voice server on the Pi: one websocket per cube or computer ear, popups on /events, HTTP routes
in health(). Message types are handled in the device and popup handlers below."""

import asyncio
import json
import logging
import os

import numpy as np
import websockets
from websockets.asyncio.server import serve
from websockets.protocol import State
import websockets.http11

# A job's task arrives in its request line (/jobs/start), which websockets caps at 8 KB by default.
websockets.http11.MAX_LINE_LENGTH = max(websockets.http11.MAX_LINE_LENGTH, 1 << 18)

from constants.servers.ServerConstants import LOG_FORMAT
from constants.voices.VoiceConfig import (
    HOST, log, MIC_SETTLE, PING_INTERVAL, PING_TIMEOUT, PORT, RATE, spawn, SPEAKER, VOICE, WRITE_LIMIT)
from services.answers.QuickVoiceService import quick_check, responder
from services.barge_ins import BargeInService as bargein
from services.claude_sessions.VoiceSessionService import pool
from services.cubes.CubeSessionService import CubeSession
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import (
    computer_playing, computers, cubes, light_on, overlays, playing_machines, set_computer_audio, set_overlay_state,
    tell_computer_audio, viewers)
from services.devices.MuteService import set_muted
from services.dictations.HouseDictationService import dictate
from services.events.PopupSyncService import keep_in_sync, snapshot, start_chats
from services.jobs.VoiceJobReportService import job_report
from services.jobs.VoiceJobService import start_jobs
from services.modes import TalkModeService as talk
from services.modes.AlwaysDeviceService import always_upkeep, listen_always, set_always
from services.modes.TalkSwitchService import switch_talk, talk_upkeep
from services.outputs.AnnouncementService import seed_repeats
from services.outputs.SpeechOutService import broadcast, late_worker, talk_mode
from services.phones.PhoneKeyService import phone_key
from services.phones.PhonePromiseService import phone_pickup
from services.phones.PhoneVoiceService import warm_phone_lines
from services.pictures.LiveNowService import keep_live
from services.repeats import RepeatGuardService as repeats
from services.routes.HTTPRouteService import health
from services.speakers.WhoseVoiceService import gatekeeper
from services.speech_gates import SpeechGateService as speech_gate
from services.splits.SplitTurnService import splitter
from services.startups.OptionalPartService import _missing, chats, jobs, live
from services.utterances import NonspeechService as nonspeech
from services.voices import ElevenTTSService as eleven_tts
from services.voices.VoiceModelService import synthesize, TTS_RATE, voiceprint
from services.voices.VoiceStreamService import eleven
from utils.environments.EnvironmentUtility import env_int

# State, MIC_SETTLE and nonspeech are read off this module by __tests__/MacWakeReplay.py.

# Every model process (the sessions, the judges, the spares, the jobs) runs niced below the
# server: starting one takes a core for a second or two, and the speaker's words are read first.
CHILD_NICE = env_int("VOICE_CHILD_NICE", 10)
_exec = asyncio.create_subprocess_exec


async def _below(program, *args, **kw):
    if CHILD_NICE and os.path.basename(str(program)) == "claude":
        return await _exec("nice", "-n", str(CHILD_NICE), program, *args, **kw)
    return await _exec(program, *args, **kw)


asyncio.create_subprocess_exec = _below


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
