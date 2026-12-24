"""What the background jobs came to, said where the question was asked."""

import asyncio
import time

from constants.voices.VoiceConfig import log
from services.actions.TurnFileService import turn_who
from services.follow_ups.LateAnswerService import tell_late
from services.outputs.SpeechOutService import LateItem
from services.phones.PhoneJobService import PHONE_FIND_LABEL, phone_jobs, phone_recall


async def job_report(items: list):
    """Jobs that finished, failed, stopped or found news, close together: said as one late
    answer where the speaker is, the way a lookup that came back late is."""
    # A job finding a phone question's answer reports only the answer: no news on the way. After
    # a restart phone_jobs is empty, so such a job is known by where its question came from.
    def finding(i):
        return str(i.get("id")) in phone_jobs or (i.get("source") == "phone" and i.get("label") == PHONE_FIND_LABEL)
    items = [i for i in items if not (i.get("kind") == "news" and finding(i))]
    found = [i for i in items if finding(i)]
    for i in found:
        phone_jobs.pop(str(i.get("id")), None)
        if phone_recall["job"] == i.get("id"):
            phone_recall["said"] = " ".join(str(i.get("text") or "").split())
    if not items:
        return
    texts = [" ".join(str(i.get("text") or "").split()) for i in items]
    answer = " ".join(t for t in texts if t)
    if not answer:
        return
    about = "; ".join(dict.fromkeys(str(i.get("asked") or i.get("task") or "the work he started")[:120]
                                    for i in items))
    started = [float(i["started"]) for i in items if isinstance(i.get("started"), (int, float))]
    asked = min(started) if started else time.time() - 3600
    # Work asked for on the phone reports on the phone, not out loud in the house. The job keeps
    # where its question came from, so that holds for one picked back up after a restart too.
    phone = all(i in found or i.get("source") == "phone"
                or (turn_who.get(str(i.get("qid") or "")) or {}).get("source") == "phone" for i in items)
    try:
        got = await tell_late(about, answer, asked, source="phone" if phone else "")
        if isinstance(got, LateItem):
            await got.done.wait()
        elif got is not None and not await asyncio.shield(got):
            raise RuntimeError("the phone did not keep it")
    except Exception:
        # Raised so the pickup says it again: neither the house nor the phone has it.
        log.exception("a job's report could not be said: %s", answer[:200])
        raise
