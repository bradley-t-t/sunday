#!/usr/bin/env python3
"""Splitting a request into parts that are worked on at the same time.

Every request he makes is judged, as it starts being answered, for whether it is really
several separate things ("What's the weather in Denver, is my site up, and start a job to fix
the footer"). One thing is answered whole. Several go to parts of their own, each answered on
its own session side by side, so the slowest part sets the wait instead of the sum of them.

The judge comes in two steps, so a plain request costs nothing:

- Code first (maybe_several): a short request with no joining word in it ("and", "also",
  "then", a second question) is one thing, judged in no time and never sent to a model.
- Anything else goes to a small model on a warm spare (Splitter), with SPLIT_PROMPT (split_prompt.txt). It answers
  ONE for one thing, seen on its first word, or the parts, one line each in his own words,
  carrying what it needs from the rest. Code checks what comes back (parse,
  grounded): two to four parts, each an "ask" (a question, a check, a quick action) or a
  "work" (real work that takes minutes, which becomes a background job), none adding words he
  never said. Anything else, or no answer within JUDGE_TIMEOUT, is one thing.

The judge runs beside the answer, never in front of it: the agent and the quick voice start on
the whole request at the same moment, and a split only takes over while nothing has been said
and nothing has been done.

    SplitService.py try "<request>"   the whole judge on one request, model included
"""

import asyncio
import json
import logging
import re
import sys
import time

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from services.claude_sessions import ClaudeCLIService as claude_cli
from services.answers import FastAnswerService as fast
from utils.spoken_forms.SpokenFormUtility import cap
from constants.servers.ServerConstants import HAIKU_DATED
from utils.files.FileUtility import prompt_text
from utils.environments.EnvironmentUtility import env_float, env_str

log = logging.getLogger("voice")

MAX_PARTS = 4
JUDGE_TIMEOUT = env_float("VOICE_SPLIT_TIMEOUT", 4)

SPLIT_PROMPT = prompt_text("split_prompt.txt")

# What runs a request past the model: a word that joins two requests, a second question, or
# enough words to hold two. Without one of these it is one thing.
_LEAD = re.compile(r"^(?:(?:hey|ok(?:ay)?|so|um|uh|and)[,.!]?\s+)*(?:sunday[,.!]?\s*)*(?:(?:and|so|also)\s+)*", re.I)
_JOINS = re.compile(r"\b(?:and|also|plus|then|as well|after that|while you'?re at it|at the same time)\b|[;&]"
                    r"|\?\s*\w", re.I)
LONG_WORDS = 14


def plain(heard: str) -> str:
    return fast._plain(heard)


def maybe_several(heard: str) -> bool:
    """Whether the request might hold more than one thing (so the model judges it)."""
    words = _LEAD.sub("", plain(heard))
    n = len(words.split())
    if n < 5:
        return False
    return n >= LONG_WORDS or bool(_JOINS.search(words))


# Words a part may use that the speaker did not say: the ones it takes to make a part a request of its
# own ("What's the weather in Austin?" from "...and Austin").
_FREE = set("""what whats is are was were the a an of in on at to for and or my me i you your it its
this that there their them they he she his her how who when where why which can could would will
please tell check start job jobs today tonight tomorrow right now also too do does did any some
up down off set turn get give find look show about with from by be been has have had just""".split())


def _words(text: str) -> list:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", (text or "").lower())


def grounded(parts: list, heard: str) -> bool:
    """Every part says only what the speaker said: at most two words of it that are not the speaker's, besides the
    words any request is made of."""
    his = set(_words(heard))
    his |= {w.split("'")[0] for w in his}
    for p in parts:
        new = [w for w in _words(p["text"]) if w not in his and w.split("'")[0] not in his and w not in _FREE]
        if len(new) > 2:
            return False
    return True


