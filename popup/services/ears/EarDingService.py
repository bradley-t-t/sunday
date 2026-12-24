"""The ear's listening ding. When it was last played is `dinged_at` here: read and set it through this module."""
import os
import subprocess
import time

import numpy as np

from constants.ears.EarConfig import OUT_RATE
from services.ears.EarLogService import log


def chime_pcm() -> bytes:
    t = np.arange(int(OUT_RATE * 0.07)) / OUT_RATE
    parts = []
    for f in (660, 990):
        env = np.sin(np.pi * np.arange(len(t)) / len(t))
        parts.append(0.18 * env * np.sin(2 * np.pi * f * t))
    return (np.concatenate(parts) * 32767).astype("<i2").tobytes()


DING = os.path.expanduser("~/Library/Application Support/Sunday/ding.wav")
dinged_at = 0.0


def ding():
    """The listening ding, played with afplay: through the voice-processing output it is too
    quiet to hear. The computer-audio meter hears it (DING_HOLD_S)."""
    global dinged_at
    dinged_at = time.monotonic()
    try:
        if not os.path.exists(DING):
            import wave
            pcm = np.frombuffer(chime_pcm(), "<i2").astype(np.float32) * (0.45 / 0.18)
            os.makedirs(os.path.dirname(DING), exist_ok=True)
            with wave.open(DING, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(OUT_RATE)
                w.writeframes(np.clip(pcm, -32768, 32767).astype("<i2").tobytes())
        subprocess.Popen(["afplay", DING], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log("ding failed:", e)
