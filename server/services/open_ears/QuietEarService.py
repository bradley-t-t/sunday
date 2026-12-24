"""Always listening on one device: the open ear while nothing is said."""

import numpy as np

from constants.voices.VoiceConfig import AUDIO_GATE, log, MIC_SETTLE, OVER_END_SILENCE, OVER_MAX, RATE, spawn, SPEAKER
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import computer_playing, cubes, speakers
from services.dictations.HouseDictationService import dictating
from services.modes import TalkModeService as talk
from services.modes.AlwaysDeviceService import always_state, listen_always
from services.speakers.WhoseVoiceService import not_his_line, speaker_score
from services.voices.VoiceModelService import new_vad, voiceprint

ALWAYS_PAD = 0.4             # kept from before the speech it heard, so the first word is whole
ALWAYS_SCORE_S = 1.0         # heard this much, its voice is scored before anything else is spent on it


class QuietEar:
    """Weighs speech heard while quiet, and opens a listen for it."""

    def __init__(self, cube):
        self.cube = cube
        self.idle_vad = None           # the speech detector on what the open ear hears while quiet
        self.idle_base = 0             # the sample idle_vad counts from
        self.idle_heard = None         # speech it is weighing before listening to it: {start, busy, score}
        self.idle_skip = False         # speech plainly not the owner's: passed over until it stops

    def idle_ok(self) -> bool:
        """Whether this device's open ear is always listening now: it is the chosen device and nothing else
        talks or listens. While a computer plays sound, it needs its name."""
        if always_state["dev"] is not self.cube or not listen_always.on or mute.muted or self.cube.hw_muted or dictating() \
                or self.cube.over_seg is not None or self.cube.vad is not None:
            return False
        if any(d.is_talking() for d in speakers()) or any(c.vad is not None for c in cubes if c is not self.cube):
            return False
        return not (AUDIO_GATE and computer_playing())

    def idle_audio(self, samples: np.ndarray) -> bytes | None:
        if not self.cube.open_ear.over_idle:
            self.cube.open_ear.over_idle, self.idle_heard, self.idle_skip = True, None, False
            self.idle_vad = new_vad()
            self.idle_base = self.cube.open_ear.over_n - len(samples)
        vad = self.idle_vad
        vad.accept_waveform(samples)
        ended = False
        while not vad.empty():
            vad.pop()
            ended = True
        if self.idle_skip:
            if ended or not vad.is_speech_detected():
                self.idle_skip, self.idle_heard = False, None
            return None
        h = self.idle_heard
        if h is None:
            if not vad.is_speech_detected():
                return None
            self.idle_heard = h = {"start": self.idle_base + vad.current_segment.start, "busy": False, "score": None,
                                   "done": False}
        if h["done"]:
            if h["score"] is not None and h["score"] < not_his_line(self.cube):
                log.info("always listening on %s: a voice scoring %.2f, plainly not his: passed over",
                         self.cube.device, h["score"])
                self.idle_skip, self.idle_heard = True, None
                return None
            return self.idle_listen(h["start"])
        if not h["busy"] and (ended or self.cube.open_ear.over_n - h["start"] >= ALWAYS_SCORE_S * RATE):
            if not (SPEAKER and voiceprint.enforcing):
                return self.idle_listen(h["start"])
            # Whose voice, before anything is spent on reading it: the recognizer, the judge.
            h["busy"] = True
            spawn(self.idle_score(h, self.cube.open_ear.over_clip(h["start"], self.cube.open_ear.over_n)))
        return None

    async def idle_score(self, h: dict, audio: np.ndarray):
        try:
            h["score"] = (await speaker_score(audio)).get("score")
        except Exception:
            log.exception("always listening: the speaker check failed")
        h["done"] = True

    def idle_listen(self, start: int) -> bytes:
        """Open a listen for what always listening heard, as a follow-up window: the words decide
        whether it was said to Sunday. Returns the audio from just before the speaker began."""
        first = self.cube.open_ear.over_audio[0][0] if self.cube.open_ear.over_audio else 0
        frm = max(start - int(ALWAYS_PAD * RATE) - MIC_SETTLE, first)
        clip = self.cube.open_ear.over_clip(frm, self.cube.open_ear.over_n)
        self.cube.open_ear.over_idle, self.idle_vad, self.idle_heard, self.idle_skip = False, None, None, False
        # The open ear's detector starts afresh after the listen, whatever happens then.
        self.cube.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
        self.cube.open_ear.over_base = self.cube.open_ear.over_n
        self.cube.wake_info, self.cube.preroll, self.cube.barge, self.cube.checks.duck_later = None, None, None, []
        self.cube.mic.open_mic(followup=True, idle=True)
        log.info("always listening on %s: speech %.1f s in, listening to it", self.cube.device, (self.cube.open_ear.over_n - start) / RATE)
        return talk.pcm16(clip)

    def drop_idle(self, why: str):
        """A listen always listening opened, given up for a wake elsewhere that has the speaker."""
        if self.cube.idle and self.cube.vad is not None:
            log.info("always listening on %s: listen given up (%s)", self.cube.device, why)
            self.cube.vad, self.cube.idle = None, False
