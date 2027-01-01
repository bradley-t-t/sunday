"""Who holds the conversation: switching the talk mode, its status, and closing an idle talk brain."""

import asyncio
import time

from constants.voices.VoiceConfig import log
from services.modes import TalkModeService as talk
from services.outputs.SpeechOutService import broadcast, talk_brains, talk_mode

convo = talk.Conversation(log)


async def talk_upkeep():
    """A talk brain's session lasts as long as the conversation: closed once nothing has gone
    through it for TALK_IDLE, or when the mode moves off it."""
    # The mode's brain is checked at the start, so the first question never waits to learn it can't be had.
    talk_status()
    while True:
        await asyncio.sleep(30)
        for name, brain in talk_brains.items():
            if brain.is_open() and (name != talk_mode.mode or
                                    not brain.lock.locked() and time.time() - brain.last_used > talk.TALK_IDLE):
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
