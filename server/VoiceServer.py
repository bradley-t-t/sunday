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
    ASK_LIMIT, DATA, HOST, last_turn, log, MIC_SETTLE, MODEL, PING_INTERVAL, PING_TIMEOUT, PORT, RATE, spawn, SPEAKER,
    started_at, VOICE, WRITE_LIMIT)
from services.answers.AskService import ask_text
from services.answers.QuickVoiceService import quick_check, responder
from services.barge_ins import BargeInService as bargein
from services.claude_sessions.VoiceSessionService import pool
from services.cubes.CubeSessionService import CubeSession
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import (
    computer_playing, computers, cubes, home_cubes, light_on, overlays, playing_machines, set_computer_audio,
    set_overlay_state, speakers, tell_computer_audio, viewers)
from services.devices.MuteService import set_muted
from services.dictations.HouseDictationService import dictate, route_dictating
from services.events.PopupSyncService import keep_in_sync, snapshot, start_chats
from services.events.TaskService import task
from services.follow_ups.LateAnswerService import tell_late
from services.jobs import VoiceJobService as voice_jobs
from services.jobs.VoiceJobReportService import job_report
from services.jobs.VoiceJobService import start_jobs
from services.modes import TalkModeService as talk
from services.modes.AlwaysDeviceService import always_status, always_upkeep, listen_always, set_always
from services.modes.TalkSwitchService import switch_talk, talk_status, talk_upkeep
from services.outputs.AnnouncementService import announce_news, seed_repeats
from services.outputs.SpeechOutService import active, broadcast, late_items, late_targets, late_worker, talk_mode
from services.phones.PhoneAnswerService import phone_answer, phone_noted
from services.phones.PhoneKeyService import phone_key, phone_keyed
from services.phones.PhonePromiseService import phone_pickup
from services.phones.PhoneVoiceService import PHONE_NO_ANSWER, phone_rate, phone_voice, warm_phone_lines
from services.pictures.LiveNowService import keep_live
from services.repeats import RepeatGuardService as repeats
from services.speakers.WhoseVoiceService import gatekeeper, speaker_last
from services.speech_gates import SpeechGateService as speech_gate
from services.splits.SplitTurnService import splitter
from services.startups.OptionalPartService import _missing, chats, jobs, live, routines
from services.utterances import NonspeechService as nonspeech
from services.voices import ElevenTTSService as eleven_tts
from services.voices.VoiceModelService import synthesize, TTS_RATE, voice_rules, voiceprint
from services.voices.VoiceStreamService import eleven
from services.waits.WaitGivenService import wait_landed
from utils.environments.EnvironmentUtility import env_int
from utils.files.FileUtility import write_json
from utils.responses.HTTPResponseUtility import respond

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
