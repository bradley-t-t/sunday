"""How much of the cube's own voice the mics still hear, before and after the echo canceller."""
from collections import deque

import numpy as np

from services.audio.CubeAudioService import log

ECHO_FRAMES = 800           # 8 s of the canceller's residual while playing
WAKE_FRAMES = 100           # the wake word's own second


class EchoMeter:
    def __init__(self):
        self.echo_stats = [0, 0.0, 0.0, 0.0]
        self.residual = deque(maxlen=ECHO_FRAMES)    # (playing, residual dB, mic dB) per 10 ms

    def measure(self, mic, ref, clean):
        """While the speaker plays, track how much of it the mics hear before and
        after cancellation, and log the echo return loss enhancement afterwards."""
        r = float(np.square(ref.astype(np.float32)).mean())
        if r > 1e4:
            st = self.echo_stats
            st[0] += 1
            st[1] += r
            st[2] += float(np.square(mic.astype(np.float32) - mic.mean()).mean())
            st[3] += float(np.square(np.frombuffer(clean, "<i2").astype(np.float32)).mean())
        elif self.echo_stats[0] > 50:
            n, r, m, c = self.echo_stats
            log(f"played {n / 100:.1f}s: ref {10 * np.log10(r / n):.0f} dB, mic {10 * np.log10(m / n + 1):.0f} dB, "
                f"after AEC {10 * np.log10(c / n + 1):.0f} dB, ERLE {10 * np.log10((m + 1) / (c + 1)):.1f} dB")
            self.echo_stats = [0, 0.0, 0.0, 0.0]
        elif self.echo_stats[0]:
            self.echo_stats = [0, 0.0, 0.0, 0.0]

    def echo_report(self) -> dict:
        """At a wake: was it playing, and how far above its own voice's usual residual was the
        cancelled mic during the wake word. Its own voice coming through is at about 0 dB."""
        rows = list(self.residual)
        wake, before = rows[-WAKE_FRAMES:], rows[:-WAKE_FRAMES]

        def power_db(xs):
            return float(10 * np.log10(np.mean([10 ** (c / 10) for c in xs]))) if xs else None

        playing = sum(1 for p, _, _ in wake if p) > len(wake) // 2
        out = {"playing": playing, "mic_db": round(power_db([m for _, _, m in wake]) or 0.0, 1),
               "residual_db": round(power_db([c for _, c, _ in wake]) or 0.0, 1)}
        base = [c for p, c, _ in before if p]
        if playing and len(base) >= 2 * WAKE_FRAMES:
            # Its own voice's residual, one second at a time; the loud end of it is the bar.
            seconds = [power_db(base[i:i + WAKE_FRAMES]) for i in range(0, len(base) - WAKE_FRAMES + 1, 25)]
            out["excess_db"] = round(out["residual_db"] - float(np.percentile(seconds, 90)), 1)
        return out
