"""Sunday's voice as a stream: ElevenLabs while it is on, the local voice otherwise, and the first sentence made ahead."""

import asyncio
import time

from constants.voices.VoiceConfig import DATA, log, OUT_RATE
from services.outputs.SpeechOutService import broadcast
from services.voices import ElevenTTSService as eleven_tts
from services.voices.VoiceModelService import synthesize
from utils.replies.SpokenReplyUtility import speakable, take_speakable, voice_rules
from utils.pronunciations import PronunciationUtility as pronounce
from utils.spoken_forms import SpokenFormUtility as spoken
from utils.spoken_forms.SpokenFormUtility import brief

ElevenFail = eleven_tts.ElevenFail
eleven = eleven_tts.ElevenLabs(DATA / "voice_mode.json", OUT_RATE, lambda on: broadcast(type="voice", elevenlabs=on))
kokoro = {"busy": 0}     # clauses the local voice is making right now


async def tts_stream(text: str, sentence: str | None = None, at: int = 0, before: str = ""):
    """One clause as 48 kHz chunks: ElevenLabs while on (retried once), else the local voice. A fallback is
    only logged, never spoken about. `before` is the sentence said just ahead, for ElevenLabs."""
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
    """Start ElevenLabs audio for a sentence before the gate clears it, so it plays the moment it
    passes. A refused sentence is dropped unheard."""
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
