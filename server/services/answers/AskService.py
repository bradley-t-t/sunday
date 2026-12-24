"""The full answer path as text: the agent, the quick voice and the split judge side by side."""

import asyncio
import re
import time

from constants.voices.VoiceConfig import ASK_LIMIT, FILLER_AFTER, log
from services.actions.TurnFileService import note_turn, turn_who, write_turn
from services.answers import FastAnswerService as fast
from services.answers.AgentAnswerService import brain
from services.answers.CodeAnswerService import by_code
from services.answers.QuickVoiceService import may_race, quick_checked, responder
from services.claude_sessions.AskSessionService import ask_session, ask_sessions, asking
from services.claude_sessions.VoiceSessionService import Claude, shared_context
from services.outputs.SpeechOutService import new_qid
from services.pictures.LiveNowService import with_now
from services.speakers.WhoseVoiceService import stamped
from services.speech_gates.ReplyGateService import gated
from services.splits.SplitTurnService import may_split, split_refused, split_verdict, splitter
from services.startups.OptionalPartService import split
from services.voices.VoiceModelService import voice_rules
from utils.spoken_forms.SpokenFormUtility import brief

PART_HOLD = 1.5      # how long an answer that is back waits for the parts asked before it


def job_started(tools: list) -> bool:
    return any(re.search(r"\bJobService\.py\s+start\b", e) and " -> ERROR" not in e for e in tools)


