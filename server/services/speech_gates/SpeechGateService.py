#!/usr/bin/env python3
"""The speech gate: every answer and announcement is checked against Sunday's speaking
rules before it is said. The rules in system_prompt.md are background for the model;
this is what enforces them.

  A  giving up without having tried another route
  B  asking him to type, read a screen, or use a chat or keyboard (saying a canvas that was
     actually sent is on his screen is not asking him anything)
  C  speaking as something other than the one assistant (chats, sessions, agents, the desk)
  D  stating as done or live something that is still in progress
  E  stating a fact no live check in this turn backs: every fact needs a source read now,
     and a transcript, a note, an earlier answer or a failed lookup is never one
  F  reading out machine text: an error line, a stack trace, an exit code, a path

F is decided in code (spoken.machine). For the rest, a regex prefilter clears ordinary
speech in microseconds; a reply that states anything at all is judged on E, so only an
acknowledgement or a question back skips the judge. What it flags goes to a Haiku judge
started ahead of time. A judge whose JSON is malformed is read leniently and asked once
more; an error or timeout after that fails open and says so loudly.

    SpeechGateService.py check "<text>" [--question Q] [--active "label"]...
"""

import asyncio
import itertools
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from services.claude_sessions import ClaudeCLIService as claude_cli
from services.answers import FastAnswerService as fast
from constants.profiles import MTOAConfig as mtoa_config
from utils.spoken_forms import SpokenFormUtility as spoken  # machine text: rule F
from constants.servers.ServerConstants import LOG_FORMAT
from utils.files.FileUtility import prompt_text
from utils.texts.TextUtility import sentences
from utils.commands.CommandUtility import cli_pairs

_render = mtoa_config.render
log = logging.getLogger("voice")


def _render_all(table):
    return {key: _render(value) for key, value in table.items()}


# A judge that has not answered by then is asked again on a second spare, and the first verdict
# back is the one kept.
JUDGE_HEDGE = float(os.environ.get("VOICE_GATE_HEDGE", "1.6"))
# "ok" comes first in the verdict (the judge often fences it as ```json), so a passing verdict is
# read as soon as it is written, without waiting for the sentence of why after it.
_OK_SO_FAR = re.compile(r'^\s*(?:```(?:json)?\s*)?\{\s*"verdict"\s*:\s*"ok"', re.I)
_OK = '{"verdict": "ok", "rule": "", "why": ""}'
ALWAYS_JUDGE = os.environ.get("VOICE_GATE_ALWAYS", "0") == "1"

RULES = _render_all({
    "A": "giving up: it declines, defers or says it can't, without having tried another route",
    "B": "asking {him} to type, read a screen, or use a chat, app or keyboard, when {he} answers by voice",
    "C": "talking about chats, sessions, agents, the desk or relaying, as if something other than {assistant} did the work",
    "D": "stating as done, live or working something that is still in progress",
    "E": ("stating a fact no live check in this turn backs, from a transcript, a note, an earlier answer, a "
          "failed lookup or nothing at all"),
    "F": "reading out machine text: an error line, a stack trace, an exit code or a path",
})

# ---------------------------------------------------------------- prefilter

_A = re.compile(
    r"\b(?:can(?:no|')?t|cannot|could(?:n'?t| not)|unable|not able|isn'?t (?:working|available|responding|loading)|"
    r"not (?:working|available|responding|loading|reachable|connected)|(?:doesn'?t|won'?t|didn'?t) (?:work|load|connect|go through)|"
    r"unavailable|unreachable|offline|(?:has |have |had |was |got )?(?:dropped|disconnected|timed out|failed|broken|down)\b|"
    r"don'?t have (?:access|a way|permission|the)|no (?:access|way to|connection)|lost (?:the )?(?:connection|access)|"
    r"(?:try|ask|check) (?:again )?(?:later|back)|later on|for now|right now|at the moment|not yet|haven'?t been able|"
    r"(?:you'?ll|you will|you'd|you) (?:need|have|want) to|I'?m afraid|unfortunately|sorry)\b", re.I)
_B = re.compile(
    r"\b(?:type|typing|typed|keyboard|screen|click|tap|window|popup|pop-up|chat|message (?:box|window)|"
    r"(?:read|look at|check|open) (?:it |that |this )?(?:on|in) (?:the |your )|in the (?:app|browser|terminal)|"
    r"text (?:me|it|back)|write (?:back|in)|reply (?:in|there|with)|paste|enter (?:yes|it|the))\b", re.I)
