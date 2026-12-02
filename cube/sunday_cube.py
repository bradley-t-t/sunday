#!/usr/bin/env python3
"""The cube side of Sunday, deployed to /data/sunday on the cube by deploy/deploy-cube.sh.

Reads both mics and the speaker reference from one ALSA loopback stream (hw:0,4: mic 1, mic 2,
reference L, reference R), cancels the speaker's own sound with SpeexDSP, runs the "sunday" wake
word locally, streams the cleaned 16 kHz mic audio to the brain over a websocket while listening,
and plays the 48 kHz speech that comes back through hw:0,1. The wake word stays live while it
talks: "sunday" over it ducks it, and the brain decides from his words whether it stops. "stop"
and the top button silence it at once.

While it talks it is already awake: the cleaned mic goes to the brain the whole time, with no
wake word, chime or ring, bracketed by {"type":"ear","on":true/false}. After {"type":"always",
"on":true} from the brain, that open ear stays on while it is quiet too.
"""

import asyncio
import base64
import json
import os
import re
import subprocess
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import numpy as np
from pymicro_wakeword import MicroWakeWord, MicroWakeWordFeatures

from cube_audio import (FRAME, HOME, OUT_FRAME, OUT_RATE, PREBUFFER_S, RATE, REBUFFER_MAX_S, REBUFFER_S, ROOM_DB,
                        ROOM_TAIL_S, EchoCanceller, Sound, Speaker, WebSocket, chime, log)

CONFIG = HOME / "config.json"
TFLITE = Path("/usr/lib/python3.11/site-packages/pymicro_wakeword/lib/libtensorflowlite_c.so")
LED_DIR = "/usr/share/thirdreality/animation/"
KEY_FIFO = "/tmp/sunday-keys"
# For testing a change end to end: "wake <file>" acts as a heard "sunday" and sends that
# 16 kHz mono s16le file as what he said, in real time, in place of the microphone.
# "hear <file> [gain_db]" mixes the file into the microphone with no wake at all, as if
# he had said it in the room: what the wake word, the stop word and the brain all hear.
# "probe <file> [gain_db]" is "hear" for the wake word alone: it logs how close it came and
# never wakes it. "record <seconds>" keeps the raw mics and loopback in /tmp/sunday-rec.raw
# (for wake_replay.py), and "watch <seconds>" logs the gain and both feeds every 100 ms.
INJECT_FIFO = "/tmp/sunday-inject"
MIC_GPIO = "/sys/class/gpio/gpio438/value"

TRIGGER_WORDS = re.compile(r"\b(sunday|stop)\b")
DEFAULTS = {
    "server": "ws://192.0.2.66:8794",
    "volume": 70,
    "wake_word": "sunday",
    "echo_tail_ms": 160,
    "mic_gain_db": 18,          # the PDM gain control does nothing; this is the real gain
    "wake_cutoff": 0.75,
    "speaking_wake_cutoff": 0.85,  # its own voice leaks through the canceller; ask for more
    # While one of his computers is playing sound (the server says so), speech from it
    # can sound enough like "sunday" to wake it; ask for more.
    "playing_wake_cutoff": 0.85,
    "sure_wake": 0.95,             # at or above this a wake chimes at once
    "duck_volume": 0.35,           # how loud it keeps talking while he talks over it
}
LINK_SILENT_S = 15          # nothing at all from the brain this long (it pings every 5 s): reconnect
DUCK_LIMIT_S = 45           # ducked with no word from the brain this long after he stopped: full volume again
HOLD_WAKE_S = 10            # a wake heard while disconnected waits this long for the brain
EAR_HANG_S = 1.0            # the open ear stays open this long after it stops talking, for a sentence he began over it
# The wake word itself goes to the brain with the wake, for its speaker check: the 1.5 s of
# what the mic heard before the wake fired. So does how much of that its own speaker explains:
# while it plays, the echo canceller's residual in the second before the wake against the
# residual of the seconds before that. A wake with no more residual than its own voice leaves
# is its own voice.
PREROLL_FRAMES = 150
ECHO_FRAMES = 800           # 8 s of the canceller's residual while playing
WAKE_FRAMES = 100           # the wake word's own second
REARM = 0.5                 # under this the wake word is not near "sunday" (the near-miss log's own bar)
FRESH_S = 3.0               # a fresh wake model hears this long after its speaker goes quiet (mic_thread)


_tasks = set()


def spawn(coro):
    """A background task, kept until it ends, whose error is logged."""
    task = asyncio.ensure_future(coro)
    _tasks.add(task)
    task.add_done_callback(_task_ended)
    return task


def _task_ended(task):
    _tasks.discard(task)
    if task.cancelled():
        return
    e = task.exception()
    if e is not None:
        log("background task failed:\n" + "".join(traceback.format_exception(type(e), e, e.__traceback__)))


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG.read_text()))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log("config not read, defaults used:", repr(e))
    return cfg


def save_config(cfg: dict):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2))
    tmp.replace(CONFIG)


