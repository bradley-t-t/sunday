"""What the phone plays: a line as a WAV, with the short ones kept ready."""

import asyncio
import io
import re
import time
import wave
from collections import OrderedDict

import soxr

from constants.voices.VoiceConfig import log, OUT_RATE
from services.modes import TalkModeService as talk
from services.voices import ElevenTTSService as eleven_tts
from services.voices.VoiceModelService import synthesize
from utils.replies.SpokenReplyUtility import voice_rules
from services.voices.VoiceStreamService import eleven, ElevenFail
from services.waits import WaitLineService as waits
from utils.pronunciations import PronunciationUtility as pronounce

PHONE_NO_ANSWER = "Sorry, I couldn't get you an answer just now."
# The rates a phone WAV may be asked for. Both voices are made at 24 kHz, so 24 kHz loses
# nothing and is half the 48 kHz file the phone has to download (the streaming shortcut's pieces).
PHONE_RATES = (16000, 24000, OUT_RATE)


phone_voices: "OrderedDict[tuple, bytes]" = OrderedDict()   # (text, rate) -> its WAV in the ElevenLabs voice
PHONE_VOICES_KEPT = 96
PHONE_VOICE_KEPT_CHARS = 240     # only short lines are kept: the ones said again and again


async def phone_voice(text: str, rate: int = OUT_RATE) -> bytes:
    """text as one WAV (48 kHz unless `rate` is lower), in ElevenLabs whatever the house mode, local voice
    as fallback. Short lines are cached; empty text is 0.1 s of silence."""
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


# The phone's wait lines, made ahead: per sentence at 24 kHz for the streaming shortcut and the app,
# and whole at 48 kHz for the plain shortcut.
PHONE_LINES = (*dict.fromkeys(x for lines in waits.SAYS.values() for x in lines), PHONE_NO_ANSWER,
               "Not yet, I'm still on it.")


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
