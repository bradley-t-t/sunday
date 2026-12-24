"""The Haiku judge RepeatGuardService.py asks whether a line restates earlier ones in other words."""
import asyncio
import difflib
import logging
import time

from constants.profiles import OwnerConfig as owner_config
from services.claude_sessions import ClaudeCLIService as claude_cli
from utils.files.FileUtility import prompt_text
from utils.texts.TextUtility import clock

_render = owner_config.render
log = logging.getLogger("voice")

JUDGE_PROMPT = _render(prompt_text("repeat_judge_prompt.txt"))


# Two spares, so two calls in a row never wait on a cold start.
judge, JUDGE_TIMEOUT = claude_cli.judge_from_env("VOICE_REPEAT_", JUDGE_PROMPT, timeout=5, spares=2)


def _case(new: list, earlier: list) -> str:
    said = "\n".join(f"- ({clock(x.at)}) {x.text}" for x in earlier[-40:])
    return f"ALREADY SAID:\n{said}\n\nNEW:\n" + "\n".join(f"{i}. {x.text}" for i, x in enumerate(new, 1))


def _parse(out: str, n: int) -> dict:
    """{index of a NEW sentence: [the ALREADY SAID lines it names]}."""
    v = claude_cli.first_json(out)
    found = {}
    for r in v.get("repeats") or []:
        k = int(r.get("n", 0)) if isinstance(r, dict) else int(r)
        of = r.get("of", []) if isinstance(r, dict) else []
        of = [of] if isinstance(of, str) else of if isinstance(of, list) else []
        if 1 <= k <= n:
            found[k - 1] = [str(x)[:400] for x in of if str(x).strip()]
    return found


def cited(quotes: list, ask: list) -> list:
    """The earlier lines the judge named, read as whole utterances: a line it quotes, or one
    a quote sits inside, brings in the rest of what was said with it."""
    hit = set()
    for q in quotes:
        ql = " ".join(q.lower().split())
        best = max(ask, key=lambda x: difflib.SequenceMatcher(None, x.text.lower(), ql).ratio(), default=None)
        for x in ask:
            if ql and (ql in x.text.lower() or x.text.lower() in ql):
                hit.add(x.qid)
        if best is not None and difflib.SequenceMatcher(None, best.text.lower(), ql).ratio() >= 0.6:
            hit.add(best.qid)
    return [x for x in ask if x.qid in hit]


async def restated(new: list, earlier: list) -> dict:
    """{"repeats": {index into new: [the earlier lines it names]}, "by", "ms", "why"}. Fails open:
    on any error or timeout nothing is a repeat, and the failure is logged as an error."""
    t0 = time.monotonic()
    try:
        out = await asyncio.wait_for(judge.ask(_case(new, earlier)), JUDGE_TIMEOUT)
        found = _parse(out, len(new))
        return {"repeats": found, "by": "judge", "ms": int((time.monotonic() - t0) * 1000), "why": ""}
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        log.error("REPEAT JUDGE FAILED OPEN after %d ms (%s: %s); saying unchecked for restatement: %s",
                  ms, type(e).__name__, e, " | ".join(x.text for x in new)[:200],
                  exc_info=not isinstance(e, (asyncio.TimeoutError, RuntimeError)))
        return {"repeats": {}, "by": "error", "ms": ms, "why": f"{type(e).__name__}: {e}"[:300]}
