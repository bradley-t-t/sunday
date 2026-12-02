"""The speech sent to one cube lately, frame by frame and tagged by sentence, so a cube that drops
off and comes back within resume_wait is sent again what it did not get whole."""

import time


class Outbox:
    def __init__(self, resume_wait: float, rate: int):
        self.resume_wait, self.rate = resume_wait, rate    # rate: the s16le audio's, for audio_seconds
        self.keep = resume_wait + 30
        self.frames: list = []   # (time, seq or None, data)
        self.base = 0            # absolute index of frames[0]
        self.floor = 0           # nothing before this is ever sent again (stopped)
        self.ends: dict = {}     # seq -> when it should finish playing

    @property
    def end(self) -> int:
        return self.base + len(self.frames)

    def add(self, seq, data):
        now = time.monotonic()
        self.frames.append((now, seq, data))
        drop = 0
        while drop < len(self.frames) and now - self.frames[drop][0] > self.keep:
            drop += 1
        if drop:
            del self.frames[:drop]
            self.base += drop
            self.ends = {k: v for k, v in self.ends.items() if v > now - self.keep}

    def frame(self, i: int):
        return self.frames[i - self.base][2]

    def forget(self):
        self.floor = self.end

    def seq_at(self, i: int):
        return self.frames[i - self.base][1] if self.base <= i < self.end else None

    def resume_point(self, have, lost_at: float):
        """Where to start sending again: the first frame of the first sentence the cube does not
        hold whole. With no word from the cube, the first sentence that had not finished playing
        when the link dropped."""
        now = time.monotonic()
        for i in range(max(self.base, self.floor), self.end):
            t, seq, _ = self.frames[i - self.base]
            if seq is None or now - t > self.resume_wait:
                continue
            if (seq > have) if have is not None else (self.ends.get(seq, now) > lost_at):
                return i
        return None

    def audio_seconds(self, a: int, b: int) -> float:
        return sum(len(d) for _, _, d in self.frames[max(a, self.base) - self.base:b - self.base]
                   if isinstance(d, bytes)) / (self.rate * 2)
