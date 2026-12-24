"""The wait lines given to the phone, and the answers that land around them."""

import asyncio
import time
from collections import OrderedDict
from contextvars import ContextVar

from constants.voices.VoiceConfig import DATA, log, QUICK_MODEL
from services.claude_sessions import ClaudeCLIService as claude_cli
from services.outputs.SpeechOutService import speech_log
from services.phones.PhoneJobService import phone_unanswered
from services.waits import WaitLineService as waits
from utils.replies import BrevityUtility as brevity

# What Sunday says while something takes longer (WaitLineService.py).
wait_lines = waits.WaitLines(DATA, lambda p, s: claude_cli.ask_async(p, QUICK_MODEL, s, timeout=20, cwd=str(DATA)))
waits_given: "OrderedDict[str, dict]" = OrderedDict()   # question id -> the wait line covering it, while it plays
# The line this request was given. Set in phone_answer and read in wait_landed, which must be awaited in
# one task: under wait_for or in a task of its own, phone_answer sets it in a copy of the context, the
# value is lost, and an answer that landed in time is heard twice.
given_here: ContextVar[dict | None] = ContextVar("given_here", default=None)
WAITS_KEPT = 32
# Seconds a due wait line is held for a nearly-in answer: about what saying the line costs, and
# the listener is spared hearing both.
WAIT_SWAP_GRACE_S = 1.5
WAIT_AFTER_S = 0.4          # the beat left after a wait line before anything is said over it


async def wait_line_for(heard: str, seconds: float, fact: str = "", device: str = "phone") -> str:
    line, how = await wait_lines.write(heard, fact, seconds, device, phone_ok=device == "phone")
    log.info("wait line for %r (%s): %s", heard[:60], how, line)
    return line


def wait_line_got(task, heard: str) -> str:
    """The wait line written for this moment if it is in, else a built-in one; counted as said."""
    line = ""
    if task is not None:
        if task.done() and not task.cancelled() and not task.exception():
            line = task.result()
        else:
            task.cancel()
    line = line or wait_lines.fallback(heard, phone_ok=True)
    wait_lines.said(line)
    return line


def wait_given(qid: str, heard: str, line: str, work):
    """Keep what `line` is covering until the phone has it (wait_landed), so an answer that lands meanwhile
    is played instead of the line and isn't also sent late."""
    w = {"qid": qid, "heard": heard, "line": line, "work": work, "at": time.time(),
         "voiced": asyncio.Event(), "here": False}
    waits_given[qid] = w
    given_here.set(w)
    while len(waits_given) > WAITS_KEPT:
        waits_given.popitem(last=False)
    speech_log({"kind": "wait", "at": time.time(), "qid": qid, "device": "phone", "heard": heard, "line": line})


async def wait_landed(line: str) -> str:
    """Once wait line `line` is made: the answer to play in its place if it landed (then nothing is
    sent late), else "". Waits up to WAIT_SWAP_GRACE_S for an answer seconds away."""
    w = given_here.get()
    if w is None or w["line"] != line:
        return ""
    said = ""
    work = w["work"]
    if work is not None and not work.done():
        # asyncio.wait, not wait_for: a timeout here must leave the answer being worked out, since it
        # is sent late (phone_late) when it misses this.
        await asyncio.wait({work}, timeout=min(WAIT_SWAP_GRACE_S, waits.speaking_s(line)))
    if work is not None and work.done() and not work.cancelled() and not work.exception():
        said = brevity.enforce((work.result() or {}).get("said", "").strip())
        if said and not phone_unanswered(said):
            w["here"] = True
            log.info("phone: %r landed before its wait line played: the answer plays instead", w["heard"][:80])
            speech_log({"kind": "wait_swapped", "at": time.time(), "qid": w["qid"], "line": line, "said": said})
        else:
            said = ""
    w["voiced"].set()
    w["voiced_at"] = time.time()
    return said


def wait_line_left(w: dict) -> float:
    """How much of this wait line the phone is still playing, in seconds. 0 once it is over, and 0
    for a line the phone never got (no voiced_at), which is nothing to talk over."""
    if not w.get("voiced_at"):
        return 0.0
    over = w["voiced_at"] + waits.speaking_s(w.get("line") or "") + WAIT_AFTER_S
    return max(0.0, over - time.time())


def wait_feedback(heard: str):
    """On "stop saying that", the last wait line's opening is banned and isn't said again."""
    if banned := wait_lines.ban_from(heard):
        log.info("wait lines: %r is no longer said (%r)", banned, heard[:80])
        speech_log({"kind": "wait_banned", "at": time.time(), "heard": heard, "banned": banned})