_C = re.compile(
    r"\b(?:chats?|sessions?|agents?|subagents?|the desk|sunday desk|desk|relay\w*|helpers?|assistants?|claude|"
    r"(?:pass|passed|passing|hand|handed|handing|sent|send|forward\w*)(?: it| that| this| them)? (?:on|along|off|over|to)|"
    r"(?:told|asked|got|had|let) (?:it|them|the other)|it'?s (?:working|on it|doing|handling)|they'?re (?:working|on it|doing|handling)|"
    r"another (?:copy|instance|one of me)|the other (?:one|copy|instance)|copy of me|worker|bot|background (?:job|task|work))\b", re.I)
_D = re.compile(
    r"\b(?:done|finished|complete[d]?|live|deployed|shipped|released|published|working|works|fixed|now|ready|"
    r"set up|all set|sorted|in place|updated|takes? priority|will (?:never|always|now)|never|always|is on|are on|"
    r"went out|sent|merged|landed|resolved|solved)\b", re.I)


# The words rule D allows for unfinished work: "I'm sending it", "I'm working on it", "it hasn't
# gone out yet". They are struck out before the D words are looked for, so the right way
# to describe work underway never needs a judge to clear it.
_D_UNDERWAY = re.compile(
    r"\b(?:(?:I'?m|I am|we'?re|we are|still)\s+(?:still\s+)?\w+ing\b(?:\s+on\b)?|"
    r"(?:hasn'?t|haven'?t|isn'?t|aren'?t|wasn'?t|not)\s+(?:been\s+|yet\s+|quite\s+)?\w+(?:\s+(?:out|up|live))?|"
    r"not yet|(?:I'?ll|I will) (?:tell|let) you (?:when|once|as soon as)[^.!?]*)", re.I)


# Saying the detail is on his screen, when a canvas went there with this answer: "the breakdown
# is on your screen", "I've put the steps on your screen". It asks him nothing, so it is struck
# out before the B words are looked for. Only with a canvas actually sent; anything else that
# mentions a screen still goes to the judge, and so does any request left in the sentence.
_NAMED = r"(?!(?:click|tap|type|open|scroll|read|look|press|enter|reply|write|check|select|copy|paste)\b)\w+"
_B_SHOWN = re.compile(
    rf"\b(?:(?:it|that|this|they)(?:'?s|'?re| is| are)|(?:the|your)(?: {_NAMED}){{1,4}} (?:is|are)|(?:I'?ve|I have|I)"
    rf"(?: just| also)? (?:put|pulled|brought|got|shown|showed|showing|putting|pulling)"
    rf"(?: (?:it|that|them|the(?: {_NAMED}){{1,4}}))?"
    r"(?: up)?)(?: all| also| now)?(?: up)? on (?:your|the|his) screens?(?: now)?|\bon (?:your|the) screen now\b", re.I)


# A sentence that states nothing: a question back to him, a greeting or thanks, saying what
# it is doing now, or that it didn't catch him or couldn't check. A reply made only of these
# is cleared on E without a judge; any other sentence is a claim, and a claim is judged.
_STATES_NOTHING = re.compile(
    r"(?:.*\?|(?:hi|hello|hey|good (?:morning|afternoon|evening|night)|thanks|thank you|you'?re welcome|"
    r"no problem|bye|see you)\b.*|I'?m (?:on it|(?:still )?(?:checking|looking|pulling|finding|asking|reading|searching))\b.*|"
    r"I'?ll (?:tell|let) you\b.*|I (?:didn'?t|did not) catch (?:that|what you said|you)\b.*|"
    r"(?:sorry, )?(?:could|can|would) you say (?:that|it) again\b.*|I don'?t know\b.*|"
    r"I couldn'?t (?:check|get|reach|read)\b.*)", re.I)


def states_nothing(text: str) -> bool:
    return all(_STATES_NOTHING.fullmatch(p) for p in sentences(text))