_NONE = re.compile(r"^\W*one\b", re.I)
_LINE = re.compile(r"^\W*(ask|work)\s*:\s*(.+?)\s*$", re.I)
_JOB_ASK = re.compile(r"^(?:(?:please|can you|could you)\s+)?(?:start|run|kick off|spin up)\s+(?:a|the|another)\s+"
                      r"(?:background\s+)?job\s*(?:to|that|which|for|:)?\s*", re.I)


def parse(text: str) -> list:
    """The parts the judge wrote, one "ask: ..." or "work: ..." line each, or [] for ONE or for
    anything that isn't two to four good parts."""
    if _NONE.match(text or ""):
        return []
    out = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        m = _LINE.match(line)
        if not m:
            return []
        said, do = plain(m.group(2)).strip('"'), m.group(1).lower()
        if fast.asks_job(said):
            # "Start a job to ..." in the speaker's words is work, whatever the judge called it.
            do, said = "work", _JOB_ASK.sub("", said, count=1)
            said = cap(said)
        if not said or len(said) > 400:
            return []
        out.append({"do": do, "text": said})
    if not 2 <= len(out) <= MAX_PARTS or len({p["text"].lower() for p in out}) < len(out):
        return []
    return out


_HOW_MANY = {2: "both", 3: "all three", 4: "all four"}


def opening_line(parts: list) -> str:
    """What is said as the parts start, written by code from how many there are and what kind,
    so it can say nothing untrue: no part's answer is known yet."""
    n, work = len(parts), sum(p["do"] == "work" for p in parts)
    if work == n:
        return f"Starting {_HOW_MANY.get(n, 'all the')} jobs."
    if work:
        return "Starting the job, and doing the rest at the same time." if work == 1 else \
            "Starting the jobs, and doing the rest at the same time."
    return f"Doing {_HOW_MANY.get(n, 'them all')} at once."


def part_request(part: dict) -> str:
    """A part as its own session is asked it: work as a job started in so many words."""
    return part["text"] if part["do"] == "ask" else f"Start a job: {part['text']}"


class Splitter:
    """The model half of the judge: a small model with no tools on a warm, reusable spare."""

    def __init__(self, model: str, count: int = 1, reuse: int = 4):
        self.spares = claude_cli.Spares.judge(model, SPLIT_PROMPT, count=count, max_age=900, reuse=reuse,
                                              warm="HE SAID:\nTurn the kitchen lights off.")

    async def judge(self, heard: str, timeout: float = JUDGE_TIMEOUT) -> dict:
        """{"parts": [...] or [], "by": "code"|"model", "ms", "why"}. Never raises: a judge that
        fails or runs out of time leaves the request whole."""
        t0 = time.monotonic()
        words = plain(heard)
        if not maybe_several(words):
            return {"parts": [], "by": "code", "ms": 0, "why": "one thing"}

        def early(text):
            return bool(_NONE.match(text))
        try:
            out = await asyncio.wait_for(self.spares.run(f"HE SAID:\n{words}", early), timeout)
        except Exception as e:
            if not isinstance(e, (asyncio.TimeoutError, RuntimeError)):
                log.exception("the split judge failed; the request stays whole")
            return {"parts": [], "by": "model", "ms": int((time.monotonic() - t0) * 1000),
                    "why": f"no verdict: {type(e).__name__}: {e}"[:200]}
        raw = out["text"].strip()
        parts = [] if out["stopped"] else parse(raw)
        why = "one thing" if not parts and (out["stopped"] or _NONE.match(raw)) else raw[:200]
        if parts and not grounded(parts, words):
            parts, why = [], "parts with words he never said: " + raw[:160]
        return {"parts": parts, "by": "model", "ms": int((time.monotonic() - t0) * 1000), "why": why}




async def _try(requests: list, model: str) -> int:
    s = Splitter(model, reuse=8)
    await s.spares.fill()
    for r in requests:
        got = await s.judge(r)
        print(json.dumps({"heard": r, **got}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "try":
        sys.exit(asyncio.run(_try(sys.argv[2:], env_str("VOICE_QUICK_MODEL", HAIKU_DATED))))
    print(__doc__)
    sys.exit(2)
