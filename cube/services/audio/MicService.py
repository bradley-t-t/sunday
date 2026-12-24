"""The mics' thread: cancels the echo, feeds the wake word, and sends the brain what it should hear."""
import os
import subprocess
import time

import numpy as np

from services.audio.CubeAudioService import FRAME, RATE, log

EAR_HANG_S = 1.0            # the open ear stays open this long after it stops talking, for a sentence the speaker began over it


class Mic:
    def __init__(self, cfg, state, speaker, aec, sound, echo, wakes, injection, link):
        self.state = state
        self.speaker = speaker
        self.aec = aec
        self.sound = sound
        self.echo = echo
        self.wakes = wakes
        self.injection = injection
        self.link = link
        self.loop = None
        self.gain = 10 ** (cfg["mic_gain_db"] / 20)
        self.talked_at = 0.0             # the last moment it was talking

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
            mic = x[:, 0].copy()
            inj = None
            if self.injection.mixin:
                # A test's sound goes in where the room's would, ahead of the echo canceller,
                # so the wake word hears it through the same processing as the speaker's voice.
                inj = np.frombuffer(self.injection.mixin.popleft(), "<i2").astype(np.float32)
                mic = np.clip(mic.astype(np.float32) + inj / self.gain, -32768, 32767).astype("<i2")
                if not self.injection.mixin:
                    self.injection.inject_ended = time.monotonic()
                    log("injected speech ended")
            mic = mic.tobytes()
            ref = x[:, 2].copy().tobytes()
            cancelled, processed = self.aec.process(mic, ref)
            self.echo.measure(x[:, 0], x[:, 2], cancelled)
            r = float(np.square(x[:, 2].astype(np.float32)).mean())
            mic_db = 10 * np.log10(float(np.square(x[:, 0].astype(np.float32) - x[:, 0].mean()).mean()) + 1.0)
            talking = self.state.speaking or self.speaker.busy()
            # Whether its own voice is audible, judged by the loopback and echo tail, not by the
            # brain's state, which can lag behind a reply still on its way.
            was_sounding = self.sound.on
            sounding = self.sound.update(time.monotonic(), r > 1e4, None if self.state.muted else mic_db)
            if sounding != was_sounding:
                self.loop.call_soon_threadsafe(self.link.report_sound, sounding)
            if self.sound.measured is not None:
                if not talking:
                    log(f"echo tail {self.sound.measured * 1000:.0f} ms after it played; "
                        f"using {self.sound.tail() * 1000:.0f} ms ({len(self.sound.tails)} measured)")
                self.sound.measured = None
            if self.state.muted:
                continue
            # While it talks, the wake word uses a fixed gain: the preprocessor's AGC would boost its
            # own voice and bury "sunday".
            loud = np.frombuffer(cancelled, "<i2").astype(np.float32) * self.gain
            # A dry probe is for the wake word alone: the brain is sent the room without it.
            sent = np.clip(loud - inj, -32768, 32767).astype("<i2").tobytes() \
                if inj is not None and self.injection.probe is not None and self.injection.probe.get("dry") else None
            loud = np.clip(loud, -32768, 32767).astype("<i2").tobytes()
            sent = sent or loud
            self.wakes.recent.append(loud)
            self.echo.residual.append((r > 1e4, 10 * np.log10(float(np.square(
                np.frombuffer(loud, "<i2").astype(np.float32)).mean()) + 1.0), mic_db))
            if self.injection.watch_until > time.monotonic():
                self.injection.watch_n += 1
                if self.injection.watch_n % 10 == 0:
                    def dbfs(b):
                        a = np.frombuffer(b, "<i2").astype(np.float32)
                        return 10 * np.log10(float(np.square(a).mean()) / 1073741824.0 + 1e-12)
                    log(f"watch: gain {self.aec.agc_gain_db()} dB, loud {dbfs(loud):.0f}, processed "
                        f"{dbfs(processed):.0f} dBFS, ref {'on' if r > 1e4 else 'off'}, sounding {self.sound.on}")
            voiced, probe, quiet_feats, fresh_feats = self.wakes.choose_feed(loud, processed, r)
            for i, feats in enumerate(self.wakes.features.process_streaming(loud)):
                self.wakes.score_wake(i, feats, quiet_feats, fresh_feats, voiced, talking, probe)
            now = time.monotonic()
            if talking:
                self.talked_at = now
            # While it talks it is already awake: everything the mic hears goes to the
            # brain, which decides whether the speaker said anything that needs it to stop.
            ear = self.state.linked and not self.state.listening and not self.state.voice_muted \
                and (self.state.always or now - self.talked_at < EAR_HANG_S)
            if ear != self.state.ear_on:
                self.state.ear_on = ear
                batch = bytearray()
                self.loop.call_soon_threadsafe(self.link.ear_state, ear)
            if self.state.listening or ear:
                batch += self.injection.injected.popleft() if self.injection.injected and self.state.listening else sent
                if len(batch) >= FRAME * 2 * 2:   # 20 ms per websocket frame
                    data, batch = bytes(batch), bytearray()
                    self.loop.call_soon_threadsafe(self.link.forward, data, ear)
            elif batch:
                batch = bytearray()