def prefilter(text: str, in_progress=(), rules: str = "ABCDE", shown: str = "") -> list:
    """The rules this text might break. Empty means it is cleared without a judge. `shown` names
    the canvas sent to his screen with this speech, if one was."""
    hits = []
    if "A" in rules and _A.search(text):
        hits.append("A")
    if "B" in rules and _B.search(_B_SHOWN.sub(" ", text) if shown else text):
        hits.append("B")
    if "C" in rules and _C.search(text):
        hits.append("C")
    if "D" in rules and in_progress and _D.search(_D_UNDERWAY.sub(" ", text)):
        hits.append("D")
    if "E" in rules and not states_nothing(text):
        hits.append("E")
    return hits


def rules_for(kind: str) -> str:
    """The rules the Pi judges for each kind of speech. A /say announcement comes from a
    session that holds the whole transcript of the work it reports; this judge sees one
    paragraph and no record of what finished, so it judges A, B and C there and leaves D. E needs the turn's own tools,
    so it is judged on a reply alone: a late answer is a lookup that checked at the source,
    and an announcement reports the work that made it. F, machine text, holds everywhere."""
    return {"announcement": "ABCF", "late answer": "ABCDF"}.get(kind, "ABCDEF")


# ---------------------------------------------------------------- judge

JUDGE_PROMPT = _render(prompt_text("speech_gate_prompt.md"))


judge, JUDGE_TIMEOUT = claude_cli.judge_from_env("VOICE_GATE_", JUDGE_PROMPT, timeout=8, spares=2)


async def _ask(case: str) -> str:
    """The judge's verdict, a passing one as soon as it is written."""
    out = await judge.ask(case, _OK_SO_FAR.match)
    return _OK if _OK_SO_FAR.match(out) else out


async def _ask_hedged(case: str) -> str:
    """_ask(), and once more on a second spare when the first has not answered within
    JUDGE_HEDGE: the first verdict back is kept and the other judge is stopped."""
    return await fast.hedged(lambda: _ask(case), JUDGE_HEDGE, finish_losers=False)


JUDGED = "ABCDE"     # the judge's rules; F is decided in code


LOOKUP_OUT = "a lookup that has not come back: "     # how speech_out.lookups_out names one
# "What day is it?", "What's the date?", "What day of the week is it today?"
DAY_QUESTION = re.compile(r"\bwhat\b[^?.!]*\b(?:day|date)\b|\bwhich day\b", re.I)


def _case(text: str, question: str, tools: list, in_progress: list, kind: str, rules: str = JUDGED,
          shown: str = "", context: str = "", now: float | None = None) -> str:
    parts = []
    judged = "".join(r for r in rules if r in JUDGED)
    if judged != JUDGED:
        skipped = ", ".join(r for r in JUDGED if r not in judged)
        parts.append(f"RULES TO JUDGE: {', '.join(judged)} only. Rule {skipped} does not apply here: this "
                     f"{kind} was already checked against it, with the full record of the work behind it.")
    if context:
        parts.append(f"THE CONVERSATION JUST BEFORE (history, not a source):\n{context}")
    if kind == "reply":
        parts.append(f"HIS QUESTION: {question or '(none)'}")
    else:
        parts.append(f"This is an {kind}: said out of the blue, not in reply to a question."
                     + (f" It is about: {question}" if question else ""))
    if tools:
        parts.append("TOOLS RUN THIS TURN, in order:\n" + "\n".join(f"- {t}" for t in tools[-30:]))
    elif kind == "reply":
        parts.append("TOOLS RUN THIS TURN: none")
    # A lookup still out is a question with no answer yet, not work underway, and its STILL
    # CHECKING is already in TOOLS: listed here it reads as the work being unfinished.
    work = [p for p in in_progress if not p.startswith(LOOKUP_OUT)]
    parts.append("IN PROGRESS: " + ("; ".join(work) if work else "nothing"))
    if "B" in rules:
        parts.append("ON HIS SCREEN: " + (f"a canvas was sent with this speech: {shown}" if shown
                                          else "nothing was sent to his screen with this speech"))
    # The day needs no check, but a judge left to work out the weekday itself gets it wrong.
    # Given only when he asks what day it is: elsewhere the line makes the judge easier on "I'm
    # still working on that" and harder on "last Thursday". The date alone, since a time would
    # contradict a tool's own "read at".
    if now and DAY_QUESTION.search(question):
        parts.append(time.strftime("TODAY (the day needs no check): %A, %B %-d, %Y", time.localtime(now)))
    parts.append(f"SPEECH:\n{text}")
    return "\n\n".join(parts)


