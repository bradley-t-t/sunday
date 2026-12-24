"""What the ear plays: the brain's reply, when it will have been heard, and its volume while the speaker talks over it."""
import asyncio
import time

from constants.ears.EarConfig import DUCK_LIMIT_S, DUCK_VOLUME, OUT_RATE
from services.ears.EarLogService import log


class Speaker:
    def __init__(self):
        self.speaking = False          # the brain is sending a reply
        self.playing_until = 0.0       # when what has been sent to the speaker should have played
        self.self_trigger_until = 0.0  # its own "Sunday" or "stop" is audible until then
        self.tag = False
        self.ducked = False
        self.duck_since = 0.0
        self.audio = None
        self.reply_bytes = 0           # reply audio handed to the speaker since it last went quiet

    def talking(self) -> bool:
        return self.speaking or time.monotonic() < self.playing_until

    def reply_played(self, stopped: bool):
        # The proof a reply was heard here: the helper says when what it was given has played.
        if self.reply_bytes:
            log(f"reply {'stopped after' if stopped else 'played:'} {self.reply_bytes / (OUT_RATE * 2):.1f} s")
        self.reply_bytes = 0

    def duck(self, on: bool, why: str):
        if on != self.ducked:
            log(("ducked: " if on else "full volume: ") + why)
        self.ducked = on
        if on:
            self.duck_since = time.monotonic()
        if self.audio:
            self.audio.volume(DUCK_VOLUME if on else 1.0)

    async def duck_watchdog(self, is_listening):
        """Never stay ducked once nothing is playing, or once the brain has gone quiet."""
        while True:
            await asyncio.sleep(0.5)
            if not self.ducked:
                continue
            if is_listening():
                self.duck_since = time.monotonic()
            elif not self.talking():
                self.duck(False, "nothing playing")
            elif time.monotonic() - self.duck_since > DUCK_LIMIT_S:
                self.duck(False, "no decision from the brain")

    def queue_reply(self, pcm: bytes):
        self.audio.play(pcm)
        self.reply_bytes += len(pcm)
        start = max(time.monotonic(), self.playing_until)
        self.playing_until = start + len(pcm) / (OUT_RATE * 2)
        if self.tag:
            # Its own "Sunday" is cancelled by voice processing, but not perfectly: keep a margin.
            self.self_trigger_until = self.playing_until + 0.9
