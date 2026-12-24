"""Turning its own speech down while the speaker talks over it, and back up."""
import asyncio
import time

from services.audio.CubeAudioService import log

DUCK_LIMIT_S = 45           # ducked with no word from the brain this long after the speaker stopped: full volume again


class Ducking:
    def __init__(self, cfg, state, speaker):
        self.cfg = cfg
        self.state = state
        self.speaker = speaker
        self.duck_since = 0.0

    def duck(self, why: str):
        if not self.speaker.ducked():
            log(f"ducked: {why}, {self.speaker.queued_s():.1f}s queued")
        self.speaker.duck(True, self.cfg["duck_volume"])
        self.duck_since = time.monotonic()

    def unduck(self, why: str):
        if self.speaker.ducked():
            log(f"full volume: {why}, {self.speaker.queued_s():.1f}s queued")
        self.speaker.duck(False, 1.0)

    async def duck_watchdog(self):
        """Never stay ducked once nothing is playing, or once the brain has gone quiet."""
        while True:
            await asyncio.sleep(0.5)
            if not self.speaker.ducked():
                continue
            if self.state.listening:
                self.duck_since = time.monotonic()
            elif not (self.state.speaking or self.speaker.busy()):
                self.unduck("nothing playing")
            elif time.monotonic() - self.duck_since > DUCK_LIMIT_S:
                self.unduck("no decision from the brain")
