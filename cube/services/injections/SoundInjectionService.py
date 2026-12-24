"""Test sounds for end-to-end checks, put in the mic's place or mixed into it."""
import asyncio
import os
import time
from collections import deque
from pathlib import Path

import numpy as np

from services.audio.CubeAudioService import FRAME, RATE, log

# Test commands for end-to-end checks: wake <file>, hear <file> [gain_db], probe <file> [gain_db],
# watch <seconds>. Files are 16 kHz mono s16le and replace or mix into the mic.
INJECT_FIFO = "/tmp/sunday-inject"


class SoundInjection:
    def __init__(self):
        self.injected = deque()          # 10 ms frames sent in place of the mic, for a test
        self.mixin = deque()             # 10 ms frames mixed into the mic, for a test
        self.inject_ended = 0.0
        self.probe = None                # what the wake word made of a test's sound
        self.watch_until = 0.0           # for a test: log the feeds' levels and the gain this long
        self.watch_n = 0

    def since_injection(self) -> str:
        """For a test: how long after injected speech ended something happened."""
        if self.mixin:
            return f", {len(self.mixin) * 10} ms before the injected speech ended"
        ago = time.monotonic() - self.inject_ended
        return f", {ago * 1000:.0f} ms after the injected speech ended" if ago < 10 else ""

    async def inject(self, wakes, listener):
        if not os.path.exists(INJECT_FIFO):
            os.mkfifo(INJECT_FIFO)
        while True:
            line = (await asyncio.to_thread(lambda: open(INJECT_FIFO).readline())).split()
            if len(line) in (2, 3) and line[0] in ("hear", "probe"):
                try:
                    pcm = Path(line[1]).read_bytes()
                    gain = 10 ** (float(line[2]) / 20) if len(line) == 3 else 1.0
                except (OSError, ValueError) as e:
                    log("inject:", e)
                    continue
                a = np.frombuffer(pcm[: len(pcm) // 2 * 2], "<i2").astype(np.float32) * gain
                a = np.clip(a, -32768, 32767).astype("<i2").tobytes()
                self.probe = {"until": time.monotonic() + len(a) / (RATE * 2) + 1.0, "peak": 0.0, "fired": False,
                              "feeds": set(), "db": -120.0, "dry": line[0] == "probe"}
                self.mixin.clear()
                self.mixin.extend(a[i:i + FRAME * 2] for i in range(0, len(a) - FRAME * 2 + 1, FRAME * 2))
                log(f"injected {len(a) / (RATE * 2):.2f}s of sound into the mic, no wake word"
                    + (", as a dry probe" if line[0] == "probe" else ""))
                continue
            if len(line) == 2 and line[0] == "watch":
                # For a test: the gain and both feeds' levels every 100 ms for this many seconds.
                self.watch_until = time.monotonic() + float(line[1])
                continue
            if len(line) == 2 and line[0] == "wake":
                try:
                    pcm = Path(line[1]).read_bytes() + b"\0" * RATE * 2 * 3
                except OSError as e:
                    log("inject:", e)
                    continue
                self.injected.clear()
                self.injected.extend(pcm[i:i + FRAME * 2] for i in range(0, len(pcm) - FRAME * 2 + 1, FRAME * 2))
                wakes.wake_prob, wakes.wake_level = 1.0, -30.0
                wakes.wake_pcm, wakes.wake_echo = b"", None   # the file is all of it: checked like a heard wake
                log(f"injected wake with {len(pcm) / (RATE * 2):.1f}s of audio")
                listener.start_listening(chime_up=True, chime_now=True, by_word=True)