async def answer_parts(parts: list, heard: str, qid: str, sessions, say) -> list:
    """Answer each part of a split request on its own session; say() gets the opening line at once, then
    answers in asked order (each held up to PART_HOLD). Returns ask_text results in order."""
    base = dict(turn_who.get(qid) or {"source": "typed", "heard": heard})
    # The line first: finding a session for every part can mean starting one.
    await say(split.opening_line(parts), "line", "")
    picked = await sessions(len(parts))

    async def one(i: int, part: dict, thread) -> tuple:
        sub = f"{qid}.{i + 1}"
        text = split.part_request(part)
        note_turn(sub, **{**base, "part": text})
        try:
            return i, await ask_text(text, thread=thread, qid=sub, timing=True, whole=False)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("part %d of %s failed: %s", i + 1, qid, text[:120])
            return i, {"said": "", "unsaid": "", "tools": [], "error": f"{type(e).__name__}: {e}"[:200]}

    tasks = [asyncio.ensure_future(one(i, p, t)) for i, (p, (t, _)) in enumerate(zip(parts, picked))]
    results: list = [None] * len(parts)

    async def said(i: int):
        out = results[i]
        if parts[i]["do"] == "work" and job_started(out.get("tools") or []):
            return
        if (out.get("said") or "").strip():
            await say(out["said"], "answer", out.get("unsaid") or "")
    try:
        pending, ready, unsaid = set(tasks), {}, set(range(len(parts)))
        while unsaid:
            done = set()
            if pending:
                hold = max(0.0, min(ready.values()) + PART_HOLD - time.monotonic()) if ready else None
                done, pending = await asyncio.wait(pending, timeout=hold, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                i, out = t.result()
                results[i] = out
                ready[i] = time.monotonic()
            late = not pending or (bool(ready) and min(ready.values()) + PART_HOLD <= time.monotonic())
            for i in sorted(ready):
                if i != min(unsaid) and not late:
                    break
                del ready[i]
                unsaid.discard(i)
                await said(i)
        return results
    finally:
        for t in tasks:
            t.cancel()
        for thread, pooled in picked:
            if pooled:
                asking.discard(thread)


class Ask:
    """One ask_text: what it has found so far, and when."""

    def __init__(self, heard: str):
        self.t0 = time.monotonic()
        self.heard, self.qid = heard, ""
        self.marks: dict = {}
        self.tools: list = []
        # What the split judge made of it, and what came of each part.
        self.parts, self.part_outs, self.part_said, self.part_unsaid, self.first_part = [], [], [], [], {}


async def ask_text(heard: str, thread: "Claude | None" = None, qid: str | None = None, timing: bool = False,
                   whole: bool = True) -> dict:
    """The full answer path for `heard` as text only: nothing is said, shown or recorded. whole=False
    marks one part of a split request (SplitService.py, answer_parts)."""
    ask = Ask(heard)
    marks, started = ask.marks, {"n": 0}
    own = thread is None
    pooled = own and timing
    if pooled:
        thread, own = await ask_session(), False
    if own:
        thread = Claude()
        thread.folds = False
    qid = qid or new_qid()
    if qid not in turn_who:
        # Recorded so code answers and the action check can read the typed question from here
        # (only localhost reaches /ask).
        note_turn(qid, source="typed", heard=heard)
    ask.qid = qid
    tools, uses = ask.tools, {}

    def follow(kind, delta, writing, answered):
        if kind == "tool":
            started["n"] += 1
        if kind == "tool" and "tool" not in marks:
            marks["tool"] = time.monotonic() - ask.t0

    async def again(prompt: str) -> str:
        return await brain(thread, prompt, qid, tools, uses, follow)
    try:
        # The same race a spoken turn runs: the live picture in front, the quick voice beside the agent.
        question, now_entry = with_now(shared_context(heard))
        if now_entry:
            tools.append(now_entry)
        collecting = asyncio.ensure_future(again(question))
        quick_q = stamped(question)
        quick = asyncio.ensure_future(responder.answer(quick_q)) if may_race(heard) else None
        splitting = asyncio.ensure_future(splitter.judge(heard)) if whole and may_split(heard) else None
        try:
            quick_said = await ask_race(ask, collecting, quick, splitting, quick_q, started, now_entry)
            for t in (quick, splitting):
                if t is not None and not t.done():
                    t.cancel()
            if ask.parts:
                answer = await answer_split(ask, collecting)
            elif quick_said:
                collecting.cancel()
                answer, marks["by"] = quick_said, "quick"
            else:
                answer = await collecting
                marks["brain"] = time.monotonic() - ask.t0
                answer = await gated(answer, heard, tools, qid, again, deadline=ask.t0 + ASK_LIMIT - 1)
                marks["by"] = "code" if qid in by_code else "agent"
        except BaseException:
            collecting.cancel()
            for t in (quick, splitting):
                if t is not None:
                    t.cancel()
            raise
    finally:
        if own and thread.proc and thread.proc.returncode is None:
            thread.proc.kill()
        if own:
            write_turn(thread.name, None)
        if pooled:
            asking.discard(thread)
    return ask_out(ask, answer, timing)


async def ask_race(ask: Ask, collecting, quick, splitting, quick_q: str, started: dict, now_entry) -> str:
    """The quick voice and the split judge beside the agent: the quick answer, "" when it has none.
    What the judge split it into is left in ask.parts."""
    heard, qid = ask.heard, ask.qid
    quick_said = ""
    waiting = {collecting} | ({quick} if quick else set()) | ({splitting} if splitting else set())
    while waiting - {collecting} and not collecting.done():
        done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
        if splitting is not None and splitting in done:
            waiting.discard(splitting)
            got = splitting.result()
            ask.marks["split"] = got["ms"] / 1000
            why_not = split_refused(collecting, ask.tools, started["n"], now_entry, False) if got["parts"] else ""
            split_verdict(qid, got, bool(got["parts"]) and not why_not, why_not)
            if got["parts"] and not why_not:
                ask.parts = got["parts"]
                break
        if quick is not None and quick in done:
            waiting.discard(quick)
            got = quick.result()
            ask.marks["quick"] = got["ms"] / 1000
            if got["text"] and qid not in by_code:
                quick_said = await quick_checked(got["text"], heard, now_entry, qid, got["ms"], message=quick_q)
            if quick_said:
                break
    return quick_said


async def answer_split(ask: Ask, collecting) -> str:
    """The answer to several things asked at once."""
    # The turn on the whole of it is let go; the parts are answered side by side.
    collecting.cancel()

    async def say(text, kind, unsaid):
        if not ask.first_part:
            ask.first_part.update(at=time.monotonic() - ask.t0, text=voice_rules(text, True))
        if kind == "line" and not any(p["do"] == "work" for p in ask.parts):
            return       # a line that covers the wait, not part of the answer
        ask.part_said.append(text)
        if unsaid:
            ask.part_unsaid.append(unsaid)
    ask.part_outs = await answer_parts(ask.parts, ask.heard, ask.qid, ask_sessions, say)
    ask.marks["by"] = "split"
    for o in ask.part_outs:
        ask.tools.extend((o or {}).get("tools") or [])
    return " ".join(ask.part_said)


def ask_out(ask: Ask, answer: str, timing: bool) -> dict:
    """What ask_text gives back."""
    answer_s = time.monotonic() - ask.t0
    if ask.parts:
        # Each part's answer was already cut and kept to the voice's rules by its own ask_text.
        said, unsaid = answer.strip(), " ".join(ask.part_unsaid)
    else:
        said, unsaid = brief(answer.strip(), ask.heard)
    out = {"heard": ask.heard, "said": voice_rules(said, True), "unsaid": voice_rules(unsaid, False) if unsaid else "",
           "tools": ask.tools}
    if ask.parts:
        out["parts"] = [{**p, "said": (o or {}).get("said", ""), "error": (o or {}).get("error")}
                        for p, o in zip(ask.parts, ask.part_outs)]
    if timing and ask.parts:
        out["timing"] = {"first_line_s": round(ask.first_part.get("at", answer_s), 2), "answer_s": round(answer_s, 2),
                         "first_line": ask.first_part.get("text", out["said"]), "by": "split",
                         "steps": {k: round(v, 2) for k, v in ask.marks.items() if k != "by"},
                         "parts": [((o or {}).get("timing") or {}) for o in ask.part_outs]}
    elif timing:
        # The first useful thing a spoken turn says: the answer, or the waiting line it says
        # FILLER_AFTER into a lookup when the answer isn't in by then (SpokenAnswer.filler).
        first_s, first = answer_s, out["said"]
        if fast.asks_job(ask.heard):
            ask.marks["tool"] = 0.0
        if "tool" in ask.marks:
            line = "Getting that started." if fast.asks_job(ask.heard) else \
                next((x for e in ask.tools if (x := fast.waiting_line(e.split(" -> ")[0]))), None)
            at = max(ask.marks["tool"], FILLER_AFTER) + 0.1
            if line and at < answer_s:
                first_s, first = at, line
        out["timing"] = {"first_line_s": round(first_s, 2), "answer_s": round(answer_s, 2), "first_line": first,
                         "by": ask.marks.get("by"), "steps": {k: round(v, 2) for k, v in ask.marks.items() if k != "by"}}
    return out
