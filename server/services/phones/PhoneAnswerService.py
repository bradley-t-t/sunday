"""A question asked on the phone, answered in time or late."""

import asyncio
import contextlib
import re
import time

from constants.voices.VoiceConfig import log, spawn
from services.actions.TurnFileService import note_turn
from services.answers.AskService import ask_text
from services.claude_sessions.VoiceSessionService import free_thread, inflight
from services.follow_ups.LateAnswerService import tell_late
from services.outputs.SpeechOutService import broadcast, new_qid, speech_log
from services.phones.PhoneJobService import phone_find, phone_jobs, phone_recall, phone_unanswered
from services.phones.PhonePromiseService import phone_kept, phone_promise
from services.phones.PhoneVoiceService import PHONE_NO_ANSWER
from services.phones.TwinQuestionService import twin_logged, twin_note, twin_of
from services.memories.VoiceNotesService import notes
from services.waits.WaitGivenService import (
    wait_feedback, wait_given, wait_line_for, wait_line_got, wait_line_left, waits_given)
from utils.replies import BrevityUtility as brevity

# Past this, the phone hears that the answer will follow, and the answer goes to the phone app
# (FollowUpService.py), never to the house. With PHONE_TOPIC_GRACE it keeps the phone's answer inside 15 s.
PHONE_ANSWER_S = 11
# An answer not in by now is likely late: the wait line starts being written for the moment (WaitLineService.py).
PHONE_TOPIC_AFTER = 6.0
PHONE_TOPIC_GRACE = 2.0     # how much longer than PHONE_ANSWER_S the phone waits for that line
# "What did you find": the phone's latest late answer, or that it's still coming.
PHONE_RECALL = re.compile(r"\bwhat (?:did|have) you (?:find|found)\b|\bwhat(?:'s| is| was) the answer\b"
                          r"|\bany answer\b|\bdid you find\b|\bwhat you found\b", re.I)
PHONE_GAVE_UP = "I couldn't find an answer to that one."
phone_live: set = set()     # the ids of phone questions still being answered, for the popups' sync
phone_work: set = set()     # their answers still coming after the phone stopped waiting
WAIT_VOICED_S = 8.0         # how long a late answer waits for its wait line to be made before going out


async def phone_answer(heard: str) -> str | None:
    """Answers a phone question as a spoken turn. Returns what the phone plays: the answer, a wait
    line or "" on failure; None when a house speaker heard it too and answers (twin_claim)."""
    if PHONE_RECALL.search(heard) and phone_recall["work"] is not None:
        work = phone_recall["work"]
        if not work.done() or phone_recall["job"] in phone_jobs:
            return "Not yet, I'm still on it."
        return phone_recall["said"] or "Sorry, that one didn't come back."
    wait_feedback(heard)
    qid = new_qid()
    if (twin := twin_of(heard, "phone")) is not None:
        # The house heard it first and is answering it out loud: the phone doesn't ask again.
        twin_logged(qid, heard, twin, "the phone stayed quiet: a house speaker already has it")
        return None
    notes.log("user", heard)
    inflight[heard] = asked = time.time()
    began = time.monotonic()
    note_turn(qid, source="phone", heard=heard)
    phone_live.add(qid)
    broadcast(type="heard", id=qid, text=heard)
    broadcast(type="status", id=qid, text="Thinking", kind="thinking")
    work = asyncio.ensure_future(ask_text(heard, free_thread(), qid))
    mine = twin_note(qid, heard, "phone", work=work)
    line_task = None
    await asyncio.wait({work}, timeout=min(PHONE_TOPIC_AFTER, PHONE_ANSWER_S))
    if not work.done():
        line_task = asyncio.ensure_future(wait_line_for(heard, PHONE_TOPIC_AFTER))
        await asyncio.wait({work}, timeout=max(0, PHONE_ANSWER_S - PHONE_TOPIC_AFTER))
        if not work.done() and not line_task.done():
            await asyncio.wait({work, line_task}, timeout=PHONE_TOPIC_GRACE, return_when=asyncio.FIRST_COMPLETED)
    if mine.get("house"):
        # A house speaker heard the same words and answers them out loud; this copy was stopped.
        if line_task is not None:
            line_task.cancel()
        inflight.pop(heard, None)
        phone_live.discard(qid)
        broadcast(type="done", id=qid)
        return None
    if not work.done():
        line = wait_line_got(line_task, heard)
        log.info("phone: %r still being answered after %d s: said late (%r)", heard[:80], PHONE_ANSWER_S, line)
        phone_promise(qid, heard, asked)
        phone_shown(qid, line)
        if began >= phone_recall["began"]:
            phone_recall.update(work=work, said="", job=None, began=began)
        wait_given(qid, heard, line, work)
        later = spawn(phone_late(heard, work, asked, qid))
        phone_work.add(later)
        later.add_done_callback(phone_work.discard)
        return line
    said = phone_said(heard, work)
    latest = began >= phone_recall["began"]
    if phone_unanswered(said) and phone_find(heard, qid, latest):
        line = wait_line_got(line_task, heard)
        if latest:
            phone_recall.update(work=work, said="", began=began)
        phone_shown(qid, line)
        wait_given(qid, heard, line, None)
        return line
    if line_task is not None:
        line_task.cancel()
    said = brevity.enforce(said)
    phone_shown(qid, said or PHONE_NO_ANSWER)
    return said


