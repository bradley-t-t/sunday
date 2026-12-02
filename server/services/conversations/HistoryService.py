#!/usr/bin/env python3
"""The conversation as the answering side reads it, from the turns table in memory.sqlite3.

Every row is (when, role, text). The roles:

    user       the speaker's words that were answered
    assistant  the reply they got, as it was spoken
    late       a lookup that came back after its question: "<about> -> <what was said>"
    said       something said on its own, not in answer to the speaker: an announcement, a finished
               piece of work, an error report. Written when it plays (log_said), so nothing
               reaches a speaker without entering the record
    dropped    the speaker's words heard and set aside as not said to Sunday

`context` builds what goes in front of each question; `just_before` the short version the
speech gate judges with. Nothing here is a source for a fact: it is what was said.
"""

import time

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from utils.texts.TextUtility import clock

KEEP = 6            # exchanges carried in front of a question
DROPPED_FOR = 600   # how long a line set aside stays in front of the speaker
WITHIN = 6 * 3600   # how far back those exchanges may go: long enough that a thread the speaker comes back
                    # to an hour on still reaches Sunday with what was said in it
STAMP_AFTER = 600   # an exchange older than this shows its time, so a gap reads as one


def items(rows, heard: str) -> tuple:
    """(exchanges, lines set aside): each exchange a (the speaker's words or None, what was said, when)
    triple, oldest first. A line of the speaker's that never got a reply is left out, so nothing older reads
    as a question still waiting."""
    pairs, dropped, asked = [], [], None
    for at, role, text in rows:
        text = (text or "").strip()
        if role == "dropped":
            dropped.append((at, text))
            continue
        if role == "late":
            # A lookup that came back after its question and was said on its own.
            about, _, said = text.partition(" -> ")
            pairs.append((f"(a lookup you were still checking came back) {about}", said, at))
            asked = None
            continue
        if role == "said":
            pairs.append((None, text, at))
            continue
        if role == "user":
            asked = text if text and text != heard else None
            continue
        said = text.replace("[interrupted]", "").strip()
        if asked and said and not said.startswith("[superseded"):
            pairs.append((asked, said + (" (cut off)" if "[interrupted]" in text else ""), at))
        asked = None
    return pairs, dropped


def render(pairs, now: float | None = None) -> str:
    now = time.time() if now is None else now

    def when(at):
        return f" (at {clock(at)})" if at is not None and now - at > STAMP_AFTER else ""
    return "\n".join(f"- He said{when(at)}: {q}\n  You said: {a}" if q else f"- You said, on your own{when(at)}: {a}"
                     for q, a, at in pairs)


def context(rows, heard: str, pending=(), now: float | None = None) -> str:
    """The speaker's new question, after what has been heard and said, so each copy of Sunday follows
    the whole conversation."""
    now = time.time() if now is None else now
    pairs, dropped = items(rows, heard)
    parts = []
    if pairs:
        parts.append("EARLIER EXCHANGES, ALREADY ANSWERED, oldest first. Do not answer them again, and never "
                     "take a fact from them: what was true then is checked again before it is said. But his new "
                     "words often go on from them (\"read what I said\", \"I didn't ask for that\", \"do it\", a "
                     "correction): read them as the next line of this conversation, and when they point back, "
                     "they point at his latest words here.\n" + render(pairs[-KEEP:], now))
    recent = [(at, text) for at, text in dropped if now - at < DROPPED_FOR and text != heard]
    if recent:
        parts.append("HEARD BUT NOT ANSWERED: you heard these and set them aside as not said to you. If he says "
                     "he was talking to you, say you heard it, and answer it now.\n"
                     + "\n".join(f"- At {clock(at)} he said: {text}" for at, text in recent))
    pending = [q for q in pending if q != heard]
    if pending:
        parts.append("BEING ANSWERED RIGHT NOW BY ANOTHER COPY OF YOU. Do not answer these: " + "; ".join(pending))
    parts.append("HIS NEW QUESTION, the only thing to answer:\n" + heard)
    return "\n\n".join(parts)


def just_before(rows, heard: str, n: int = 2) -> str:
    """The last exchanges before this question, for the speech gate: what the speaker was asking about."""
    pairs, _ = items(rows, heard)
    return render(pairs[-n:])


def last_said(rows) -> str:
    """Sunday's own last words among these rows: a reply or something said on its own."""
    for _, role, text in reversed(list(rows)):
        if role in ("assistant", "said"):
            text = (text or "").replace("[interrupted]", "").strip()
            return "" if text.startswith("[superseded") else text[-500:]
    return ""
