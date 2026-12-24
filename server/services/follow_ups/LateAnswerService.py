"""An answer that comes back late: said in the house, or sent to the phone with its notification."""

import asyncio
import re

from constants.profiles import OwnerConfig as owner_config
from constants.voices.VoiceConfig import DATA, log, QUICK_MODEL, spawn
from services.claude_sessions import ClaudeCLIService as claude_cli
from services.outputs.SpeechOutService import (
    gate_log, in_progress, late_add, late_find, late_join, late_targets, LateItem, new_qid, precheck, repeat_refused)
from services.repeats import RepeatGuardService as repeats
from services.speech_gates import SpeechGateService as speech_gate
from services.startups.OptionalPartService import followups
from services.memories.VoiceNotesService import notes
from utils.replies.SpokenReplyUtility import voice_rules

LATE_SENTENCES = 4     # a late answer longer than this is said as its first four sentences; the phone gets it whole


def late_words(answer: str) -> str:
    """A late answer's first LATE_SENTENCES sentences, in its own words: a model rewording it with
    nothing new invents progress."""
    flat = " ".join(answer.split())
    sentences = re.findall(r"[^.!?]+(?:[.!?]+|$)", flat)
    return voice_rules(" ".join(s.strip() for s in sentences[:LATE_SENTENCES] if s.strip()) or flat[:400], True)


# The phone notification: the quick model's summary of the answer, held to two sentences in code;
# if the model fails, the answer's first two.
NOTE_PROMPT = ("You write the notification for an answer a voice assistant sends to {user}'s phone. Summarize the "
               "answer you are given in one or two sentences, never more, packing in the words that carry its "
               "meaning: names, numbers, what happened or was found, and what comes next. Add nothing the answer "
               "doesn't say, and don't repeat the question. Plain text, no Markdown, no preamble. Only the summary.")
NOTE_CHARS = 240


def note_cut(text: str) -> str:
    """`text` plain and held to two sentences and NOTE_CHARS."""
    flat = re.sub(r"(?m)^\s*(?:[-*+•]|\d+[.)]|#+)\s+", "", text or "")
    flat = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", flat)
    flat = " ".join(re.sub(r"[*_`~]+", "", flat).split())
    sentences = [s.strip() for s in re.findall(r"[^.!?]+(?:[.!?]+[\"')\]]*|$)", flat) if s.strip()]
    out = " ".join(sentences[:2]) or flat
    if len(out) > NOTE_CHARS:
        out = out[:NOTE_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return out


async def phone_note(answer: str) -> str:
    """The notification's words for `answer` (see NOTE_PROMPT)."""
    plain = note_cut(answer)
    if plain == " ".join(answer.split()) and len(plain) <= NOTE_CHARS:
        return plain
    try:
        out = await claude_cli.ask_async(f"The answer:\n{answer[:3000]}", QUICK_MODEL, owner_config.render(NOTE_PROMPT),
                                         timeout=30, cwd=str(DATA))
        return note_cut(out) or plain
    except (asyncio.TimeoutError, RuntimeError, OSError) as e:
        log.info("follow-up: no summary for the notification (%s); its first sentences instead",
                 f"{type(e).__name__}: {e}"[:160])
        return plain
    except Exception:
        log.exception("follow-up: no summary for the notification; its first sentences instead")
        return plain


follow_ups_out: set = set()     # follow-ups being summarized for the phone, kept until they are added


async def follow_up_on_phone(about: str, answer: str, source: str = "") -> bool:
    """A late answer goes to the Sunday app on the phone as well as into the house: it took
    longer than its question could wait, so the speaker hears or sees it wherever they are.
    Returns whether it was kept."""
    if followups is None:
        return False
    text = voice_rules(answer, True) or " ".join(answer.split())
    try:
        item = followups.add(about, text, source, data=DATA, brief=await phone_note(text))
        if item:
            log.info("follow-up %s for the phone: %s", item["n"], text[:120])
        return bool(item)
    except Exception:
        log.exception("a follow-up could not be kept for the phone: %s", text[:160])
        return False


async def tell_late(about: str, answer: str, asked: float, source: str = ""):
    """Say a late lookup like an announcement where the speaker is. In the house it is skipped only if the same
    answer already played (late_find); source="phone" sends it to the phone alone.
    Returns what to wait on until it is delivered: the phone's task (whether the phone kept it), the LateItem,
    or None when nothing is left to say. Raises only when saying it failed and it is not on its way to the phone."""
    out = None
    # A late reply goes back where the question came from: the phone for a phone question; for the house,
    # the phone only when no house speaker can take it (none connected, or the owner is away).
    if source == "phone" or not late_targets():
        out = spawn(follow_up_on_phone(about, answer, source))
        follow_ups_out.add(out)
        out.add_done_callback(follow_ups_out.discard)
    if source == "phone":
        notes.log("late", f"{about} -> (sent to the phone)")
        return out
    try:
        item = await say_late(about, answer, asked)
    except Exception:
        if out is None:
            raise
        log.exception("a late answer could not be said in the house; it went to the phone: %s", answer[:160])
        return out
    return out or item


async def tell_late_somewhere(about: str, answer: str, asked: float, source: str = ""):
    """tell_late where the question was asked last, and in the other place when that one could not take it."""
    try:
        got = await tell_late(about, answer, asked, source)
        if isinstance(got, LateItem):
            await got.done.wait()
            took = got.state != "unheard"
        else:
            took = got is None or await got
    except Exception:
        log.exception("a late answer could not be given where it was asked: %s", answer[:160])
        took = False
    if not took:
        await tell_late(about, answer, asked, source="" if source == "phone" else "phone")


async def say_late(about: str, answer: str, asked: float) -> LateItem | None:
    """Queue a late answer to be said in the house. None when nothing is left to say."""
    qid = new_qid()
    if (item := late_find(answer)) is not None:
        late_join(item, "/late")
        return item
    # Every sentence of the answer already said word for word since the question: nothing to say.
    kept, refused = await precheck(answer, asked, qid, "late", use_judge=False, quiet=True)
    if not kept:
        if refused:
            repeat_refused(refused[0], repeats.Line(" ".join(answer.split()), 0, qid, "", "content", "late"),
                           {"question": about}, asked)
        notes.log("late", f"{about} -> (already said)")
        return None
    line, _ = await precheck(late_words(answer), asked, qid, "late")
    if not line:
        notes.log("late", f"{about} -> (already said)")
        return None
    prog = in_progress()
    verdict = await speech_gate.check(line, about, [], prog, "late answer")
    gate_log(verdict, line, qid, "late", 0, about, [], prog)
    if verdict["verdict"] == "broken":
        # Never worded again: a rewording can claim work that never happened. The phone
        # already has the answer itself.
        log.error("late answer not said in the house: refused by the speech gate: %s", line[:160])
        return None
    # The chat may have read the same answer out through /say while this was being worded.
    if (item := late_find(answer, line)) is not None:
        late_join(item, "/late")
        return item
    log.info("late answer: %s", line[:120])
    item = LateItem(qid, line, answer, "late", asked, about, asked)
    late_add(item)
    return item