def phone_noted(heard: str, said: str) -> bool:
    """Record a phone exchange answered elsewhere (the car gateway's truck commands) in the
    conversation and popups. False when either side is empty."""
    heard, said = " ".join((heard or "").split()), " ".join((said or "").split())
    if not re.search(r"\w", heard) or not said:
        return False
    notes.log("user", heard)
    notes.log("assistant", said + " [on the iPhone]")
    qid = new_qid()
    broadcast(type="heard", id=qid, text=heard)
    broadcast(type="reply", id=qid, text=said)
    broadcast(type="done", id=qid)
    return True


def phone_said(heard: str, work: asyncio.Future) -> str:
    """The answer a finished phone question came to, kept in the conversation; "" when it failed."""
    inflight.pop(heard, None)
    try:
        said = work.result().get("said", "").strip()
    except Exception as e:
        log.warning("phone: no answer to %r: %s", heard[:80], f"{type(e).__name__}: {e}"[:200], exc_info=True)
        said = ""
    notes.log("assistant", (said or "[no answer reached the phone]") + " [on the iPhone]")
    log.info("phone: %r -> %r", heard[:80], said[:120])
    return said


def phone_shown(qid: str, line: str):
    """The popups hear what the phone said, which ends its question there."""
    broadcast(type="reply", id=qid, text=line)
    broadcast(type="done", id=qid)
    phone_live.discard(qid)


async def phone_late(heard: str, work: asyncio.Future, asked: float, qid: str = ""):
    """Send a late answer to the phone once it is in; an empty one goes to a job instead. The promise
    stays on disk until sent, so phone_pickup can resume it after a restart."""
    with contextlib.suppress(Exception):
        await work
    answer_at = time.time()
    said = phone_said(heard, work)
    # An answer that lands before its wait line plays is played in the line's place (wait_landed):
    # then nothing goes out late.
    w = waits_given.get(qid)
    if w is not None:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(w["voiced"].wait(), WAIT_VOICED_S)
        # One that lands after the line starts is held until the line ends: the app speaks a phone
        # answer as soon as it has it, so sending it now is two voices at once.
        if not w["here"] and (left := wait_line_left(w)) > 0:
            log.info("phone: the late answer to %r waits %.1f s for its wait line to finish", heard[:80], left)
            await asyncio.sleep(left)
        # sent_at, not answer_at, is what the audit reads (SpeechAuditService._stale_waits): when the
        # answer came back is not this server's to choose, but when it goes out is.
        sent_at = time.time()
        speech_log({"kind": "wait_answer", "at": sent_at, "qid": qid, "here": w["here"], "answer_at": answer_at,
                    "voiced_at": w.get("voiced_at"), "sent_at": sent_at})
        if w["here"]:
            if phone_recall["work"] is work:
                phone_recall["said"] = said
            phone_kept(qid)
            return
    try:
        if phone_unanswered(said):
            if not phone_find(heard, qid, latest=phone_recall["work"] is work):
                await tell_late(heard, PHONE_GAVE_UP, asked, source="phone")
        else:
            if phone_recall["work"] is work:
                phone_recall["said"] = said
            await tell_late(heard, said, asked, source="phone")
    except Exception:
        log.exception("phone: the late answer to %r could not be sent", heard[:80])
    phone_kept(qid)
