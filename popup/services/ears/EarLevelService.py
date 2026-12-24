"""How loud the ear's microphone and its room are, and the microphone turned up or down to suit."""
from collections import deque

import numpy as np

from constants.ears.EarConfig import PLAIN_CEILING, PLAIN_GAIN, PLAIN_RELEASE, WAKE_ROOM_DB


class MicLevel:
    def __init__(self):
        self.levels = deque(maxlen=100)    # dBFS of the last second, 10 ms per entry
        self.floor = -60.0
        self.plain_gain = PLAIN_GAIN
        self.room = None               # the plain microphone's room level, dBFS, for the wake word

    def turn_up(self, pcm: bytes) -> bytes:
        """The plain microphone, turned up by PLAIN_GAIN, and down at once for anything loud."""
        x = np.frombuffer(pcm, "<i2").astype(np.float32)
        peak = float(np.abs(x).max()) / 32768 if len(x) else 0.0
        want = min(PLAIN_GAIN, PLAIN_CEILING / peak) if peak > 0 else PLAIN_GAIN
        self.plain_gain = want if want < self.plain_gain else min(want, self.plain_gain * PLAIN_RELEASE)
        return np.clip(x * self.plain_gain, -32768, 32767).astype("<i2").tobytes()

    def for_wake(self, pcm: bytes) -> bytes:
        """The plain microphone as the wake word hears it: turned down so the room sits at
        WAKE_ROOM_DB. The room is a slow floor over 10 ms pieces: falls fast, rises slowly."""
        x = np.frombuffer(pcm, "<i2").astype(np.float32)
        out = np.empty_like(x)
        for i in range(0, len(x), 160):
            c = x[i:i + 160]
            db = max(-100.0, 10 * np.log10(float(np.square(c).mean()) / (32768 ** 2) + 1e-12))
            self.room = db if self.room is None or db < self.room else self.room + 0.002 * (db - self.room)
            out[i:i + 160] = c * 10 ** (min(0.0, max(-40.0, WAKE_ROOM_DB - self.room)) / 20)
        return np.clip(out, -32768, 32767).astype("<i2").tobytes()

    def measure(self, pcm: bytes):
        x = np.frombuffer(pcm, "<i2").astype(np.float32)
        if len(x):
            db = 10 * np.log10(float(np.square(x).mean()) / (32768 ** 2) + 1e-12)
            self.levels.append(db)
            # A slow noise floor: falls fast, rises slowly.
            self.floor = db if db < self.floor else self.floor + 0.002 * (db - self.floor)
