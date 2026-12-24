"""The wake word: the model that listens for it, and the front end each microphone feeds it through."""
import sys
from pathlib import Path

from pymicro_wakeword import MicroWakeWord, MicroWakeWordFeatures

from constants.ears.EarConfig import WAKE_CUTOFF
from services.ears.EarLogService import log

WAKE_DIR = Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parents[2] / "constants" / "wake-words")


class WakeWord:
    def __init__(self):
        self.wake = MicroWakeWord.from_config(WAKE_DIR / "sunday.json")
        self.wake.probability_cutoff = WAKE_CUTOFF
        # One front end per mic: each learns its stream's room level, and a shared one would take
        # the echo left in Sunday's own reply for speech and wake on it.
        self.features = MicroWakeWordFeatures()
        self.vp_features = MicroWakeWordFeatures()
        self.near_peak = 0.0

    def wake_probability(self) -> float:
        probs = self.wake._probabilities
        return sum(probs) / len(probs) if probs else 0.0

    def track_near_miss(self, fired: bool):
        p = self.wake_probability()
        if fired:
            self.near_peak = 0.0
        elif p > self.near_peak:
            self.near_peak = p
        elif p < 0.2 and self.near_peak >= 0.5:
            log(f"near miss {self.near_peak:.2f} (cutoff {self.wake.probability_cutoff:.2f})")
            self.near_peak = 0.0
