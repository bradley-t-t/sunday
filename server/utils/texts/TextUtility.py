"""Text helpers: clock text and splitting into sentences."""

import re
import time


def clock(t: float | None = None) -> str:
    """"3:05 PM" for an epoch time, now when None."""
    return time.strftime("%-I:%M %p", time.localtime(t))


def sentences(text) -> list:
    """Its sentences, each on one line; [] for None."""
    return [s for s in re.split(r"(?<=[.!?])\s+", " ".join((text or "").split())) if s.strip()]
