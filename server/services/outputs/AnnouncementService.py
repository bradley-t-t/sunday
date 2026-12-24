"""Announcements from other services, and the repeat guard's memory of what was said."""

import contextlib
import json
import re
import time

from constants.voices.VoiceConfig import log, spawn
from services.outputs.SpeechOutService import (
    broadcast, gate_log, guard, in_progress, late_add, late_find, late_join, LateItem, new_qid, precheck,
    repeat_refused, SPEECH_LOG)
from services.repeats import RepeatGuardService as repeats
from services.speech_gates import SpeechGateService as speech_gate
from services.voices.VoiceModelService import speakable
from utils.spoken_forms import SpokenFormUtility as spoken
from utils.texts.TextUtility import clock, sentences


async def announce_news(text: str, targets: list, checked: bool = False, answer: bool = False,
                        asked: float | None = None) -> tuple:
    """Speak an announcement minus what was already heard; returns (what is said, why nothing is).
    answer=True makes it a late answer (late_worker), compared only since the question or `asked`."""
    if (said := spoken.machine(text)):
        # Machine text is never said, whoever sent it and whatever checked it before.
        log.warning("announcement not said: it holds machine text (%s): %s", said[:80], text[:160])
        return "", (f"refused: rule F, {speech_gate.RULES['F']}: \"{said[:120]}\". Say what happened in plain "
                    f"words and send it again.")
    if answer and (item := late_find(text)) is not None:
        return late_join(item, "/say")
    raw = text
    now = time.time()
    since = (asked or guard.last_request(now) or now - repeats.NEWS_WINDOW) if answer else \
        repeats.since_for(guard, "say", now)
    qid = new_qid()
    text, refused = await precheck(text, since, qid, "say")
    if not text:
        if not refused:
            return "", "empty"
        m = refused[0]["matched"]
        return "", f"repeat: he already heard it at {clock(m.at)}: \"{m.text[:200]}\""
    prog = in_progress()
    # checked=1: the caller already judged it against the rules with the full record of the
    # work, which this judge cannot see.
    verdict = {"verdict": "ok", "rule": "", "why": "checked on the Mac", "by": "hook", "flags": [], "ms": 0} \
        if checked else await speech_gate.check(text, "", [], prog, "announcement")
    gate_log(verdict, text, qid, "say", 0, "", [], prog)
    if verdict["verdict"] == "broken":
        log.warning("announcement not said: it broke the speech rules: %s", text[:160])
        return "", f"refused: rule {verdict['rule']}, {speech_gate.RULES[verdict['rule']]}. {verdict['why']} Reword it and send it again."
    source = "relay" if re.match(r"(Reply from the|The new chat about)", text) else "say"
    if answer:
        if (item := late_find(raw, text)) is not None:
            return late_join(item, "/say")
        late_add(LateItem(qid, text, raw, source, since, "", asked))
        return text, ""
    # No await from here to reserve: two copies reserved together each refuse the other at the speaker.
    now, fresh, matched = time.time(), [], None
    for part in sentences(text):
        line = repeats.Line(speakable(part), now, qid, "", repeats.kind_of(part), source)
        verdict = guard.decide(line, since, repeats.greeting_since(guard, now))
        if verdict["say"]:
            fresh.append(part)
        else:
            matched = verdict["matched"]
            repeat_refused(verdict, line, None, since)
    if not fresh:
        return "", f"repeat: he already heard it at {clock(matched.at)}: \"{matched.text[:200]}\""
    text = " ".join(fresh)
    broadcast(type="announce", id=qid, text=text, source=source)
    if targets:
        reserve(text, qid, source)
    for cube in targets:
        spawn(cube.announcer.announce(text, qid, source, since=since))
    return text, ""


def seed_repeats():
    """After a restart, the repeat guard reads back what was heard and said in the speech log,
    so a restart is never the reason a line heard a minute ago is said again."""
    rows = []
    for p in (SPEECH_LOG.with_name(SPEECH_LOG.name + ".1"), SPEECH_LOG):
        try:
            for raw in p.read_text(errors="ignore").splitlines():
                with contextlib.suppress(ValueError):
                    rows.append(json.loads(raw))
        except OSError:
            continue
    guard.seed([r for r in rows if isinstance(r, dict) and time.time() - r.get("at", 0) < repeats.KEEP_FOR])
    log.info("repeat guard: %d lines said and %d requests read back from the speech log",
             len(guard.lines), len(guard.requests))


def reserve(text: str, qid: str, source: str):
    """Count an announcement as said now, so a duplicate a second later is refused; Guard.settle takes
    back what never plays. Late answers are never reserved."""
    now = time.time()
    for part in sentences(text):
        guard.said(repeats.Line(speakable(part), now, qid, "", repeats.kind_of(part), source))
