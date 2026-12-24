"""One message through a Claude Code session, down to its final answer."""

import contextlib
import json
import re
import time

from constants.voices.VoiceConfig import log
from services.actions.TurnFileService import turn_who
from services.answers.CodeAnswerService import by_code, instant_answer
from services.answers.TruckAnswerService import run_truck, SUNDAY_CAR, truck_intent
from services.claude_sessions.UsageLimitService import CLAUDE_LIMIT, claude_limited, limit_line, note_limit
from services.claude_sessions.VoiceSessionService import Claude
from services.speech_gates import SpeechGateService as speech_gate
from services.voices.VoiceModelService import sayable


async def brain(thread: Claude, prompt: str, qid: str, tools: list, uses: dict, on=None) -> str:
    """Run one message through a session; only the turn's last assistant message is the answer. Each tool
    run goes into `tools`, marked ERROR by exit code or output; on(...) sees every event."""
    message, final, answered, stopped = "", "", False, False
    # A part of a split request (SplitService.py) is answered by its own words; "heard" stays the whole
    # request, which is what the action check reads.
    who = turn_who.get(qid) or {}
    heard = who.get("part") or who.get("heard", "")
    said = instant_answer(heard, qid) if heard and qid not in by_code else ""
    if said:
        return said
    action = truck_intent(heard) if heard and qid not in by_code else ""
    if action:
        # Truck commands need no model (TruckService.py), but take a few seconds, so the waiting
        # line covers them like any lookup.
        by_code.add(qid)
        tools.append(f"Bash: {SUNDAY_CAR}/services/trucks/TruckService.py {action}")
        if on is not None:
            on("tool", "", message, False)
        return await run_truck(action)
    if time.time() < claude_limited["until"]:
        by_code.add(qid)
        log.info("brain: Claude's limit is hit (%s): %s gets the limit line", claude_limited["why"][:120], qid)
        return limit_line()
    try:
        async with contextlib.aclosing(thread.ask(prompt, owner=qid)) as deltas:
            async for kind, delta in deltas:
                stopped = stopped or (kind == "message_end" and delta == "refusal")
                message, final, answered = _brain_event(kind, delta, message, final, answered, tools, uses)
                if on is not None:
                    on(kind, delta, message, answered)
    except RuntimeError as e:
        if CLAUDE_LIMIT.search(str(e)):
            # Claude's usage is used up: Sunday says so plainly, and when it comes back.
            note_limit(str(e))
            by_code.add(qid)
            log.info("brain: Claude's limit is hit (%s): %s gets the limit line", str(e)[:120], qid)
            return limit_line()
        # Claude's safeguards ending the turn: the line that claims nothing is said instead.
        if not re.search(r"safeguard|usage polic|refusal", str(e), re.I):
            raise
        log.info("brain: %s was stopped by Claude's safeguards: %s", qid, str(e)[:200])
        return speech_gate.fallback_line()
    if message.strip() and not answered:
        final = message
    if stopped and not final.strip():
        return speech_gate.fallback_line()
    # An answer that is nothing but a block is one with nothing to say: the line that claims nothing is said.
    return sayable(final) or (speech_gate.fallback_line() if final.strip() else "")


def _brain_event(kind, delta, message: str, final: str, answered: bool, tools: list, uses: dict) -> tuple:
    """One event of a session's reply, folded into (message being written, answer, answered)."""
    if kind == "text":
        message += delta
    elif kind == "tool":
        message = ""
    elif kind == "tool_use":
        inp = delta.get("input") or {}
        what = inp.get("command") or inp.get("query") or inp.get("url") or inp.get("file_path") \
            or inp.get("prompt") or json.dumps(inp)[:300]
        uses[delta.get("id")] = len(tools)
        tools.append(f"{delta.get('name', '?')}: {' '.join(str(what).split())[:400]}")
    elif kind == "tool_result":
        out = delta.get("content")
        if isinstance(out, list):
            out = " ".join(c.get("text", "") for c in out if isinstance(c, dict))
        out = str(out or "")
        i = uses.get(delta.get("tool_use_id"))
        if i is not None:
            tools[i] += (" -> ERROR " if delta.get("is_error") or speech_gate.failed(out) else " -> ") \
                + " ".join(out.split())[:400]
    elif kind == "block_end" and message and not message.endswith(("\n", " ")):
        message += "\n"
    elif kind == "message_end":
        if delta != "tool_use" and message.strip() and not answered:
            answered, final = True, message
        message = ""
    return message, final, answered
