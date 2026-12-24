"""Dictation: the hold it puts on the wake words, and writing one clip down."""

import asyncio
import contextlib
import json
import time

import websockets
from websockets.http11 import Response
from websockets.protocol import State

from constants.voices.VoiceConfig import log, RATE
from services.devices.CubeRegistryService import cubes
from services.modes import TalkModeService as talk
from services.outputs.SpeechOutService import broadcast
from services.voices.VoiceModelService import transcribe
from utils.responses.HTTPResponseUtility import respond

# Dictation: while someone dictates in a chat, what they say isn't for Sunday, so no wake word, follow-up
# window or open ear starts a listen before this moment. A lease: whoever dictates keeps renewing it, and
# one that dies lets go by itself. A button press still listens.
dictating_until = 0.0
DICTATING_MAX_S = 30         # the furthest ahead one call can hold it
DICTATE_MAX_S = 15           # the longest clip written down at once: a decode can't be interrupted
dictate_turn = asyncio.Lock()    # one clip at a time, so dictation never has two of the shared threads


def dictating() -> bool:
    return time.monotonic() < dictating_until


async def route_dictating(q: dict) -> Response:
    """/dictating?s=20: someone is dictating for the next s seconds; s=0 lets go."""
    global dictating_until
    try:
        s = float(q.get("s", ""))
    except ValueError:
        s = -1.0
    if not s >= 0:
        return respond(400, {"ok": False})
    was = dictating()
    dictating_until = time.monotonic() + min(s, DICTATING_MAX_S) if s else 0.0
    if was != dictating():
        log.info("dictation %s", "over: wakes are answered again" if was else "started: only a button press is answered")
    if s and not was:
        for cube in list(cubes):
            if cube.vad is None or not (cube.idle or cube.followup and not cube.heard_speech):
                continue
            qid = cube.qid
            cube.quiet_ear.drop_idle("someone is dictating")
            if cube.vad is not None:
                await cube.wakes.standdown("someone is dictating")     # a follow-up window nobody has spoken in
            broadcast(type="idle", id=qid)      # no listen follows to take its place on the popups
    return respond(200, {"ok": True})


async def dictate(ws):
    """/dictate: one message of 16 kHz mono s16le, answered {"text"} or {"error"}. The words are
    neither logged nor kept."""
    try:
        pcm = await ws.recv()
    except websockets.ConnectionClosed:
        return
    if not isinstance(pcm, bytes) or not pcm or len(pcm) % 2:
        answer = {"error": "not audio"}
    elif len(pcm) > DICTATE_MAX_S * RATE * 2:
        answer = {"error": "too long"}
    else:
        async with dictate_turn:
            if ws.state is not State.OPEN:
                return              # given up on while it waited its turn
            began = time.monotonic()
            text = await asyncio.get_running_loop().run_in_executor(None, transcribe, talk.pcm_float(pcm), False)
        log.info("dictation: %.1f s written down in %.0f ms", len(pcm) / (RATE * 2), (time.monotonic() - began) * 1000)
        answer = {"text": text}
    with contextlib.suppress(websockets.ConnectionClosed):
        await ws.send(json.dumps(answer))
