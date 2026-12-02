"""The cube's audio and its line to the brain, for sunday_cube.py (both are copied to /data/sunday by
deploy/deploy-cube.sh): the echo canceller, what its own speaker sounds like in the room, the
speaker, and a minimal websocket client.
"""

import asyncio
import base64
import ctypes
import json
import os
import struct
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

HOME = Path(os.environ.get("SUNDAY_HOME", "/data/sunday"))
RATE = 16000
FRAME = 160                 # 10 ms at 16 kHz, the unit everything below works in
OUT_RATE = 48000
OUT_FRAME = 480             # 10 ms at 48 kHz
# The jitter buffer. Speech from the brain starts once this much is queued or its whole
# sentence is in. Run dry mid-sentence (the network fell behind) and it goes quiet and waits
# for more before going on, longer each time in one reply, rather than playing the scraps
# that arrive as they come, which is what sounds robotic.
PREBUFFER_S = 0.3
REBUFFER_S = 0.8
REBUFFER_MAX_S = 4.0
# Its speaker is heard in the room from the first 10 ms its loopback carries sound until the
# room has gone back to its own level after the last: the echo tail, timed at the end of every
# stretch of playback as how long the mic takes to fall to within ROOM_DB of the room's quiet
# level. The tail used is the 90th percentile of the last 20 measured, or ROOM_TAIL_S (that
# percentile on this cube) until there are 3 of them.
ROOM_TAIL_S = 0.16
ROOM_DB = 3.0


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- SpeexDSP

