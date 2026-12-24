"""Answers from code alone, and the timers they set."""

import asyncio
import time

from constants.voices.VoiceConfig import DATA, log, spawn
from services.outputs.SpeechOutService import late_add, LateItem, new_qid
from services.speakers.WhoseVoiceService import turns_since
from services.startups.OptionalPartService import instant

by_code: set = set()     # questions answered without Claude (the truck, the limit line): the gate has no judge for them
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
    """An answer from code alone (InstantAnswerService.py), or "". It comes from the clock or a fresh
    source, so it needs no judge (by_code)."""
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
