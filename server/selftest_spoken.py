"""The spoken stopwatch: real wakes of his, replayed through a Mac ear's session the way the Mac
sends them, timed from his last word to the first sound sent back. Where selftest_latency.py
times the answer path from the text, this times all of it: the end of his turn being read, the
transcript, whose voice it was, the words being judged as said to Sunday, the answer, and the
voice.

Both clips ask something code answers on its own (the time, a square root), so no model writes
the answer and it is the listening and the voice that are measured. The directed judge runs
warm, as it does in the server. Nothing is played: the session's speaker is this script.

    VOICE_DATA=$(mktemp -d) venv/bin/python selftest_spoken.py [--max 1.5]

Exit 0 when every clip was answered, and its first sound came within --max seconds of his last
word (default 2.5).
"""
import argparse
import asyncio
import contextlib
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voice_server as V  # noqa: E402
import selftest_fakes as fakes  # noqa: E402

CASES = [("sunday-what-time.wav", 0.69, -16.4), ("sunday-square-root.wav", 0.605, -15.8),
         ("yeah-sunday-what-time.wav", 0.641, -33.4)]


def last_voiced(audio: np.ndarray) -> float:
    """Seconds into `audio` where his last word ends: the last 20 ms frame within 25 dB of the
    loudest."""
    step = int(0.02 * V.RATE)
    frames = [audio[i:i + step] for i in range(0, len(audio) - step, step)]
    rms = np.array([float(np.sqrt(np.mean(f ** 2))) + 1e-9 for f in frames])
    loud = np.nonzero(20 * np.log10(rms / rms.max()) > -25)[0]
    return (loud[-1] + 1) * 0.02 if len(loud) else 0.0


class TimedMac(fakes.FakeMac):
    """FakeMac, with when the first sound came back."""

    def __init__(self, audio: np.ndarray, prob: float, level: float):
        super().__init__(audio, prob, level)
        self.heard_end = None    # when the server put his last word (its end of turn check)
        self.last_word_s = last_voiced(self.after)
        self.first_sound = None

    async def send(self, m):
        await super().send(m)
        if not isinstance(m, str) or self.sent[-1] == "speak_start":
            if self.t0 is not None and self.first_sound is None:
                self.first_sound = time.monotonic()
                self.heard_end = getattr(self.session, "t_last_word", None)

    def done(self) -> bool:
        return self.first_sound is not None or super().done()


async def replay(name: str, prob: float, level: float) -> dict:
    ws, run = await fakes.replay(TimedMac, name, prob, level, poll=0.1)
    session = ws.session
    await asyncio.sleep(0.5)
    ws.inbox.put_nowait(None)
    with contextlib.suppress(Exception):
        await asyncio.wait_for(run, 20)
    V.cubes.discard(session)
    # His last word: the end of the loudest stretch of the clip as it was streamed, or where the
    # server put it, whichever is earlier (a quiet tail can read as voiced, or as silence).
    marks = [t for t in (ws.t0 + ws.last_word_s if ws.t0 is not None else None, ws.heard_end) if t]
    last = min(marks) if marks else None
    return {"clip": name, "first_sound_s": None if ws.first_sound is None or last is None
            else round(ws.first_sound - last, 2), "why": getattr(session, "end_why", ""),
            "server_s": None if ws.first_sound is None or not ws.heard_end else round(ws.first_sound - ws.heard_end, 2)}


async def main(limit: float) -> int:
    await V.gatekeeper.start()
    await asyncio.sleep(4)          # the directed judge's process, ready as the server keeps it
    bad = 0
    for name, prob, level in CASES:
        got = await replay(name, prob, level)
        ok = got["first_sound_s"] is not None and got["first_sound_s"] <= limit
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: first sound {got['first_sound_s']} s after his last word "
              f"({got['server_s']} s by the server's own mark; end of turn: {got['why']})")
    print("FAILURES:", bad)
    return bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=float, default=2.5)
    sys.exit(asyncio.run(main(ap.parse_args().max)))