def _parse(out: str) -> dict:
    try:
        v = claude_cli.first_json(out)
    except ValueError:
        # Its own JSON broken, most often by a quote left unescaped in "why": the fields are
        # still there to read. With no verdict to read, it is a failure to judge.
        verdict = re.search(r'"verdict"\s*:\s*"(ok|broken)"', out, re.I)
        if not verdict:
            raise
        rule = re.search(r'"rule"\s*:\s*"([A-Za-z]?)"', out)
        why = re.search(r'"why"\s*:\s*"(.*?)"\s*}', out, re.S)
        v = {"verdict": verdict.group(1), "rule": rule.group(1) if rule else "", "why": why.group(1) if why else ""}
    verdict = str(v.get("verdict", "")).lower()
    if verdict not in ("ok", "broken"):
        raise ValueError(f"bad verdict {verdict!r}")
    rule = str(v.get("rule", "")).upper()[:1]
    if verdict == "broken" and rule not in RULES:
        raise ValueError(f"broken with no rule: {out[:120]!r}")
    return {"verdict": verdict, "rule": rule if verdict == "broken" else "", "why": str(v.get("why", ""))[:300]}


async def check(text: str, question: str = "", tools=(), in_progress=(), kind: str = "reply",
                shown: str = "", context: str = "", now: float | None = None) -> dict:
    """{"verdict": "ok"|"broken"|"error", "rule", "why", "by": "code"|"prefilter"|"judge"|"error", "ms", "flags"}.
    shown: the canvas sent to his screen with this speech ("" when none), which is what lets it say so.
    context: the exchanges just before, so the judge knows what he was asking about.
    now: when it is said, for the day the judge is told: the clock's unless a replay gives its own."""
    t0 = time.monotonic()
    tools, in_progress = list(tools), list(in_progress)
    rules = rules_for(kind)
    if "F" in rules and (said := spoken.machine(text)):
        return {"verdict": "broken", "rule": "F", "why": f"it would read out machine text: {said[:120]}",
                "by": "code", "flags": ["F"], "ms": 0}
    flags = prefilter(text, in_progress, rules, shown)
    if not flags and not ALWAYS_JUDGE:
        return {"verdict": "ok", "rule": "", "why": "", "by": "prefilter", "flags": [], "ms": 0}
    case = _case(text, question, tools, in_progress, kind, rules, shown, context, now or time.time())
    out, failures = "", []
    for _ in range(2):
        try:
            out = await asyncio.wait_for(_ask_hedged(case), JUDGE_TIMEOUT)
            v = _parse(out)
        except asyncio.TimeoutError as e:
            failures.append(e)
            break                # its time is spent: asking again would hold the answer twice as long
        except Exception as e:
            # A judge that answered in a form nobody can read is asked once more.
            failures.append(e)
            log.warning("speech gate: unreadable verdict (%s: %s): %r", type(e).__name__, e, out[:300],
                        exc_info=not isinstance(e, (asyncio.TimeoutError, RuntimeError)))
            continue
        if v["verdict"] == "broken" and v["rule"] not in rules:
            # A rule this kind of speech is not judged on here is never a reason to drop it.
            v = {"verdict": "ok", "rule": "", "why": f"rule {v['rule']} not judged here: {v['why']}"[:300]}
        v.update(by="judge", flags=flags, ms=int((time.monotonic() - t0) * 1000))
        return v
    e = failures[-1]
    ms = int((time.monotonic() - t0) * 1000)
    log.error("SPEECH GATE FAILED OPEN after %d ms (%s: %s); speaking unchecked: %s",
              ms, type(e).__name__, e, text[:160])
    return {"verdict": "error", "rule": "", "why": f"{type(e).__name__}: {e}"[:300], "by": "error",
            "flags": flags, "ms": ms}


# A tool's output that says it failed, whatever its exit code: a lookup piped through `tail` exits
# 0, so a failure like "no indexed chat starts with desk" reads like an answer.
_FAILED = re.compile(
    r"no indexed chat starts with|the desk chat can't be found|Traceback \(most recent call last\)|"
    r"No such file or directory|command not found|Permission denied|Connection refused|"
    r"Could not resolve host|ssh: connect to host|^Error:|Exit code [1-9]|exited with (?:code|status) [1-9]",
    re.M)


