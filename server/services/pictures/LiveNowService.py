"""The live picture put in front of a question, and the loop that keeps it fresh."""

import asyncio
import time

from constants.voices.VoiceConfig import AT_COMPUTER, DATA, log
from services.devices.CubeRegistryService import playing_machines
from services.outputs.SpeechOutService import he_is_away, open_ears
from services.startups.OptionalPartService import live

LIVE_ENTRY = "Bash: ~/voice-assistant/services/pictures/LivePictureService.py now"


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
    """The question with the live picture in front, plus that picture as a lookup for the speech gate,
    since each part was read at its source and says when."""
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
