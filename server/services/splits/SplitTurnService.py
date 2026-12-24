"""Whether a question is several things, and whether the agent's turn can still be let go for them."""

import re

from constants.voices.VoiceConfig import log, QUICK_MODEL, RESPONDER
from services.answers import FastAnswerService as fast
from services.answers.CodeAnswerService import code_answers
from services.answers.TruckAnswerService import truck_intent
from services.pictures.LiveNowService import LIVE_ENTRY
from services.startups.OptionalPartService import split
from utils.environments.EnvironmentUtility import env_flag

# The split judge (SplitService.py): whether a request is several separate things, worked on side by side.
SPLIT = env_flag("VOICE_SPLIT", True)
splitter = split.Splitter(QUICK_MODEL, count=1, reuse=4) if RESPONDER and SPLIT and split is not None else None


def may_split(heard: str, redirect_note: str = "") -> bool:
    """Whether the split judge looks at this: anything a model answers, but not a correction, or
    something code answers on its own (the truck only when it is all that was asked)."""
    return not (splitter is None or redirect_note or (truck_intent(heard) and not split.maybe_several(heard))
                or code_answers(heard))


def split_verdict(qid: str, got: dict, taken: bool, why_not: str = ""):
    if got["by"] == "model":
        log.info("split judge on %s in %d ms: %s%s", qid, got["ms"],
                 " | ".join(f"{p['do']}: {p['text']}" for p in got["parts"]) or got["why"][:160],
                 "" if taken or not got["parts"] else f" (left whole: {why_not})")


def split_refused(collecting, tools: list, starts: int, now_entry: str, said: bool) -> str:
    """Why a split the judge found can't take over now, or "" when it can."""
    if collecting.done():
        return "the answer was already in"
    if said:
        return "an answer had started"
    if not nothing_done(tools, starts, now_entry):
        return "the agent had already started something"
    return ""


_READS = re.compile(r"^(?:Checking|Searching|Reading|Looking)\b")


def nothing_done(tools: list, starts: int, now_entry: str) -> bool:
    """Whether the agent's turn on the whole request can be let go for its parts: every tool it
    has started is known and only reads (the live picture, or one with a "Checking..." line)."""
    ran = [e for e in tools if e != now_entry]
    if starts > len(ran):
        return False         # a tool has started whose command isn't known yet
    return all(e.startswith(LIVE_ENTRY) or _READS.match(fast.waiting_line(e.split(" -> ")[0]) or "") for e in ran)
