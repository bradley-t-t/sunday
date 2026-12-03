#!/usr/bin/env python3
"""SpeechAuditService.py's test: speech logs it has to read the same way every time, each written
the way the server writes one. Run it by path:

    python3 services/audits/__tests__/SpeechAuditService.test.py [--only TEXT]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from services.audits.SpeechAuditService import audit  # noqa: E402

T0 = time.time() - 600
HEARD_TO_TURN = 0.13        # the server opens the turn a moment after the words land


def heard(t, text, qid, discarded=None, listen="follow-up"):
    """A line the server wrote down. listen: which kind of listen heard it, as the speaker record
    carries it ("wake", "follow-up", "always listening")."""
    return {"kind": "heard", "at": T0 + t, "qid": qid, "device": "mac", "text": text,
            "followup": True, "discarded": discarded, "speaker": {"kind": listen}}


def said(t, qid, question, sentences, played, cut=None, source="followup", at=None):
    """A turn the server opened on words heard at t, and what came out of it."""
    return {"kind": "said", "at": T0 + (at if at is not None else t + HEARD_TO_TURN), "qid": qid,
            "source": source, "question": question, "asked_at": T0 + t, "device": "mac",
            "intended": " ".join(sentences), "sentences": sentences, "played": played,
            "filler": [], "held": [], "filler_played": [], "interrupted": cut}


def gave_way(t):
    """The reply dropped unspoken for the words heard at t."""
    return {"cause": "superseded", "at": T0 + t + 0.02, "after_sentence": 0, "unspoken": ""}


CASES = [
    # He said the one word three times over while Sunday was still working out the first answer.
    # Each one dropped the reply before it was spoken, which is what the server is built to do,
    # and the last one was answered: the quiet between them is him talking over his own answer.
    ("talked over his own answer", [
        heard(0, "No.", "q1"),
        said(0, "q1", "No.", [], 0, cut=gave_way(7)),
        heard(7, "No.", "q2"),
        said(7, "q2", "No.", [], 0, cut=gave_way(11)),
        heard(11, "No.", "q3"),
        said(11, "q3", "No.", ["The card finished a few minutes ago."], 1),
    ], []),
    # The same shape, and the last turn never speaks: he asked twice and got nothing either time.
    ("asked twice and never answered", [
        heard(0, "Turn the lamp off.", "q1"),
        said(0, "q1", "Turn the lamp off.", [], 0, cut=gave_way(7)),
        heard(7, "Turn the lamp off.", "q2"),
        said(7, "q2", "Turn the lamp off.", [], 0),
    ], ["double-heard"]),
    # The gate held words it did have, twice over, so he went unanswered and said it again.
    ("dropped by the gate twice", [
        heard(0, "Put the kettle on.", "q1", "not plainly his voice, and not said to Sunday"),
        heard(6, "Put the kettle on.", "q2", "not plainly his voice, and not said to Sunday"),
    ], ["double-heard"]),
    # Always listening took both copies out of the room, and the judge read both as said to
    # someone else: a television saying its line twice while Sunday rightly stayed quiet.
    ("the room saying it twice while it listens", [
        heard(0, "It was from nine eleven.", "q1", "not plainly his voice, and not said to Sunday",
              listen="always listening"),
        heard(4, "It was from nine eleven.", "q2", "not plainly his voice, and not said to Sunday",
              listen="always listening"),
    ], []),
    # Always listening again, but nothing read the words as said to someone else: the voiceprint
    # dropped him on its own, twice over, so he went unanswered.
    ("dropped on the voiceprint while it listens", [
        heard(0, "Put the kettle on.", "q1", "not his voice", listen="always listening"),
        heard(6, "Put the kettle on.", "q2", "not his voice", listen="always listening"),
    ], ["double-heard"]),
    # Nothing in either line to answer: the room repeating itself, not the speaker.
    ("nothing in it to answer", [
        heard(0, "No.", "q1", "no words: woken by a sound: its name is not in what it heard"),
        heard(5, "No.", "q2", "no words: woken by a sound: its name is not in what it heard"),
    ], []),
    # Answered the first time. Saying it again is conversation.
    ("answered, then said again", [
        heard(0, "What time is it?", "q1"),
        said(0, "q1", "What time is it?", ["It's twenty past eight."], 1),
        heard(20, "What time is it?", "q2"),
    ], []),
    # The echo guard read the same words twice and changed its mind.
    ("dropped as its own voice, then answered", [
        heard(0, "The card finished a few minutes ago.", "q1", "its own voice in it"),
        heard(5, "The card finished a few minutes ago.", "q2"),
        said(5, "q2", "The card finished a few minutes ago.", ["I did say that."], 1),
    ], ["echo-leak"]),
    # An answer that reached the speaker after he had asked something else.
    ("answered after a newer question", [
        heard(0, "What's the weather?", "q1"),
        heard(5, "Never mind, what time is it?", "q2"),
        said(0, "q1", "What's the weather?", ["It's 64 and overcast."], 1, source="reply", at=10),
    ], ["stale"]),
]


def run(only=""):
    bad = 0
    for name, rows, expect in CASES:
        if only and only.lower() not in name.lower():
            continue
        rows = sorted(rows, key=lambda r: r["at"])
        found = audit(rows, T0 - 1)
        got = sorted(k for _, k, _ in found)
        ok = got == sorted(expect)
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  expect {sorted(expect)} got {got}  {name}")
        for _, k, text in found:
            print(f"      [{k}] {text}")
    return bad


if __name__ == "__main__":
    args = sys.argv[1:]
    sys.exit(1 if run(args[args.index("--only") + 1] if "--only" in args else "") else 0)