class EchoCanceller:
    SET_ECHO_STATE = 24
    SET_DENOISE = 0
    SET_AGC = 2
    SET_AGC_LEVEL = 6
    SET_NOISE_SUPPRESS = 18
    SET_ECHO_SUPPRESS = 20
    SET_ECHO_SUPPRESS_ACTIVE = 22
    ECHO_SET_SAMPLING_RATE = 24

    def __init__(self, tail_ms: int):
        lib = ctypes.CDLL(str(HOME / "lib" / "libspeexdsp.so.1"))
        lib.speex_echo_state_init.restype = ctypes.c_void_p
        lib.speex_preprocess_state_init.restype = ctypes.c_void_p
        lib.speex_echo_cancellation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.speex_preprocess_run.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.speex_preprocess_ctl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        lib.speex_echo_ctl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        self.lib = lib
        self.echo = lib.speex_echo_state_init(FRAME, RATE * tail_ms // 1000)
        rate = ctypes.c_int(RATE)
        lib.speex_echo_ctl(self.echo, self.ECHO_SET_SAMPLING_RATE, ctypes.byref(rate))
        self.pre = lib.speex_preprocess_state_init(FRAME, RATE)
        self._ctl(self.SET_ECHO_STATE, ctypes.c_void_p(self.echo), raw=True)
        self._ctl(self.SET_DENOISE, ctypes.c_int(1))
        self._ctl(self.SET_NOISE_SUPPRESS, ctypes.c_int(-20))
        self._ctl(self.SET_ECHO_SUPPRESS, ctypes.c_int(-45))
        self._ctl(self.SET_ECHO_SUPPRESS_ACTIVE, ctypes.c_int(-20))
        self._ctl(self.SET_AGC, ctypes.c_int(1))
        self._ctl(self.SET_AGC_LEVEL, ctypes.c_float(12000.0))
        self.out = ctypes.create_string_buffer(FRAME * 2)

    def _ctl(self, req, val, raw=False):
        self.lib.speex_preprocess_ctl(self.pre, req, val if raw else ctypes.byref(val))

    def agc_gain_db(self) -> int:
        """The preprocessor's automatic gain now, in dB (SPEEX_PREPROCESS_GET_AGC_GAIN)."""
        v = ctypes.c_int32(0)
        self._ctl(35, v)
        return v.value

    def process(self, mic: bytes, ref: bytes) -> tuple[bytes, bytes]:
        """Return (echo-cancelled, echo-cancelled plus denoise and gain). The
        first is what speech recognition gets; the gated second suits the wake word."""
        self.lib.speex_echo_cancellation(self.echo, mic, ref, self.out)
        cancelled = self.out.raw
        self.lib.speex_preprocess_run(self.pre, self.out)
        return cancelled, self.out.raw


class Sound:
    """Whether its own speaker can be heard in the room: from the loopback of what the speaker
    actually plays, not from what was sent or queued, until the measured echo tail after it."""

    def __init__(self):
        self.on = False
        self.last_ref = -1e9          # the last 10 ms the loopback carried sound
        self.was_ref = False
        self.quiet = deque(maxlen=300)   # mic dB of the last 3 s with nothing of its own audible
        self.tails = deque(maxlen=20)
        self.timing = None            # [the speaker's last sound, the room's quiet level, quiet frames]
        self.measured = None          # the tail just timed, for the log

    def tail(self) -> float:
        if len(self.tails) < 3:
            return ROOM_TAIL_S
        return float(np.percentile(self.tails, 90))

    def update(self, now: float, ref_on: bool, mic_db: float | None) -> bool:
        """mic_db None: the mic is muted and hears nothing of the room to measure by."""
        if ref_on or mic_db is None:
            self.last_ref = now if ref_on else self.last_ref
            self.timing = None
        elif self.was_ref and len(self.quiet) >= 50:
            self.timing = [self.last_ref, float(np.percentile(self.quiet, 20)), 0]
        self.was_ref = ref_on
        t = self.timing
        if t is not None:
            t[2] = t[2] + 1 if mic_db <= t[1] + ROOM_DB else 0
            if t[2] >= 3:
                # Three 10 ms frames in a row at the room's own level: the tail ended at the first.
                self.measured = max(0.0, now - 0.02 - t[0])
                self.tails.append(self.measured)
                self.timing = None
            elif now - t[0] > 1.5:
                self.timing = None    # the room never went quiet (he was talking): no measurement
        # Only the measured tail, never the room's level now: him talking right after it stops
        # is the room staying loud too.
        self.on = now - self.last_ref < self.tail()
        if not self.on and self.timing is None and mic_db is not None:
            self.quiet.append(mic_db)
        return self.on


# ---------------------------------------------------------------- speaker

class Speaker:
    """Keeps hw:0,1 running continuously, writing silence when there is nothing
    to say, so the echo reference never stops and playback starts instantly."""

    def __init__(self):
        self.queue = deque()          # (10 ms frame, says_a_trigger_word, sentence seq or None)
        self.partial = bytearray()
        self.partial_seq = None
        self.complete = set()         # sentences whose audio has all arrived
        self.have = None              # the last sentence held whole, for a resume after a dropped link
        self.boot = None              # which run of the brain the sentence numbers belong to
        self.hold = True              # the jitter buffer is filling: play nothing from the queue yet
        self.need = PREBUFFER_S
        self.rebuffer = REBUFFER_S
        self.dry_at = 0.0
        self.clause_open = False      # a clause's audio is still streaming in
        self.tag = False              # the sentence being queued contains a trigger word
        self.self_trigger_until = 0.0 # its own trigger word is audible until this time
        self.lock = threading.Lock()
        self.volume = 0.7
        self.playing = False
        self.drained = threading.Event()
        self.gain = 1.0               # ducking, applied as it plays so it reaches what is already queued
        self.duck_target = 1.0
        self.overlay = bytearray()    # a chime mixed over speech instead of queued behind it
        self.play_started = 0.0
        self.proc = subprocess.Popen(
            ["aplay", "-q", "-D", "hw:0,1", "-t", "raw", "-f", "S16_LE", "-r", str(OUT_RATE), "-c", "2",
             "--buffer-time=240000", "--period-time=20000"],
            stdin=subprocess.PIPE, bufsize=0,
        )
        self.silence = b"\0" * OUT_FRAME * 4
        threading.Thread(target=self._run, daemon=True).start()

    def stereo(self, pcm_mono_48k: bytes) -> bytes:
        """Mono audio at the set volume, on both channels."""
        a = np.frombuffer(pcm_mono_48k, dtype="<i2").astype(np.float32) * self.volume
        return np.repeat(np.clip(a, -32768, 32767).astype("<i2"), 2).tobytes()

    def play(self, pcm_mono_48k: bytes, final: bool = True, seq=None):
        """Queue audio in whole 10 ms frames. A partial frame waits for the next
        packet rather than being padded, because padding mid-stream is a click;
        only the end of a stream (final) is padded out with silence. seq is the
        brain's sentence the audio belongs to; None is the cube's own sound."""
        stereo = self.stereo(pcm_mono_48k)
        size = OUT_FRAME * 4
        with self.lock:
            if self.partial and self.partial_seq != seq:
                self.queue.append((bytes(self.partial).ljust(size, b"\0"), self.tag, self.partial_seq))
                self.partial.clear()
            self.partial_seq = seq
            self.partial += stereo
            whole = len(self.partial) - len(self.partial) % size
            for i in range(0, whole, size):
                self.queue.append((bytes(self.partial[i:i + size]), self.tag, seq))
            del self.partial[:whole]
            if final and self.partial:
                self.queue.append((bytes(self.partial).ljust(size, b"\0"), self.tag, seq))
                self.partial.clear()
            self.playing = True
            self.drained.clear()

    def new_boot(self, boot):
        """The brain restarted and numbers its sentences from 1 again: what was whole
        before says nothing about the new ones."""
        with self.lock:
            self.boot, self.have = boot, None
            self.complete.clear()

    def start_clause(self):
        with self.lock:
            self.clause_open = True

    def end_clause(self, seq, sentence: bool = False):
        """All of a clause has arrived (and with sentence, all of sentence seq): what is
        queued may play to its end without waiting."""
        with self.lock:
            if self.partial and self.partial_seq == seq:
                self.queue.append((bytes(self.partial).ljust(OUT_FRAME * 4, b"\0"), self.tag, seq))
                self.partial.clear()
            self.clause_open = False
            if sentence:
                self.complete.add(seq)
                if len(self.complete) > 400:
                    self.complete = set(sorted(self.complete)[-200:])
                self.have = seq if self.have is None else max(self.have, seq)

    def flush(self):
        """The end of what the brain is saying for now: everything queued is whole."""
        self.play(b"", final=True, seq=self.partial_seq)
        with self.lock:
            seqs = {q[2] for q in self.queue if q[2] is not None and q[2] >= 0}
            self.complete.update(seqs)
            if seqs:
                self.have = max(seqs | ({self.have} if self.have is not None else set()))
            self.clause_open = False

    def begin(self):
        """A new reply: start the rebuffering patience over."""
        with self.lock:
            self.rebuffer = REBUFFER_S

    def drop_incomplete(self) -> float:
        """The link dropped: keep the sentences that arrived whole, drop the one it was
        cut off in the middle of. The brain sends that one again from its start."""
        with self.lock:
            keep = deque(q for q in self.queue if q[2] is None or q[2] in self.complete)
            dropped = len(self.queue) - len(keep)
            self.queue = keep
            if self.partial_seq not in self.complete:
                self.partial.clear()
            self.clause_open = False
        return dropped / 100

    def duck(self, on: bool, level: float):
        self.duck_target = level if on else 1.0

    def queued_s(self) -> float:
        with self.lock:
            return len(self.queue) / 100

    def ducked(self) -> bool:
        return self.duck_target < 1.0

    def mix(self, pcm_mono_48k: bytes):
        """Play over whatever is playing now rather than after it."""
        stereo = self.stereo(pcm_mono_48k)
        with self.lock:
            self.overlay += stereo

    def stop(self, why: str):
        with self.lock:
            left = len(self.queue)
            self.queue.clear()
            self.partial.clear()
            self.hold, self.need, self.clause_open = True, PREBUFFER_S, False
        if left:
            log(f"speaker stopped by {why} with {left / 100:.1f}s unplayed")

    def busy(self) -> bool:
        with self.lock:
            return bool(self.queue)

    def _run(self):
        # Write 40 ms at a time into a 240 ms ALSA buffer: enough slack that the
        # mic thread holding the interpreter never starves the speaker into a click.
        while True:
            with self.lock:
                if self.hold and self.queue:
                    head = self.queue[0][2]
                    # Its own sounds go at once; speech once enough is queued, or once all of the
                    # clause it is in has arrived (Kokoro sends a clause whole).
                    if head is None or len(self.queue) / 100 >= self.need or head in self.complete \
                            or not self.clause_open:
                        if self.dry_at:
                            log(f"speech resumed after {time.monotonic() - self.dry_at:.1f}s waiting on the network")
                            self.dry_at = 0.0
                        self.hold = False
                chunks = [] if self.hold else [self.queue.popleft() for _ in range(min(4, len(self.queue)))]
                if not self.hold and not self.queue:
                    self.hold = True
                    last = chunks[-1][2] if chunks else None
                    if last is not None and self.clause_open and self.partial_seq == last:
                        # Ran dry in the middle of a sentence: wait for more rather than stutter.
                        self.need = self.rebuffer
                        self.rebuffer = min(self.rebuffer * 2, REBUFFER_MAX_S)
                        self.dry_at = time.monotonic()
                        log(f"speech ran dry mid-sentence; waiting for {self.need:.1f}s of it before going on")
                    else:
                        self.need = PREBUFFER_S
            if chunks and not self.play_started:
                self.play_started = time.monotonic()
            if not chunks and self.playing and not self.queue:
                self.playing = False
                self.drained.set()
                if self.play_started:
                    log(f"speaker finished after {time.monotonic() - self.play_started:.1f}s of playing")
                    self.play_started = 0.0
            if any(tagged for _, tagged, _ in chunks):
                # Audible a little after it is written (ALSA buffer), and the wake
                # model decides a little after it hears it: keep a margin.
                self.self_trigger_until = time.monotonic() + 0.9
            out = b"".join(c for c, _, _ in chunks) if chunks else self.silence
            g0, target = self.gain, self.duck_target
            # About a tenth of a second to duck or come back, so neither clicks.
            g1 = g0 + max(-0.25, min(0.25, target - g0)) if abs(target - g0) > 1e-3 else target
            self.gain = g1
            if chunks and (g0 != 1.0 or g1 != 1.0):
                a = np.frombuffer(out, dtype="<i2").astype(np.float32)
                a *= np.repeat(np.linspace(g0, g1, len(a) // 2, dtype=np.float32), 2)
                out = a.astype("<i2").tobytes()
            if self.overlay:
                with self.lock:
                    over, self.overlay = bytes(self.overlay[:len(out)]), self.overlay[len(out):]
                a = np.frombuffer(out, dtype="<i2").astype(np.float32)
                a[:len(over) // 2] += np.frombuffer(over, dtype="<i2").astype(np.float32)
                out = np.clip(a, -32768, 32767).astype("<i2").tobytes()
            self.proc.stdin.write(out)


def chime(speaker: Speaker, up: bool = True, over: bool = False):
    t = np.arange(int(OUT_RATE * 0.07)) / OUT_RATE
    tones = (660, 990) if up else (990, 660)
    parts = []
    for f in tones:
        env = np.sin(np.pi * np.arange(len(t)) / len(t))
        parts.append(0.18 * env * np.sin(2 * np.pi * f * t))
    pcm = (np.concatenate(parts) * 32767).astype("<i2").tobytes()
    if over:
        speaker.mix(pcm)       # over its own speech, which carries on ducked
    else:
        speaker.play(pcm)


# ---------------------------------------------------------------- minimal websocket client

class WebSocket:
    def __init__(self, reader, writer):
        self.r, self.w = reader, writer
        self.last_rx = time.monotonic()   # anything at all from the brain, pings included

    @classmethod
    async def connect(cls, url: str):
        assert url.startswith("ws://")
        hostport, _, path = url[5:].partition("/")
        host, _, port = hostport.partition(":")
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port or 80)), 10)
        key = base64.b64encode(os.urandom(16)).decode()
        writer.write(
            f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        await writer.drain()
        status = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        if b" 101 " not in status.split(b"\r\n", 1)[0]:
            raise ConnectionError(status[:80])
        return cls(reader, writer)

    async def _send(self, opcode: int, payload: bytes):
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        body = (np.frombuffer(payload, np.uint8) ^ np.resize(np.frombuffer(mask, np.uint8), n)).tobytes() if n else b""
        self.w.write(head + mask + body)
        await self.w.drain()

    async def send_json(self, **msg):
        await self._send(0x1, json.dumps(msg).encode())

    async def send_bytes(self, data: bytes):
        await self._send(0x2, data)

    async def recv(self):
        """Return str or bytes for a data message; answers pings itself."""
        buf, kind = b"", None
        while True:
            b1, b2 = await self.r.readexactly(2)
            fin, op, n = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.r.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.r.readexactly(8))[0]
            payload = await self.r.readexactly(n)
            self.last_rx = time.monotonic()
            if op == 0x9:
                await self._send(0xA, payload)
                continue
            if op == 0x8:
                raise ConnectionError("closed by server")
            if op in (0x1, 0x2):
                kind = op
            buf += payload
            if fin:
                return buf.decode() if kind == 0x1 else buf

    def close(self):
        self.w.close()

    def abort(self):
        self.w.transport.abort()