# ---------------------------------------------------------------- LED ring

# The flag is tr_ledring's "return to idle when done": off holds the animation
# for as long as the state lasts, on plays it once and goes dark.
LED = {
    "listening": ("active-waking.animation", False),
    "thinking": ("active-thinking.animation", False),
    "speaking": ("active-talking.animation", False),
    "idle": ("active-ending.animation", True),
    "muted": ("mics-off_on.animation", True),
    "off": ("none.animation", True),
}
_led_state = None
_led_listener = None       # told whether the ring is lit, so the brain can pass it on
LIT = ("listening", "thinking", "speaking")


def led(state: str):
    global _led_state
    if state == _led_state:
        return
    _led_state = state
    if _led_listener:
        _led_listener(state in LIT)
    name, to_idle = LED[state]
    subprocess.Popen(
        ["dbus-send", "--system", "--type=signal", "/com/3r/EventBus", "com._3reality.EventBus.LedShow",
         f"boolean:{'true' if to_idle else 'false'}", f"array:string:{LED_DIR}{name}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def probability(model) -> float:
    """How sure a wake model is, over the frames it scores together."""
    probs = model._probabilities
    return sum(probs) / len(probs) if probs else 0.0


# ---------------------------------------------------------------- the agent

class Cube:
    def __init__(self):
        self.cfg = load_config()
        self.speaker = Speaker()
        self.speaker.volume = self.cfg["volume"] / 100
        self.aec = EchoCanceller(self.cfg["echo_tail_ms"])
        # One wake model per feed, each fed its own feed all the time, so the one for the quiet
        # room is ready the moment its own voice stops: a single model switched between feeds
        # keeps features adapted to its own voice and is deaf to "sunday" right after it speaks.
        # self.wake is the one in use now.
        self.wake_loud = MicroWakeWord.from_config(HOME / "wake" / f"{self.cfg['wake_word']}.json", TFLITE)
        self.wake_quiet = MicroWakeWord.from_config(HOME / "wake" / f"{self.cfg['wake_word']}.json", TFLITE)
        self.wake_loud.probability_cutoff = self.cfg["speaking_wake_cutoff"]
        self.wake_quiet.probability_cutoff = self.cfg["wake_cutoff"]
        self.wake = self.wake_quiet
        # Once its own voice stops, the quiet-room model may still hold a score it gave that voice:
        # it decides nothing until its score has fallen under REARM, so only a new word wakes it.
        self.quiet_armed = True
        self.gain = 10 ** (self.cfg["mic_gain_db"] / 20)
        # The stock "stop" model fires at 0.5, which the cube's own voice can reach
        # through the echo canceller; this copy asks for 0.85.
        self.stop_word = MicroWakeWord.from_config(HOME / "wake" / "stop.json", TFLITE)
        self.features = MicroWakeWordFeatures()          # the raw cancelled feed, for wake_loud and the stop word
        self.features_quiet = MicroWakeWordFeatures()    # the denoised feed, for wake_quiet
        # A third model, started fresh on the denoised feed each time its speaker goes quiet with
        # nothing left to say. A model that heard its own last words scored as its name stays
        # deaf to "sunday" for most of a second after (cube/wake_replay.py); a fresh one does
        # not. It decides only once the room is quiet again, and stops after FRESH_S.
        self.wake_fresh = MicroWakeWord.from_config(HOME / "wake" / f"{self.cfg['wake_word']}.json", TFLITE)
        self.features_fresh = None
        self.fresh_until = 0.0
        self.ref_was = False
        self.wake_model = self.wake_quiet    # the model whose score a wake reports
        self.ws = None
        self.listening = False
        self.speaking = False
        self.muted = False
        self.computer_playing = False   # one of his computers is playing sound
        self.voice_muted = False        # muted by voice: the brain ignores everything but "unmute"
        self.loop = None
        self.out_pending = bytearray()
        self.cooldown_until = 0.0
        self.stop_cooldown_until = 0.0
        self.duck_since = 0.0
        self.near_peak = 0.0
        self.chime_pending = False     # a doubtful wake's chime, waiting for speech
        self.held_since = None        # a wake heard with no connection, waiting for one
        self.held_audio = []
        self.reconnect = None
        self.echo_stats = [0, 0.0, 0.0, 0.0]
        self.levels = deque(maxlen=100)   # dBFS of the last second of what the wake word hears
        self.wake_level = -90.0
        self.wake_prob = 0.0
        self.injected = deque()          # 10 ms frames sent in place of the mic, for a test
        self.mixin = deque()             # 10 ms frames mixed into the mic, for a test
        self.inject_ended = 0.0
        self.probe = None                # what the wake word made of a test's sound
        self.watch_until = 0.0           # for a test: log the feeds' levels and the gain this long
        self.rec = None                  # for a test: the raw four channels being kept, and until when
        self.watch_n = 0
        self.followup_gen = 0            # bumped by a wake or a stop: a follow-up window still waiting is dropped
        self.cur_seq = -1                # the brain's sentence its audio belongs to now
        self.linked = False              # connected and introduced: the brain knows which cube this is
        self.ear_on = False              # the mic is going to the brain while it talks, with no wake word
        self.always = False              # the brain listens all the time through this cube: the ear stays on while quiet
        self.talked_at = 0.0             # the last moment it was talking
        self.recent = deque(maxlen=PREROLL_FRAMES)   # the last 1.5 s of what the brain would be sent
        self.residual = deque(maxlen=ECHO_FRAMES)    # (playing, residual dB, mic dB) per 10 ms
        self.wake_pcm = b""              # the wake word, as heard
        self.wake_echo = None            # how much of it its own speaker explains
        self.verify_hold = False         # the brain checks the voice first: chime and ring wait for "speech"
        self.words_hold = False          # the brain checks for words first, the same way
        self.held_wake = False           # a wake waiting on that check
        self.duck_pending = False        # a held wake over its own speech: it turns down only once cleared
        self.sound = Sound()             # its own speaker audible in the room, by the loopback

    # ---- mic thread: capture, cancel echo, detect, forward

    def mic_thread(self):
        proc = subprocess.Popen(
            ["arecord", "-q", "-D", "hw:0,4", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "4",
             "--buffer-time=80000", "--period-time=10000"],
            stdout=subprocess.PIPE,
        )
        size = FRAME * 4 * 2
        batch = bytearray()
        while True:
            raw = proc.stdout.read(size)
            if len(raw) < size:
                log("capture ended, exiting for a restart")
                os._exit(1)
            x = np.frombuffer(raw, dtype="<i2").reshape(FRAME, 4)
            if self.rec is not None:
                self.rec[1].append(raw)
                if time.monotonic() > self.rec[0]:
                    Path("/tmp/sunday-rec.raw").write_bytes(b"".join(self.rec[1]))
                    log(f"recorded {len(self.rec[1]) / 100:.1f}s of the raw mics and loopback to /tmp/sunday-rec.raw")
                    self.rec = None
            mic = x[:, 0].copy()
            inj = None
            if self.mixin:
                # A test's sound goes in where the room's would, ahead of the echo canceller,
                # so the wake word hears it through the same processing as his voice.
                inj = np.frombuffer(self.mixin.popleft(), "<i2").astype(np.float32)
                mic = np.clip(mic.astype(np.float32) + inj / self.gain, -32768, 32767).astype("<i2")
                if not self.mixin:
                    self.inject_ended = time.monotonic()
                    log("injected speech ended")
            mic = mic.tobytes()
            ref = x[:, 2].copy().tobytes()
            cancelled, processed = self.aec.process(mic, ref)
            self.measure(x[:, 0], x[:, 2], cancelled)
            r = float(np.square(x[:, 2].astype(np.float32)).mean())
            mic_db = 10 * np.log10(float(np.square(x[:, 0].astype(np.float32) - x[:, 0].mean()).mean()) + 1.0)
            talking = self.speaking or self.speaker.busy()
            # Whether its own voice can be heard in the room, by the loopback and the measured
            # echo tail, not by what the brain is doing: the brain lets the Mac's wake word go by
            # it, though a reply may still be on its way.
            was_sounding = self.sound.on
            sounding = self.sound.update(time.monotonic(), r > 1e4, None if self.muted else mic_db)
            if sounding != was_sounding:
                self.loop.call_soon_threadsafe(self.report_sound, sounding)
            if self.sound.measured is not None:
                if not talking:
                    log(f"echo tail {self.sound.measured * 1000:.0f} ms after it played; "
                        f"using {self.sound.tail() * 1000:.0f} ms ({len(self.sound.tails)} measured)")
                self.sound.measured = None
            if self.muted:
                continue
            # While it talks, the wake word hears the echo-cancelled mic with a fixed gain: the
            # preprocessor's echo suppression and AGC pump its own residual voice up and push his
            # down, so "sunday" would be missed.
            loud = np.frombuffer(cancelled, "<i2").astype(np.float32) * self.gain
            # A dry probe is for the wake word alone: the brain is sent the room without it.
            sent = np.clip(loud - inj, -32768, 32767).astype("<i2").tobytes() \
                if inj is not None and self.probe is not None and self.probe.get("dry") else None
            loud = np.clip(loud, -32768, 32767).astype("<i2").tobytes()
            sent = sent or loud
            self.recent.append(loud)
            self.residual.append((r > 1e4, 10 * np.log10(float(np.square(
                np.frombuffer(loud, "<i2").astype(np.float32)).mean()) + 1.0), mic_db))
            if self.watch_until > time.monotonic():
                self.watch_n += 1
                if self.watch_n % 10 == 0:
                    def dbfs(b):
                        a = np.frombuffer(b, "<i2").astype(np.float32)
                        return 10 * np.log10(float(np.square(a).mean()) / 1073741824.0 + 1e-12)
                    log(f"watch: gain {self.aec.agc_gain_db()} dB, loud {dbfs(loud):.0f}, processed "
                        f"{dbfs(processed):.0f} dBFS, ref {'on' if r > 1e4 else 'off'}, sounding {self.sound.on}")
            voiced, probe, quiet_feats, fresh_feats = self.choose_feed(loud, processed, r)
            for i, feats in enumerate(self.features.process_streaming(loud)):
                self.score_wake(i, feats, quiet_feats, fresh_feats, voiced, talking, probe)
            now = time.monotonic()
            if talking:
                self.talked_at = now
            # While it talks it is already awake: everything the mic hears goes to the
            # brain, which decides whether he said anything that needs it to stop.
            ear = self.linked and not self.listening and not self.voice_muted \
                and (self.always or now - self.talked_at < EAR_HANG_S)
            if ear != self.ear_on:
                self.ear_on = ear
                batch = bytearray()
                self.loop.call_soon_threadsafe(self.ear_state, ear)
            if self.listening or ear:
                batch += self.injected.popleft() if self.injected and self.listening else sent
                if len(batch) >= FRAME * 2 * 2:   # 20 ms per websocket frame
                    data, batch = bytes(batch), bytearray()
                    self.loop.call_soon_threadsafe(self.forward, data, ear)
            elif batch:
                batch = bytearray()

    def choose_feed(self, loud, processed, r):
        """Which feed the wake word hears this frame: (whether that is the raw one, the test's
        sound being probed, the quiet model's features, the fresh model's). `r` is the loopback's
        power."""
        # The raw cancelled feed decides while it has speech queued, the gaps between words
        # included. The last of it, still in the speaker's buffer, and its echo are left to
        # the denoised feed, whose echo suppression keeps them from waking it on its own last
        # word. The quiet-room model has heard its own feed all along, and is re-armed only
        # once it no longer scores its own voice (REARM).
        voiced = self.speaker.busy()
        self.wake_loud.probability_cutoff = self.cfg["speaking_wake_cutoff"]
        self.wake_quiet.probability_cutoff = (self.cfg["playing_wake_cutoff"] if self.computer_playing
                                              else self.cfg["wake_cutoff"])
        self.wake = self.wake_loud if voiced else self.wake_quiet
        # Quiet, the denoised and auto-gained audio is what the wake model hears
        # best; only while its own voice is in the room does the raw cancelled feed beat it.
        heard = loud if voiced else processed
        x = np.frombuffer(heard, "<i2").astype(np.float32)
        self.levels.append(10 * np.log10(float(np.square(x).mean()) / 1073741824.0 + 1e-12))
        probe = self.probe
        if probe is not None:
            probe["db"] = max(probe["db"], self.levels[-1])
            probe["feeds"].add("loud" if voiced else "processed")
        quiet_feats = list(self.features_quiet.process_streaming(processed))
        ref_on = r > 1e4
        if self.ref_was and not ref_on and not voiced:
            self.wake_fresh.reset()
            self.features_fresh = MicroWakeWordFeatures()
            self.fresh_until = time.monotonic() + FRESH_S
        self.ref_was = ref_on
        self.wake_fresh.probability_cutoff = self.wake_quiet.probability_cutoff
        fresh_feats = list(self.features_fresh.process_streaming(processed)) \
            if self.features_fresh is not None and time.monotonic() < self.fresh_until else []
        return voiced, probe, quiet_feats, fresh_feats

    def score_wake(self, i, feats, quiet_feats, fresh_feats, voiced, talking, probe):
        """The wake models and the stop word over the frame's `i`th features, and what they set off."""
        now = time.monotonic()
        qfeats = quiet_feats[i] if i < len(quiet_feats) else None
        fresh_fired = i < len(fresh_feats) and self.wake_fresh.process_streaming(fresh_feats[i])
        # The model not in use hears its own feed too, and decides nothing.
        if voiced and qfeats is not None:
            self.wake_quiet.process_streaming(qfeats)
        elif not voiced:
            self.wake_loud.process_streaming(feats)
        heard_feats = feats if voiced else qfeats
        if heard_feats is None:
            return
        if voiced:
            self.quiet_armed = False
        if now < self.speaker.self_trigger_until:
            # It is saying "Sunday" or "stop" itself right now; that isn't him.
            self.wake.process_streaming(heard_feats)
            self.stop_word.process_streaming(feats)
            if probe is not None:
                probe["blocked"] = "its own trigger word"
            return
        fired = self.wake.process_streaming(heard_feats)
        if not voiced and not self.quiet_armed:
            if probability(self.wake_quiet) < REARM:
                self.quiet_armed = True
            elif fired:
                log("wake word held: its own voice was still in what the wake word heard")
                fired = False
                if probe is not None:
                    probe["blocked"] = "its own voice still in the wake word"
        by_fresh = fresh_fired and not voiced and not self.sound.on and not fired
        fired = fired or by_fresh
        self.track_near_miss(fired, talking)
        if probe is not None:
            probe["peak"] = max(probe["peak"], probability(self.wake))
            if now < self.fresh_until and self.wake_fresh._probabilities:
                probe["peak"] = max(probe["peak"], probability(self.wake_fresh))
                probe["feeds"].add("fresh")
            probe["fired"] = probe["fired"] or fired
            if fired and (now <= self.cooldown_until or self.listening):
                probe["blocked"] = "listening" if self.listening else "cooldown"
            if now > probe["until"]:
                # A test's sound: how close the wake word came, whether or not it fired.
                self.probe = None
                log(f"{'probe' if probe.get('dry') else 'injected sound'}: wake peak {probe['peak']:.2f} "
                    f"(cutoff {self.wake.probability_cutoff:.2f})"
                    f"{', fired' if probe['fired'] else ''}"
                    f"{' but ' + probe['blocked'] if probe.get('blocked') else ''}, "
                    f"{'+'.join(sorted(probe['feeds']))} feed, loudest {probe['db']:.0f} dBFS"
                    f"{', listening' if self.listening else ''}")
            elif probe.get("dry"):
                return          # a dry probe never wakes or stops it
        if fired and now > self.cooldown_until and not self.listening:
            self.cooldown_until = now + 1.5
            self.wake_level = max(self.levels) if self.levels else -90.0
            self.wake_pcm = b"".join(self.recent)
            self.wake_echo = self.echo_report()
            self.wake_model = self.wake_fresh if by_fresh else self.wake
            if by_fresh:
                log("wake word heard by the fresh model, after its own voice")
            self.loop.call_soon_threadsafe(self.on_wake_word)
        # Its own cooldown: "Sunday, stop" said in one breath while it talks must
        # still stop it at once; a wake alone doesn't silence it.
        if talking and self.stop_word.process_streaming(feats) \
                and now > self.stop_cooldown_until:
            self.stop_cooldown_until = now + 1.0
            self.cooldown_until = max(self.cooldown_until, now + 1.0)
            self.loop.call_soon_threadsafe(self.on_stop_word)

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

    def forward(self, data: bytes, ear: bool = False):
        if self.ws and (self.ear_on if ear else self.listening):
            asyncio.ensure_future(self._safe(self.ws.send_bytes(data)))
        elif not ear and self.held_since is not None and self.listening:
            self.held_audio.append(data)   # what he says after a held wake, sent on reconnect

    def ear_state(self, on: bool):
        """The open ear starts or stops: the brain reads the audio between as heard over its speech."""
        if self.ws and self.linked:
            asyncio.ensure_future(self._safe(self.ws.send_json(type="ear", on=on)))

    def since_injection(self) -> str:
        """For a test: how long after injected speech ended something happened."""
        if self.mixin:
            return f", {len(self.mixin) * 10} ms before the injected speech ended"
        ago = time.monotonic() - self.inject_ended
        return f", {ago * 1000:.0f} ms after the injected speech ended" if ago < 10 else ""

    async def _safe(self, coro):
        try:
            await coro
        except Exception as e:
            log("send failed:", repr(e))

    # ---- events

    def track_near_miss(self, fired: bool, talking: bool):
        """Log a "sunday" the model nearly took, so a missed wake shows how close it came."""
        p = probability(self.wake)
        if fired:
            self.near_peak = 0.0
        elif p > self.near_peak:
            self.near_peak = p
        elif p < 0.2 and self.near_peak >= 0.5:
            log(f"near miss {self.near_peak:.2f} (cutoff {self.wake.probability_cutoff:.2f}"
                f"{', talking' if talking else ''}{', listening' if self.listening else ''})")
            self.near_peak = 0.0

    def on_wake_word(self):
        # A clear "sunday" chimes at once. A doubtful one (a rattle, a word like it)
        # lights the ring and listens quietly; the chime waits until the brain hears speech.
        self.wake_prob = probability(self.wake_model)
        sure = self.wake_prob >= self.cfg["sure_wake"]
        log(f"wake word {self.wake_prob:.2f} at {self.wake_level:.0f} dBFS"
            + (" (chime and ring wait for words)" if self.words_hold
               else "" if sure else " (unsure, chime waits for speech)"))
        self.start_listening(chime_up=True, chime_now=sure, by_word=True)

    def on_stop_word(self, by="stop word"):
        log(by + self.since_injection())
        self.followup_gen += 1
        self.speaker.stop(by)
        self.unduck(by)
        self.speaking = False
        self.rest_led()
        if self.ws:
            # The brain keeps the speech log, so it needs to know where he cut it off.
            asyncio.ensure_future(self._safe(self.ws.send_json(type="stopped", by=by)))

    def start_listening(self, chime_up=True, chime_now=True, by_word=False):
        if chime_up:
            # He has asked something new: the follow-up window the last reply asked for is moot.
            self.followup_gen += 1
        if not self.ws:
            self.hold_wake(chime_up)
            return
        # Talking: it keeps talking, quieter, while he speaks. The brain decides from his
        # words whether that needs it to stop, and says "duck" off or "stop_audio".
        # The brain checks a wake word for words (and, enforcing, whose voice) before anything
        # chimes, lights or turns down: a cough, a click or a voice that isn't his gets nothing
        # at all. The button is always him.
        self.held_wake = chime_up and by_word and (self.verify_hold or self.words_hold)
        talking = self.speaking or self.speaker.busy()
        self.duck_pending = False
        if talking and self.held_wake:
            self.duck_pending = True
        elif talking:
            self.duck("listening over its own speech")
        else:
            self.speaker.stop("listening")
            self.speaking = False
        self.chime_pending = chime_up and (not chime_now or self.held_wake) and not self.voice_muted
        if chime_up and chime_now and not self.held_wake and not self.voice_muted:
            chime(self.speaker, True, over=talking)
        self.listening = True
        self.listen_since = time.monotonic()
        if not self.held_wake:
            led("listening")
        # Tell the brain whether he said the wake word or this is the follow-up window.
        # The probability and level of the wake let the brain weigh it against the Mac's;
        # the wake word itself and the echo figures let it check whose voice it was.
        pcm, self.wake_pcm = (self.wake_pcm if by_word else b""), b""
        asyncio.ensure_future(self._safe(self.ws.send_json(
            type="wake", word=chime_up, sure=chime_up and chime_now,
            prob=round(self.wake_prob, 3) if chime_up else None,
            level=round(self.wake_level, 1) if chime_up else None,
            by="word" if by_word else "button" if chime_up else None,
            echo=self.wake_echo if by_word else None,
            preroll=base64.b64encode(pcm).decode() if pcm else None)))
        spawn(self.listen_watchdog(self.listen_since))

    def hold_wake(self, chime_up=True):
        """No brain to talk to: answer him anyway, keep what he says, and hand it
        over if the connection comes back in time."""
        log("wake held: not connected")
        self.speaker.stop("listening")
        self.speaking = False
        if chime_up:
            chime(self.speaker, True)
        since = self.held_since = time.monotonic()
        self.held_audio = []
        self.listening = True
        led("listening")
        if self.reconnect:
            self.reconnect.set()
        spawn(self.held_watchdog(since))

    async def held_watchdog(self, since):
        await asyncio.sleep(HOLD_WAKE_S)
        if self.held_since == since:
            log("held wake dropped: still not connected")
            self.held_since = None
            self.held_audio = []
            self.listening = False
            led("off")

    async def release_held_wake(self):
        """Connected again with a wake waiting: open the mic on the brain and send
        what was said meanwhile, then let the stream carry on as normal."""
        if self.held_since is None:
            return
        log(f"held wake released after {time.monotonic() - self.held_since:.1f}s")
        audio, self.held_audio, self.held_since = self.held_audio, [], None
        self.listen_since = time.monotonic()
        await self.ws.send_json(type="wake")
        for data in audio:
            await self.ws.send_bytes(data)
        spawn(self.listen_watchdog(self.listen_since))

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
            if self.listening:
                self.duck_since = time.monotonic()
            elif not (self.speaking or self.speaker.busy()):
                self.unduck("nothing playing")
            elif time.monotonic() - self.duck_since > DUCK_LIMIT_S:
                self.unduck("no decision from the brain")

    async def listen_watchdog(self, since):
        await asyncio.sleep(75)        # longer than the brain's own utterance limit
        if self.listening and self.listen_since == since:
            log("no answer from the server while listening, giving up")
            self.listening = False
            self.rest_led()

    def on_key(self, key: str):
        log("key", key)
        if key in ("Home", "Tap"):
            if self.speaking or self.speaker.busy():
                self.on_stop_word("stop button")
            else:
                self.start_listening()
        elif key in ("Volup", "Voldown"):
            step = 10 if key == "Volup" else -10
            self.cfg["volume"] = max(10, min(100, self.cfg["volume"] + step))
            self.speaker.volume = self.cfg["volume"] / 100
            save_config(self.cfg)
            chime(self.speaker, key == "Volup")
        elif key == "Mute":
            if self.voice_muted and not self.muted:
                # Muted by voice: the button is the way back.
                asyncio.ensure_future(self._safe(self.ws.send_json(type="unmute", by="button")))
                self.voice_muted = False
                self.rest_led()
            else:
                self.set_muted(not self.muted)

    def rest_led(self):
        led("muted" if (self.muted or self.voice_muted) else "idle")

    def rest_led_if_idle(self):
        if not (self.listening or self.speaking or self.speaker.busy()):
            self.rest_led()

    def set_muted(self, muted: bool):
        self.muted = muted
        try:
            Path(MIC_GPIO).write_text("0" if muted else "1")
        except OSError:
            pass
        if muted:
            self.listening = False
            self.held_since = None
            self.held_audio = []
        self.rest_led()
        # Muted by the button, the cube hears nothing, so the Mac answers instead.
        if self.ws:
            asyncio.ensure_future(self._safe(self.ws.send_json(type="hw_mute", muted=muted)))

    # ---- server messages

    async def handle(self, msg):
        if isinstance(msg, bytes):
            pcm = self.out_pending + msg
            even = len(pcm) - len(pcm) % 2
            self.speaker.play(bytes(pcm[:even]), final=False, seq=self.cur_seq)
            self.out_pending = bytearray(pcm[even:])
            return
        m = json.loads(msg)
        t = m.get("type")
        told = self.TOLD.get(t) if isinstance(t, str) else None
        if told:
            told(self, m)

    def told_speech(self, m):
        # He is talking: a wake that was waiting to be sure gets its chime now. A held
        # wake is his voice: it chimes and lights now, or lights for the answer if he
        # has already finished.
        if self.chime_pending and self.listening and not self.voice_muted:
            chime(self.speaker, True, over=self.speaking or self.speaker.busy())
        self.chime_pending = False
        if self.held_wake:
            self.held_wake = False
            log("speech: words, " + ("held for the voice check" if self.verify_hold else "not a sound"))
            if not (self.speaking or self.speaker.busy()):
                led("listening" if self.listening else "thinking")
        if self.duck_pending:
            self.duck_pending = False
            if self.speaking or self.speaker.busy():
                self.duck("listening over its own speech")

    def told_always(self, m):
        if bool(m.get("on")) != self.always:
            log("always listening " + ("on: the ear stays open while quiet" if m.get("on") else "off"))
        self.always = bool(m.get("on"))

    def told_verify(self, m):
        if bool(m.get("hold")) != self.verify_hold:
            log("wakes wait for the voice check" if m.get("hold") else "wakes chime at once")
        self.verify_hold = bool(m.get("hold"))
        if bool(m.get("words")) != self.words_hold:
            log("wakes wait for words: no chime, ring or turning down for a sound" if m.get("words")
                else "wakes no longer wait for words")
        self.words_hold = bool(m.get("words"))

    def told_standdown(self, m):
        # The Mac already has this one: drop it without a sound and put the ring back.
        log("stood down:", m.get("why", ""))
        self.chime_pending = False
        self.held_wake = False
        self.duck_pending = False
        self.listening = False
        self.unduck("stood down")
        if not (self.speaking or self.speaker.busy()):
            self.rest_led()

    def told_stop_listening(self, m):
        self.chime_pending = False
        self.listening = False
        self.injected.clear()
        if not self.held_wake:
            led("speaking" if (self.speaking or self.speaker.busy()) else "thinking")
            spawn(self.thinking_watchdog())

    def told_idle(self, m):
        self.held_wake = False
        self.duck_pending = False
        self.rest_led_if_idle()

    def told_sentence(self, m):
        words = m.get("text", "").lower()
        self.speaker.tag = bool(TRIGGER_WORDS.search(words))
        self.cur_seq = m.get("seq", -1)
        if m.get("boot") and m["boot"] != self.speaker.boot:
            self.speaker.new_boot(m["boot"])
        self.speaker.start_clause()

    def told_clause_end(self, m):
        self.speaker.end_clause(m.get("seq"))

    def told_sentence_end(self, m):
        self.speaker.end_clause(m.get("seq"), sentence=True)

    def told_speak_start(self, m):
        if not self.speaking:
            self.speaker.begin()
        self.speaking = True
        led("speaking")

    def told_speak_end(self, m):
        self.speaker.flush()
        spawn(self.finish_speaking())

    def told_stop_audio(self, m):
        self.followup_gen += 1
        self.speaker.stop("server" + self.since_injection())
        self.unduck("stopped")
        self.speaking = False

    def told_duck(self, m):
        if m.get("on"):
            self.duck(m.get("why") or "he is talking to another device")
        else:
            self.unduck("the brain says it carries on" + self.since_injection())

    def told_mute(self, m):
        self.voice_muted = bool(m.get("muted"))
        log("voice mute", "on" if self.voice_muted else "off")
        self.rest_led_if_idle()

    def told_computer_audio(self, m):
        if bool(m.get("playing")) != self.computer_playing:
            log("computer audio", "playing" if m.get("playing") else "quiet")
        self.computer_playing = bool(m.get("playing"))

    def told_listen(self, m):
        spawn(self.listen_after_reply())

    def told_error(self, m):
        log("server error:", m.get("text"))
        self.rest_led()
        self.listening = False

    # What the brain can tell it, by message type.
    TOLD = {
        "speech": told_speech,
        "always": told_always,
        "verify": told_verify,
        "standdown": told_standdown,
        "stop_listening": told_stop_listening,
        "idle": told_idle,
        "sentence": told_sentence,
        "clause_end": told_clause_end,
        "sentence_end": told_sentence_end,
        "speak_start": told_speak_start,
        "speak_end": told_speak_end,
        "stop_audio": told_stop_audio,
        "duck": told_duck,
        "mute": told_mute,
        "computer_audio": told_computer_audio,
        "listen": told_listen,
        "error": told_error,
    }

    async def thinking_watchdog(self):
        """Never leave the ring on "thinking" if the server goes quiet."""
        await asyncio.sleep(180)
        if _led_state == "thinking" and not (self.listening or self.speaking or self.speaker.busy()):
            self.rest_led()

    async def finish_speaking(self):
        while self.speaker.busy():
            await asyncio.sleep(0.05)
        self.speaking = False
        if not self.listening:
            self.rest_led()

    async def listen_after_reply(self):
        """The reply asked a question: keep the mic open once it has finished talking."""
        gen = self.followup_gen
        while self.speaker.busy() or self.speaking:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.15)
        if gen != self.followup_gen or self.listening:
            log("follow-up window dropped: he spoke over the reply or stopped it")
            return
        self.start_listening(chime_up=False)

    # ---- connections

    async def keys(self):
        if not os.path.exists(KEY_FIFO):
            os.mkfifo(KEY_FIFO)
        while True:
            line = await asyncio.to_thread(lambda: open(KEY_FIFO).readline())
            if line.strip():
                self.on_key(line.split()[0])

    async def inject(self):
        if not os.path.exists(INJECT_FIFO):
            os.mkfifo(INJECT_FIFO)
        while True:
            line = (await asyncio.to_thread(lambda: open(INJECT_FIFO).readline())).split()
            if len(line) in (2, 3) and line[0] in ("hear", "probe"):
                # "probe" is "hear" for the wake word alone: it reports how close the wake word
                # came, and never wakes it, stops it or reaches the brain.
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
            if len(line) == 2 and line[0] == "record":
                # For a test: keep this many seconds of the raw mics and loopback, to replay offline.
                self.rec = (time.monotonic() + float(line[1]), [])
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
                self.wake_prob, self.wake_level = 1.0, -30.0
                self.wake_pcm, self.wake_echo = b"", None   # the file is all of it: checked like a heard wake
                log(f"injected wake with {len(pcm) / (RATE * 2):.1f}s of audio")
                self.start_listening(chime_up=True, chime_now=True, by_word=True)

    async def link_watch(self, ws):
        """A link that has gone quiet is given up at once, so the reconnect (and the
        brain's resend of what was cut off) happens in seconds, not when TCP gives up."""
        while True:
            await asyncio.sleep(1)
            silent = time.monotonic() - ws.last_rx
            if silent > LINK_SILENT_S:
                log(f"nothing from the brain for {silent:.0f}s, reconnecting")
                ws.abort()
                return

    async def connect_forever(self):
        delay = 1
        watch = None
        while True:
            try:
                self.ws = await WebSocket.connect(self.cfg["server"])
                watch = spawn(self.link_watch(self.ws))
                resume = {"boot": self.speaker.boot, "have": self.speaker.have} if self.speaker.boot else None
                await self.ws.send_json(type="hello", device=os.uname().nodename, hw_muted=self.muted, resume=resume)
                await self.ws.send_json(type="light", on=_led_state in LIT)
                await self.ws.send_json(type="playing", on=self.sound.on, tail_ms=round(self.sound.tail() * 1000))
                self.linked = True
                log("connected to", self.cfg["server"])
                delay = 1
                if self.held_since is not None:
                    await self.release_held_wake()
                else:
                    self.rest_led()
                while True:
                    await self.handle(await self.ws.recv())
            except (OSError, ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
                log("connection lost:", e)
            self.linked = False
            self.always = False
            if watch:
                watch.cancel()
                watch = None
            if self.ws:
                self.ws.close()
                dropped = self.speaker.drop_incomplete()
                self.out_pending = bytearray()
                if dropped:
                    log(f"dropped {dropped:.1f}s of a sentence cut off by the link; the brain sends it again")
            self.ws = None
            if self.held_since is None:
                self.listening = False
                led("off")
            # A held wake retries every half second rather than waiting out the backoff.
            self.reconnect = asyncio.Event()
            try:
                await asyncio.wait_for(self.reconnect.wait(), 0.5 if self.held_since is not None else delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 30)

    def report_light(self, on: bool):
        if self.ws:
            asyncio.ensure_future(self._safe(self.ws.send_json(type="light", on=on)))

    def report_sound(self, on: bool):
        """Its speaker started or stopped being heard in the room: the brain lets the Mac's
        wake word go by this, not by when the playback should have ended by its own clock."""
        if self.ws and self.linked:
            asyncio.ensure_future(self._safe(self.ws.send_json(
                type="playing", on=on, tail_ms=round(self.sound.tail() * 1000))))

    async def run(self):
        global _led_listener
        self.loop = asyncio.get_running_loop()
        _led_listener = self.report_light
        self.set_muted(False)
        threading.Thread(target=self.mic_thread, daemon=True).start()
        await asyncio.gather(self.connect_forever(), self.keys(), self.duck_watchdog(), self.inject())


if __name__ == "__main__":
    asyncio.run(Cube().run())
