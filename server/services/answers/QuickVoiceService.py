"""The quick voice that races the agent, and the check on what it says."""

from constants.profiles import OwnerConfig as owner_config
from constants.voices.VoiceConfig import log, QUICK_MODEL, RESPONDER
from services.answers import FastAnswerService as fast
from services.answers.CodeAnswerService import code_answers
from services.answers.TruckAnswerService import truck_intent
from services.outputs.SpeechOutService import gate_log, in_progress
from services.speakers.WhoseVoiceService import just_before
from services.speech_gates import SpeechGateService as speech_gate
from services.voices.VoiceModelService import sayable, voice_rules
from services.voices.VoiceStreamService import drop_prefetch, first_said, prefetch_voice
from utils.spoken_forms import SpokenFormUtility as spoken

# The quick voice: a small model with no tools that answers what needs no lookup, raced
# against the agent on questions (fast.Responder).
responder = fast.Responder(QUICK_MODEL, lambda: owner_config.render(fast.RESPONDER_PROMPT), count=2, reuse=3) if RESPONDER else None
# Its own short check (fast.QuickCheck), so its answer isn't held for the full gate's judge.
quick_check = fast.QuickCheck(QUICK_MODEL, count=2, reuse=4) if RESPONDER else None


def may_race(heard: str, redirect_note: str = "") -> bool:
    """Whether the quick voice races the agent on this: a question, not a request, a correction,
    the truck or something code answers on its own."""
    return not (responder is None or redirect_note or not fast.races(heard) or truck_intent(heard)
                or code_answers(heard))


async def quick_checked(text: str, heard: str, now_entry: str, qid: str, ms: int, voice: bool = False,
                        message: str = "") -> str:
    """The quick voice's answer once cleared, or "" for the agent. Rule E goes to fast.QuickCheck; other
    flags, or a judge out of time, go to the full speech gate."""
    qtools = [now_entry] if now_entry else []
    prog = in_progress()
    text = sayable(text)
    if not text:
        return ""
    said0 = first_said(text, heard) if voice else ""
    prefetch_voice(said0)
    out = voice_rules(text, True)
    verdict = None
    if quick_check is not None and not spoken.machine(out):
        flags = speech_gate.prefilter(out, prog, speech_gate.rules_for("reply"))
        if not flags:
            verdict = {"verdict": "ok", "rule": "", "why": "", "by": "prefilter", "flags": [], "ms": 0}
        elif flags == ["E"]:
            qv = await quick_check.verdict(message or heard, text)
            if qv["ok"] is not None:
                verdict = {"verdict": "ok" if qv["ok"] else "broken", "rule": "" if qv["ok"] else "E",
                           "why": "settled, or from the live picture" if qv["ok"] else "it states something that needs a live check",
                           "by": "quick judge", "flags": flags, "ms": qv["ms"]}
            else:
                log.info("the quick judge could not tell (%s); the full gate decides", qv["why"])
    if verdict is None:
        verdict = await speech_gate.check(out, heard, qtools, prog, "reply", context=just_before(heard))
    gate_log(verdict, text, qid, "quick", 0, heard, qtools, prog)
    if verdict["verdict"] == "broken":
        drop_prefetch(said0)
        log.info("quick voice on %s: %r refused by the %s (%s); the agent answers", qid, text[:120],
                 verdict.get("by"), verdict.get("rule"))
        return ""
    log.info("quick voice on %s in %d ms, %s %d ms: %r", qid, ms, verdict.get("by"), verdict.get("ms", 0), text[:120])
    return text
