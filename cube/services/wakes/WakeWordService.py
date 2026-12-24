"""The wake word and the stop word: which feed each model hears, and what sets them off."""
import time
from collections import deque

import numpy as np
from pymicro_wakeword import MicroWakeWord, MicroWakeWordFeatures

from services.audio.CubeAudioService import HOME, log

# Frames of audio before the wake (1.5 s), sent with it for the speaker check along with
# echo figures, so the brain can tell when the cube woke on its own voice.
PREROLL_FRAMES = 150
REARM = 0.5                 # under this the wake word is not near "sunday" (the near-miss log's own bar)
FRESH_S = 3.0               # a fresh wake model hears this long after its speaker goes quiet (mic_thread)


def probability(model) -> float:
    """How sure a wake model is, over the frames it scores together."""
    probs = model._probabilities
    return sum(probs) / len(probs) if probs else 0.0


class WakeWords:
    """Scores every frame on the mic's thread. on_wake_word and on_stop_word are called on the event loop."""

    def __init__(self, cfg, state, speaker, sound, echo, injection, tflite):
        self.cfg = cfg
        self.state = state
        self.speaker = speaker
        self.sound = sound
        self.echo = echo
        self.injection = injection
        self.loop = None
        self.on_wake_word = None
        self.on_stop_word = None
        # One wake model per feed, always running: a single model switched between feeds stays tuned to
        # its own voice and misses "sunday" right after it speaks. self.wake is the one in use.
        self.wake_loud = MicroWakeWord.from_config(HOME / "wake" / f"{self.cfg['wake_word']}.json", tflite)
        self.wake_quiet = MicroWakeWord.from_config(HOME / "wake" / f"{self.cfg['wake_word']}.json", tflite)
        self.wake_loud.probability_cutoff = self.cfg["speaking_wake_cutoff"]
        self.wake_quiet.probability_cutoff = self.cfg["wake_cutoff"]
        self.wake = self.wake_quiet
        # Once its own voice stops, the quiet-room model may still hold a score it gave that voice:
        # it decides nothing until its score has fallen under REARM, so only a new word wakes it.
        self.quiet_armed = True
        # The stock "stop" model fires at 0.5, which the cube's own voice can reach
        # through the echo canceller; this copy asks for 0.85.
        self.stop_word = MicroWakeWord.from_config(HOME / "wake" / "stop.json", tflite)
        self.features = MicroWakeWordFeatures()          # the raw cancelled feed, for wake_loud and the stop word
        self.features_quiet = MicroWakeWordFeatures()    # the denoised feed, for wake_quiet
        # A third model starts fresh each time the speaker goes quiet: one that heard its own last
        # words stays deaf to "sunday" for most of a second. It runs for FRESH_S.
        self.wake_fresh = MicroWakeWord.from_config(HOME / "wake" / f"{self.cfg['wake_word']}.json", tflite)
        self.features_fresh = None
        self.fresh_until = 0.0
        self.ref_was = False
        self.wake_model = self.wake_quiet    # the model whose score a wake reports
        self.cooldown_until = 0.0
        self.stop_cooldown_until = 0.0
        self.near_peak = 0.0
        self.levels = deque(maxlen=100)   # dBFS of the last second of what the wake word hears
        self.wake_level = -90.0
        self.wake_prob = 0.0
        self.recent = deque(maxlen=PREROLL_FRAMES)   # the last 1.5 s of what the brain would be sent
        self.wake_pcm = b""              # the wake word, as heard
        self.wake_echo = None            # how much of it its own speaker explains

    def choose_feed(self, loud, processed, r):
        """Which feed the wake word hears this frame: (raw?, probe sound, quiet model's features, fresh
        model's). `r` is the loopback's power."""
        # The raw feed decides while speech is queued; the tail and its echo go to the denoised feed,
        # so it never wakes on its own last word. The quiet model re-arms only past REARM.
        voiced = self.speaker.busy()
        self.wake_loud.probability_cutoff = self.cfg["speaking_wake_cutoff"]
        self.wake_quiet.probability_cutoff = (self.cfg["playing_wake_cutoff"] if self.state.computer_playing
                                              else self.cfg["wake_cutoff"])
        self.wake = self.wake_loud if voiced else self.wake_quiet
        # Quiet, the denoised and auto-gained audio is what the wake model hears
        # best; only while its own voice is in the room does the raw cancelled feed beat it.
        heard = loud if voiced else processed
        x = np.frombuffer(heard, "<i2").astype(np.float32)
        self.levels.append(10 * np.log10(float(np.square(x).mean()) / 1073741824.0 + 1e-12))
        probe = self.injection.probe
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
            # It is saying "Sunday" or "stop" itself right now; that isn't the speaker.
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
            if fired and (now <= self.cooldown_until or self.state.listening):
                probe["blocked"] = "listening" if self.state.listening else "cooldown"
            if now > probe["until"]:
                # A test's sound: how close the wake word came, whether or not it fired.
                self.injection.probe = None
                log(f"{'probe' if probe.get('dry') else 'injected sound'}: wake peak {probe['peak']:.2f} "
                    f"(cutoff {self.wake.probability_cutoff:.2f})"
                    f"{', fired' if probe['fired'] else ''}"
                    f"{' but ' + probe['blocked'] if probe.get('blocked') else ''}, "
                    f"{'+'.join(sorted(probe['feeds']))} feed, loudest {probe['db']:.0f} dBFS"
                    f"{', listening' if self.state.listening else ''}")
            elif probe.get("dry"):
                return          # a dry probe never wakes or stops it
        if fired and now > self.cooldown_until and not self.state.listening:
            self.cooldown_until = now + 1.5
            self.wake_level = max(self.levels) if self.levels else -90.0
            self.wake_pcm = b"".join(self.recent)
            self.wake_echo = self.echo.echo_report()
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

    def track_near_miss(self, fired: bool, talking: bool):
        """Log a "sunday" the model nearly took, so a missed wake shows how close it came."""
        p = probability(self.wake)
        if fired:
            self.near_peak = 0.0
        elif p > self.near_peak:
            self.near_peak = p
        elif p < 0.2 and self.near_peak >= 0.5:
            log(f"near miss {self.near_peak:.2f} (cutoff {self.wake.probability_cutoff:.2f}"
                f"{', talking' if talking else ''}{', listening' if self.state.listening else ''})")
            self.near_peak = 0.0
