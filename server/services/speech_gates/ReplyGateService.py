"""The speech gate over a reply, with the retries a broken one gets."""

import time

from constants.voices.VoiceConfig import GATE_RETRIES
from services.answers.CodeAnswerService import by_code
from services.answers.QuickVoiceService import quick_check
from services.outputs.SpeechOutService import gate_log, in_progress, lookups_out
from services.pictures.LiveNowService import LIVE_ENTRY
from services.speakers.WhoseVoiceService import just_before, stamped
from services.speech_gates import SpeechGateService as speech_gate
from services.voices.VoiceModelService import voice_rules
from services.voices.VoiceStreamService import drop_prefetch, first_said, prefetch_voice
from utils.spoken_forms import SpokenFormUtility as spoken


async def reply_check(answer: str, heard: str, tools: list, prog: list, context: str) -> dict:
    """The speech gate over a reply. With no lookups and only rule E in question, the quick judge goes
    first; anything it doubts goes to the full judge."""
    said = voice_rules(answer, True)
    if quick_check is not None and not spoken.machine(said) \
            and all(t.startswith(LIVE_ENTRY) for t in tools):
        flags = speech_gate.prefilter(said, prog, speech_gate.rules_for("reply"))
        if flags == ["E"]:
            block = next((t.split(" -> ", 1)[-1] for t in tools if t.startswith(LIVE_ENTRY)), "")
            qv = await quick_check.verdict((f"What's true right now: {block}\n\n" if block else "") + stamped(heard),
                                           answer)
            if qv["ok"]:
                return {"verdict": "ok", "rule": "", "why": "settled, or from the live picture", "by": "quick judge",
                        "flags": flags, "ms": qv["ms"]}
    return await speech_gate.check(said, heard, tools, prog, "reply", context=context)


async def gated(answer: str, heard: str, tools: list, qid: str, again, retrying=None, voice: bool = False,
                deadline: float | None = None, answer_s: float = 0.0) -> str:
    """The answer once the gate passes. A broken answer goes back to its session up to twice; if it
    still breaks the rules, a line that claims nothing replaces it. deadline is the monotonic clock
    the caller is waiting on (ask_text sets it): a retry that would not be answered and judged
    before it is dropped for that line, since a caller cut off mid-retry is told nothing at all.
    answer_s is what producing this answer already cost, which is what the first retry costs: with
    nothing measured yet the first one is the only try the deadline cannot hold."""
    if qid in by_code:
        # The truck's own sentence, or the limit line while Claude is out: the gate's judge is
        # Claude, so there is nothing to check it with, and a retry would only ask again.
        return answer
    context = just_before(heard)
    again_s = answer_s      # what the last answer and its judge cost, which is what a next try costs
    for attempt in range(GATE_RETRIES + 2):
        if not answer.strip():
            if attempt:
                answer = speech_gate.fallback_line()
            break
        judge_t0 = time.monotonic()
        prog = in_progress() + lookups_out(tools)
        # Its first sentence's voice is made while the gate decides (prefetch_voice).
        said0 = first_said(answer, heard) if voice else ""
        prefetch_voice(said0)
        verdict = await reply_check(answer, heard, tools, prog, context)
        gate_log(verdict, answer, qid, "reply", attempt, heard, tools, prog)
        if verdict["verdict"] != "broken":
            break
        drop_prefetch(said0)
        if attempt == GATE_RETRIES + 1:
            answer = speech_gate.fallback_line()
            gate_log({"verdict": "fallback", "rule": "", "why": "every answer broke the rules", "by": "code",
                      "ms": 0}, answer, qid, "reply", attempt + 1, heard, tools, prog)
            break
        # Another try costs about what the last one did, answer and judge together. With no room for
        # it before the caller gives up, the line that claims nothing is said now, in time to reach it.
        round_s = again_s + time.monotonic() - judge_t0
        if deadline is not None and time.monotonic() + round_s >= deadline:
            answer = speech_gate.fallback_line()
            gate_log({"verdict": "fallback", "rule": "", "why": f"no time for another try: one costs {round_s:.0f} s",
                      "by": "code", "ms": 0}, answer, qid, "reply", attempt + 1, heard, tools, prog)
            break
        if retrying is not None:
            retrying()
        again_t0 = time.monotonic()
        if attempt < GATE_RETRIES:
            answer = await again(speech_gate.retry_prompt(verdict, answer, prog))
        else:
            answer = speech_gate.first_sentence(await again(speech_gate.final_prompt(verdict, answer)))
        again_s = time.monotonic() - again_t0
    return answer