def failed(output: str) -> bool:
    return bool(_FAILED.search(output or ""))


# ---------------------------------------------------------------- what to tell Sunday

ROUTES = _render_all({
    "A": ("Solve it another way before answering: `~/voice-assistant/services/facts/FactService.py` for what it lists, "
          "`~/voice-assistant/services/relays/RelayService.py ask desk \"<{his} question>\"` for anything on {his} accounts (mail, calendar, "
          "Teams, GitHub, Figma, Vercel, Stripe), `ssh {desk_ssh}` for {his} Mac, the web, or another tool. Only if "
          "every route truly fails, say in one sentence what you tried and what you are doing next, and start doing it. "
          "If {he} asked how or why something went wrong, tell {him} plainly what went wrong and why."),
    "B": ("{He} answers by voice only. Do that step yourself, or ask {him} for a spoken answer. Never ask {him} to type, "
          "read a screen, click, or use a chat or keyboard. You may say the detail is on {his} screen only when your "
          "answer carries a canvas block."),
    "C": ("You are {assistant}, the one assistant, and all of that work is yours. Say it in the first person, with no "
          "chats, sessions, agents, desk, relaying or anything else doing the work."),
    "D": ("That work is still in progress. If a lookup on it already came back this turn or earlier, answer from "
          "that and do not ask the same thing again; otherwise say it's in progress (\"I'm on it\", \"I'm sending "
          "it\"), never done, live or settled."),
    "E": ("Check it now, at its source, before you say it. `~/voice-assistant/services/facts/FactService.py` lists where each kind of "
          "information lives and reads it live; otherwise go to the system that holds it: the database, the site "
          "itself, the repo, this Pi, {his} Mac over `ssh {desk_ssh}`, `RelayService.py ask desk` for {his} accounts, or the "
          "web. A transcript, a memory note or an earlier answer is never the source. If no check works, say only "
          "that you couldn't check it."),
    "F": ("Say what happened in plain words, the way a person would, with no error text, codes, paths or "
          "commands."),
})


def retry_prompt(verdict: dict, reply: str, in_progress=()) -> str:
    rule = verdict["rule"]
    extra = f" Still in progress: {'; '.join(in_progress)}." if rule == "D" and in_progress else ""
    return (f"SPEECH GATE: your answer was not spoken. It broke rule {rule}, {RULES[rule]}. {verdict['why']}\n\n"
            f"Your answer was: \"{reply.strip()}\"\n\n{ROUTES[rule]}{extra} Then answer his question again. Only your "
            f"new answer will be spoken, under the same rules.")


def final_prompt(verdict: dict, reply: str) -> str:
    return (f"SPEECH GATE: that answer was not spoken either; it broke rule {verdict['rule']}, {RULES[verdict['rule']]}. "
            f"\"{reply.strip()}\"\n\nStart whatever you are doing next on his question now, then reply with one sentence "
            f"only: what you tried and what you are doing next, in the first person, without declining, without "
            f"mentioning chats, sessions, agents or the desk, without asking him to type or read anything, without "
            f"calling anything done that isn't, and without stating anything you didn't check live this turn.")


# Said when every answer broke the rules. It claims nothing: no route tried, no fact, no work
# underway, so it is true whatever the question was.
FALLBACK = "I don't have a straight answer for that yet."


def fallback_line() -> str:
    return FALLBACK


# Said while an answer is looked up, before anything is known, so they carry nothing of his
# question. Taken in turn, so two questions close together don't hear the same one.
FILLERS = ("Let me check.", "One sec.", "Let me look.")
_fillers = itertools.cycle(FILLERS)


def filler_line() -> str:
    return next(_fillers)


def first_sentence(text: str) -> str:
    text = " ".join(text.split())
    m = re.match(r"(.+?[.!?])(?:\s|$)", text)
    return m.group(1) if m else text




async def _check_cli(argv):
    text, question, prog = argv[0], "", []
    for flag, value in cli_pairs(argv[1:], strict=("--question", "--active")):
        if flag == "--question":
            question = value
        elif flag == "--active":
            prog.append(value)
    v = await check(text, question, [], prog)
    print(json.dumps(v))
    judge.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    if sys.argv[1:2] == ["check"] and len(sys.argv) > 2:
        asyncio.run(_check_cli(sys.argv[2:]))
    else:
        sys.exit(__doc__)
