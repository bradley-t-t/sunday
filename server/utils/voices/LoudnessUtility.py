"""How loud a stretch of sound is, and how much silence it ends on."""

import numpy as np
from constants.voices.VoiceConfig import OUT_RATE

QUIET = 10 ** (-50 / 20) * 32768      # under -50 dBFS is silence


def quiet_tail(pcm: bytes, tail: float) -> float:
    """Seconds of silence at the end of a clip so far, given this chunk and the silence before it."""
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    step = OUT_RATE // 100
    n = len(x) // step
    if n:
        level = np.sqrt((x[:n * step].reshape(n, step) ** 2).mean(axis=1))
        loud = np.flatnonzero(level > QUIET)
        if len(loud):
            return (len(x) - (loud[-1] + 1) * step) / OUT_RATE
    return tail + len(x) / OUT_RATE


ENVELOPE_STEP = 0.05                  # seconds of sound each value stands for


def loudness(x: np.ndarray, quiet: float, loud: float) -> float:
    """How loud samples (-1 to 1) are: 0 at `quiet` dBFS or under, 1 at `loud` or over."""
    db = 10 * float(np.log10(np.square(x).mean() + 1e-12))
    return round(min(max((db - quiet) / (loud - quiet), 0.0), 1.0), 3)


def envelope(pcm: bytes) -> list:
    """How loud each ENVELOPE_STEP of speech (OUT_RATE s16le) is, 0 to 1."""
    x = np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
    step = int(OUT_RATE * ENVELOPE_STEP)
    return [loudness(x[i:i + step], -45, -12) for i in range(0, len(x), step)]
