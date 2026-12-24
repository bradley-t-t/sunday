#!/usr/bin/env python3
"""Answers that need no model: the time, the date, a sum, a conversion, the weather, a timer.

A model's first word takes seconds to arrive, and some questions have exactly one right
answer that the Pi can work out in well under a millisecond: the clock says what time it
is, the calendar says how many days are left until Thanksgiving, arithmetic and the legal
size of a cup say how many tablespoons are in a quarter of one, and live.json (written by
LivePictureService.py) holds the weather outside. answer() takes what he said and gives back the line to
speak, or None, which leaves the question to the model.

It is conservative on purpose. A wrong instant answer is worse than a slow right one, so
the whole utterance has to be one of these questions, said one of the ways listed here and in
the other Instant* files, with nothing left over: "what time is the meeting", "what's the weather in
Paris" and "add two plus two to my notes" all come back None. The weather is answered only for home,
and only from a reading taken in the last twenty minutes.

Every line is written in words, the way SpokenFormUtility.py would leave it ("It's eight forty-four.",
"About twenty-two point three six."), so the voice reads it exactly as written and the
record holds what was said. A timer comes back with the seconds and the line to say when it
rings; scheduling it, ringing it and cancelling it belong to the caller.

    python3 InstantAnswerService.py say "Sunday, what time is it?"
"""
import json
import logging
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]  # the top of server/
if str(HERE) not in sys.path:  # imported from another directory
    sys.path.append(str(HERE))
from utils.answers.InstantMathUtility import _convert, _math  # noqa: E402
from services.answers.InstantWeatherService import _weather  # noqa: E402
from utils.answers.InstantAnswerUtility import clean  # noqa: E402
from utils.answers.InstantCalendarUtility import _calendar  # noqa: E402
from utils.answers.InstantClockUtility import _time  # noqa: E402
from utils.answers.InstantTimerUtility import _cancel, _timer  # noqa: E402

log = logging.getLogger("voice")

_KINDS = (_cancel, _timer, _time, _calendar, _weather, _convert, _math)


def answer(heard: str, now: float | None = None, data_dir: str | Path | None = None) -> dict | None:
    """{"say", "kind"} when no model is needed, else None. A timer adds "timer": {seconds, line, label?};
    a cancel adds "cancel_timers", "say_if_none" and maybe "label"."""
    try:
        text = clean(heard)
        if not text:
            return None
        now = time.time() if now is None else float(now)
        for kind in _KINDS:
            got = kind(text, now, data_dir)
            if got:
                return got
    except Exception:  # an instant answer only saves time; anything odd goes to the model
        log.exception("instant answer failed; the model answers instead")
        return None
    return None


# "What did you say?" is answered from the turns table: a model asked it goes searching transcripts
# and accounts instead.

_REPEAT = re.compile(r"^(?:sorry |huh |what |pardon )?(?:what did you (?:just )?say|what was it you (?:just )?said|"
                     r"say that again|say it again|repeat that|repeat it|repeat that again|come again)(?: please)?$")
_GOT_MINE = re.compile(r"^(?:did|have) you (?:get|got|receive|received|see|hear|heard) (?:my|the) last "
                       r"(?:message|text|question|thing i said|one)(?: i sent)?$")
REPEAT_WITHIN = 600     # what the speaker can mean by "what did you just say"
MINE_WITHIN = 1800


def _said_text(role: str, text: str) -> str:
    text = re.sub(r"\s*\[(?:interrupted|on the iphone)\]", "", (text or "").strip(), flags=re.I).strip()
    if role == "late":
        text = text.partition(" -> ")[2].strip()
    if not text or text.startswith("[") or text.startswith("("):
        return ""
    return text


def _clip(text: str, words: int = 40) -> str:
    parts = text.split()
    if len(parts) <= words:
        return text
    first = re.match(r"(.+?[.!?])(?:\s|$)", text)
    if first and len(first.group(1).split()) <= words:
        return first.group(1)
    return " ".join(parts[:words]).rstrip(",;:") + "."


def about_talk(heard: str, rows, now: float | None = None) -> dict | None:
    """{"say", "kind"} for a question about the conversation itself, from its rows ((when,
    role, text), oldest first, as whose_voice's turns_since gives them), else None."""
    try:
        text = clean(heard)
        now = time.time() if now is None else float(now)
        rows = list(rows or [])
        if _REPEAT.match(text):
            for at, role, said in reversed(rows):
                if now - at > REPEAT_WITHIN:
                    break
                if role in ("assistant", "said", "late") and (line := _said_text(role, said)):
                    return {"kind": "repeat", "say": line}
            return {"kind": "repeat", "say": "I haven't said anything in the last ten minutes."}
        if _GOT_MINE.match(text):
            mine = [(at, t.strip()) for at, role, t in rows if role == "user" and now - at <= MINE_WITHIN and (t or "").strip()]
            if mine and clean(mine[-1][1]) == text:
                mine.pop()          # the question itself, already in the record
            if mine:
                return {"kind": "got_mine", "say": f"Yes. The last one I got from you was: {_clip(mine[-1][1])}"}
            return {"kind": "got_mine", "say": "Nothing from you has come through in the last half hour."}
    except Exception:  # only saves time; anything odd goes to the model
        log.exception("answer about the conversation failed; the model answers instead")
        return None
    return None


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "say":
        print(json.dumps(answer(" ".join(sys.argv[2:])), indent=2))
        sys.exit(0)
    print(__doc__)
