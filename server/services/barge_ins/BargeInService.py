#!/usr/bin/env python3
"""Barge-in: what to do with what he said while Sunday was talking.

A wake or follow-up while Sunday talks never cuts it off by itself. The device keeps
playing, ducked, while he speaks, and once his words are transcribed this decides:

  stop      an explicit stop ("stop", "quiet", "hold on", "never mind", ...): silence, no answer
  redirect  a correction of the very thing being said ("no, I meant...", "not that one",
            "wrong site"), or a stop word followed by a new ask: cut it off and answer him
  continue  anything else is a separate request: let the current speech finish, then
            answer this after it

Heard with no wake word (the open ear while it talks), he may not be talking to Sunday at
all, and the mic also writes down Sunday's own voice a little wrong, so the bar is higher:
an obvious stop stops it, a plain correction redirects it, and anything else is continue,
which there means it is never answered. Only words that could be a stop or a correction go
to the judge, told that he may be talking to someone else; everything else is continue at once.

First, anything in the transcript that is Sunday's own words coming back through the mic
is taken out: the echo canceller leaves enough of its voice for the recognizer to write
down, and its own sentences must never be taken as his. Both sides are compared in one
spoken form ("28" is "twenty eight", "7 o'clock" is "seven o clock", "3:47" is "three forty
seven"). A transcript that is mostly that, or whose leftover is a few words it said, is
dropped whole (own_voice): never answered, never acknowledged. A regex then decides the
clear cases at no cost, and the rest goes to a Haiku judge started ahead of time. A judge
that fails or times out falls back to "continue": Sunday keeps talking unless he obviously
asked it not to.

    BargeInService.py check "<his words>" [--saying "<what Sunday was saying>"] [--question "<what it was answering>"]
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
from constants.profiles import OwnerConfig as owner_config
from constants.servers.ServerConstants import LOG_FORMAT
from utils.files.FileUtility import prompt_text
from utils.texts.TextUtility import sentences
from utils.commands.CommandUtility import cli_pairs
from utils.barge_ins.BargeInPhraseUtility import (  # noqa: F401
    ACK_ONLY, CORRECTION_CUE, EARLY_STOP, PLAIN_STOP, REDIRECT, STOP, has_cue, is_request, may_want_sunday,
    regex_decision)
from utils.barge_ins.OwnVoiceUtility import (  # noqa: F401
    ECHO_LEFT, FUZZY_DROP_MIN, FUZZY_ECHO, his_tail, his_words, own_voice, sounds_like_said, strip_echo)
from utils.spoken_forms.ComparedWordUtility import ORDINAL_MARK, compared_words, word_count  # noqa: F401

_render = owner_config.render
log = logging.getLogger("voice")

# Its name, which it cannot have said itself when it was not saying it: the speaker calling it.
_NAME = re.compile(r"\bsunday\b", re.I)

JUDGE_PROMPT = _render(prompt_text("barge_judge_prompt.txt"))

UNADDRESSED = prompt_text("barge_unaddressed_prompt.txt")


judge, JUDGE_TIMEOUT = claude_cli.judge_from_env("VOICE_BARGE_", JUDGE_PROMPT, timeout=4, spares=1)


def _parse(out: str) -> dict:
    v = claude_cli.first_json(out)
    decision = str(v.get("decision", "")).lower()
    if decision not in ("stop", "redirect", "continue"):
        raise ValueError(f"bad decision {decision!r}")
    return {"decision": decision, "why": str(v.get("why", ""))[:200]}


async def decide(heard: str, saying: str = "", question: str = "", addressed: bool = True,
                 recent: str = "", strict: bool = False) -> dict:
    """{"decision": stop|redirect|continue, "reason", "by": echo|regex|judge|fallback, "ms", "text", "echo"}.
    addressed=False or strict (woke on its own voice): only a plain stop or correction acts."""
    t0 = time.monotonic()
    v = await _decide(heard, saying, question, t0, addressed, recent, strict)
    if v["decision"] == "redirect" and v["by"] == "judge" and not has_cue(v.get("text") or heard):
        # A judge reads a statement that contradicts Sunday as a correction, and its own voice
        # misheard is exactly that. A redirect needs the words to say so.
        v = {**v, "decision": "continue", "by": "regex",
             "reason": f"no correction in the words (the judge said redirect: {v['reason']})"}
    return v


async def _decide(heard: str, saying: str, question: str, t0: float, addressed: bool = True,
                  recent: str = "", strict: bool = False) -> dict:
    mine, echoed = strip_echo(heard, saying)
    own = own_voice(heard, " ".join(x for x in (recent, saying) if x))
    # "Sunday" left once its own words are out, when it was not saying its name, is the speaker calling
    # it right after a line it woke on itself ("One more time. Sunday."), not echo.
    called = bool(_NAME.search(mine)) and not _NAME.search(f"{recent} {saying}")
    if not called and (own or (echoed and word_count(mine) < ECHO_LEFT and not STOP.match(" ".join(mine.split())))):
        why = own["why"] if own else f"{echoed} words"
        return {"decision": "continue", "reason": f"only its own voice coming back through the mic ({why})",
                "by": "echo", "ms": 0, "text": "", "echo": own["matched"] if own else echoed}
    plain = " ".join(heard.split())
    if not (STOP.match(plain) or any(STOP.match(s) or PLAIN_STOP.match(s) for s in sentences(plain))
            or REDIRECT.search(plain)):
        share, like = sounds_like_said(heard, " ".join(x for x in (recent, saying) if x))
        if share >= FUZZY_ECHO:
            if not is_request(plain) and not called and len(compared_words(heard)) >= FUZZY_DROP_MIN:
                return {"decision": "continue", "by": "echo", "ms": 0, "text": "", "echo": word_count(heard),
                        "reason": f"only its own voice, misheard: {share:.0%} of it sounds like {like!r}"}
            return {"decision": "continue", "by": "regex", "ms": 0, "text": mine, "echo": echoed,
                    "reason": f"sounds like what it was saying ({share:.0%} like {like!r}), so it never cuts"}
    heard = mine
    base = {"text": heard, "echo": echoed}
    if strict:
        text = " ".join(heard.split())
        if STOP.match(text) or any(STOP.match(s) or PLAIN_STOP.match(s) for s in sentences(text)):
            return {"decision": "stop", "reason": "explicit stop", "by": "regex", "ms": 0, **base}
        if REDIRECT.search(text):
            return {"decision": "redirect", "reason": "explicit correction", "by": "regex", "ms": 0, **base}
        return {"decision": "continue", "by": "regex", "ms": 0, **base,
                "reason": "woke on its own speech, and not plainly a stop or a correction"}
    if not addressed:
        if any(STOP.match(s) for s in sentences(heard)):
            # A stop said on its own, even run together with something else the mic caught.
            return {"decision": "stop", "reason": "explicit stop", "by": "regex", "ms": 0, **base}
        if ACK_ONLY.match(" ".join(heard.split())):
            return {"decision": "continue", "reason": "only an acknowledgement", "by": "regex", "ms": 0, **base}
        if not (may_want_sunday(heard) or CORRECTION_CUE.search(heard)):
            return {"decision": "continue", "reason": "nothing in it is a stop or a correction", "by": "regex",
                    "ms": 0, **base}
    hit = regex_decision(heard)
    if hit and (addressed or hit[0] != "redirect"):
        return {"decision": hit[0], "reason": hit[1], "by": "regex", "ms": 0, **base}
    case = (f"SUNDAY WAS ANSWERING: {question or '(an announcement, not a question)'}\n\n"
            f"SUNDAY WAS SAYING: {saying[-600:] or '(unknown)'}\n\nHE SAID: {heard}"
            + ("" if addressed else "\n\n" + UNADDRESSED))
    try:
        v = _parse(await asyncio.wait_for(judge.ask(case), JUDGE_TIMEOUT))
        return {"decision": v["decision"], "reason": v["why"] or "judge", "by": "judge",
                "ms": int((time.monotonic() - t0) * 1000), **base}
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        log.error("barge judge failed after %d ms (%s: %s); not stopping", ms, type(e).__name__, e,
                  exc_info=not isinstance(e, (asyncio.TimeoutError, RuntimeError)))
        return {"decision": "continue", "reason": f"judge failed ({type(e).__name__}), so not stopping",
                "by": "fallback", "ms": ms, **base}


async def _check_cli(argv):
    heard, saying, question = argv[0], "", ""
    for flag, value in cli_pairs(argv[1:]):
        if flag == "--saying":
            saying = value
        elif flag == "--question":
            question = value
    print(json.dumps(await decide(heard, saying, question)))
    judge.close()


def run_cli(check, doc):
    """The command line of a judge: `check <text> ...`, else its doc."""
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    if sys.argv[1:2] == ["check"] and len(sys.argv) > 2:
        asyncio.run(check(sys.argv[2:]))
    else:
        sys.exit(doc)


if __name__ == "__main__":
    run_cli(_check_cli, __doc__)
