#!/usr/bin/env python3
"""Read the speech log and say whether Sunday has been repeating itself or answering
things the conversation had already moved past.

    SpeechAuditService.py [--hours 1] [--log data/speech.jsonl] [--report data/speech-audit.md]

The voice server writes one JSON line per thing it heard ("heard") and per thing it
meant to say ("said": the full intended text, how many sentences played, and where
and why it was cut off). This reads the last few hours of both and flags:

  repeat       the same or nearly the same line said twice within half an hour,
               unasked for the second time - asked again counts however differently
               the mic wrote the second ask down, and asking what was said is asking
               for it again
  self-heard   a "heard" line the server kept that is Sunday's own recent speech picked
               up by the mic
  double-heard the same words heard twice within a minute with no answer in between,
               both copies carrying words the server could have answered and neither of them
               the room talking past it while it listens, and the run of turns they started
               never speaking
  echo-leak    words dropped as Sunday's own voice, then heard again and answered
  stale        a reply that started playing after a newer question had been heard
  late-relay   a relayed reply spoken more than once

It writes a short report and ends with the routine status line the Pi's routines
use, so `routine-deliver.py` raises it through the usual attention path.
"""

import argparse
import difflib
import json
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]  # the top of server/
DATA = HERE / "data"


def norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", (text or "").lower()))


# One line sitting inside another is the same line only when it is most of it, so a stock
# opener shared by two answers, or the speaker's words quoted back inside a long reply, is no match.
CONTAINED_ENOUGH = 0.6


def similar(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    if len(a) < 25 or len(b) < 25:
        return a == b and len(a) >= 12
    short, long = sorted((a, b), key=len)
    if short in long and len(short) >= CONTAINED_ENOUGH * len(long):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


# Numbers are the part of a line that carries its fact, and they are one word against the
# dozens around them, so two lines differing only in a number score above any character ratio
# worth using. Only the repeat rules use this, because only they compare two lines Sunday meant
# to say, where the numbers are exact. What the mic wrote down mangles numbers ("twenty eight"
# as "128"), so the self-heard rule uses `similar` alone.
NUMBERS = set("""zero one two three four five six seven eight nine ten eleven twelve thirteen
fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy
eighty ninety hundred thousand million billion first second third fourth fifth sixth seventh
eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth
eighteenth nineteenth twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth
ninetieth hundredth thousandth once twice half quarter""".split())


def numbers(text: str) -> list:
    """The numbers a line says, in the order it says them."""
    return [w for w in norm(text).split() if w in NUMBERS or any(c.isdigit() for c in w)]


def same_line(a: str, b: str) -> bool:
    """The same line said twice. A reply cut off part way through loses the numbers in the
    sentences it never reached, so the shorter run of numbers being the start of the longer
    one is still the same line; a different number in the same place is a different line."""
    na, nb = numbers(a), numbers(b)
    short, long = sorted((na, nb), key=len)
    return long[:len(short)] == short and similar(a, b)


# The wake word as it reaches the log, wider than nonspeech.SUNDAY_LIKE because the gate fires
# on the audio and the transcript then spells the name however it likes ("Monday, what time is
# it?"). Local to the audit on purpose: reading the log more loosely must not widen what the
# gate wakes on.
ASK_NOISE = re.compile(r"^(?:sunday|sundays|sunday's|sundae|sundaes|someday|sonday|sundy"
                       r"|monday|mondays|sunny|hey|ok|okay|yo|um|uh|so|and)$")


# Asking to hear something again. The repeat guard lets the speaker's request move the starting
# point, so the line it asks for is never held back, and the audit draws the same line or every
# "what did you say?" goes out as a fault. The ask has to be the whole of what was said once the
# wake word is off it: "What did you say about the roofer?" is a question of its own, and a
# line said again off one of those is still a fault.
SAY_AGAIN = re.compile(r"^(?:(?:sorry|please|wait|again)\s+)*"
                       r"(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
                       r"(?:what\s+(?:did|do)\s+you\s+(?:just\s+)?say"
                       r"|what\s+was\s+(?:that|it)"
                       r"|say\s+(?:that|it)\s+again"
                       r"|say\s+again"
                       r"|repeat\s+(?:that|it|yourself)"
                       r"|repeat"
                       r"|come\s+again"
                       r"|one\s+more\s+time"
                       r"|i\s+(?:didn't|did\s+not|couldn't|could\s+not)\s+(?:hear|catch)"
                       r"\s+(?:you|that|it|what\s+you\s+said)"
                       r"|i\s+missed\s+that)"
                       r"(?:\s+(?:again|please|one\s+more\s+time|for\s+me))*$")


def without_noise(text) -> str:
    """The speaker's words from the first one that isn't the wake word or the like."""
    words = norm(text).split()
    while words and ASK_NOISE.match(words[0]):
        words.pop(0)
    return " ".join(words)


def asked_to_repeat(text) -> bool:
    """The speaker asked to hear the last thing again, rather than asking anything new."""
    said = without_noise(text)
    return bool(said) and bool(SAY_AGAIN.match(said))


def ask_core(text: str) -> list:
    """The questions inside something the speaker said, with the wake word and the order taken out.
    The same ask reaches the log spelled differently every time it is made - the name
    doubled, the name misheard, a complaint about the last answer tacked on the end, the
    whole question said eight times into one utterance - and every one of those is the
    speaker asking the one thing again. Fragments shorter than a few words are dropped: "yes" or
    "thanks" said before two different questions is not the same ask."""
    parts = []
    for chunk in re.split(r"[.!?;,]+", text or ""):
        k = without_noise(chunk)
        if len(k) >= 8 and k not in parts:
            parts.append(k)
    return parts


def was_echo(rec: dict) -> bool:
    """The server dropped this line because it recognised its own voice in it."""
    return str(rec.get("discarded", "")).startswith("its own voice")


# What a drop reason says about whether there was anything to answer. "No words" in all its
# forms, and a line too short to be an ask while the Mac is playing, mean the server found
# nothing in the line to act on: the quiet after it is the gate holding rather than the speaker going
# unanswered, and the same empty line twice is the room repeating itself. Every other reason
# ("not said to Sunday", "heard while talking, not addressed") is the server holding words it
# did have, and that landing the same way twice inside a minute is the gate dropping the speaker -
# unless always listening is what heard them, which `room_repeating` reads instead.
NOTHING_TO_ANSWER = re.compile(r"^(?:no words\b|under \d+ words?\b|filler\b)")


def had_no_words(rec: dict) -> bool:
    """The server dropped this line for having nothing in it to answer."""
    return bool(NOTHING_TO_ANSWER.match(str(rec.get("discarded") or "")))


# Always listening takes the speaker's words out of the room on its own: no wake word and no window
# of his opened the listen, and nearly everything it hears is the room, which it is built to stay
# quiet about. So a line it picked up that the directed judge then read as said to someone else was
# answered right by saying nothing, and the same line again is the room repeating itself - the
# television saying it twice, or one unbroken stretch of talk read by two listens - rather than the
# speaker going unanswered. Only that pair of findings: dropped on the voiceprint alone ("not his
# voice"), or with no verdict from the judge in time, nothing says the words were not for Sunday,
# and words taken from a wake or a follow-up window he opened are his by the fact he opened it, so
# both of those stay faults.
def room_repeating(rec: dict) -> bool:
    """Always listening heard this line, and the judge read it as said to someone else."""
    return (rec.get("speaker") or {}).get("kind") == "always listening" \
        and "not said to Sunday" in str(rec.get("discarded") or "")


def dropped_for_newer(turn: dict) -> float:
    """The moment the server threw this reply away unspoken to answer newer words, if it did."""
    cut = turn.get("interrupted") or {}
    return float(cut.get("at") or 0) if cut.get("cause") == "superseded" else 0.0


# Only the newest words are worth answering, so words said again while the reply to the first
# try is still being worked out drop that reply rather than have it spoken late - the late answer
# is the fault `stale` raises. A line dropped that way was taken up, not lost, and the quiet after
# it is the speaker talking over his own answer. Following the turns forward keeps the fault
# underneath: asked over and over and never answered at all.
def took_its_place(rec: dict, turns: dict, opened: list, limit: int = 8) -> bool:
    """The turn these words started spoke, or gave way to the turn that did."""
    qid = rec.get("qid")
    for _ in range(limit):
        turn = turns.get(qid)
        if not turn:
            return False
        if turn.get("played", 0) > 0 or turn.get("filler_played"):
            return True
        at = dropped_for_newer(turn)
        if not at:
            return False
        # The turn it gave way to: the one opened on the words it was dropped for.
        nxt = next((t for t in opened if t.get("qid") != qid
                    and turn.get("at", 0) <= (t.get("asked_at") or t.get("at", 0))
                    and abs((t.get("asked_at") or t.get("at", 0)) - at) <= 2), None)
        if not nxt:
            return False
        qid = nxt.get("qid")
    return False


def spoken_text(rec: dict) -> str:
    sentences = rec.get("sentences") or []
    played = rec.get("played", len(sentences))
    return " ".join(sentences[:played])


# A harness standing in for a device ("fake-cube", "test-ear", "overlay-test", ...) is not the speaker,
# and a replay saying one line twice is exactly the double-heard rule's shape, so none of the
# rules see it. Any name carrying "test" or "fake" as a word is a stand-in, wherever it sits.
TEST_DEVICE = re.compile(r"(?:^|[^a-z0-9])(?:test|fake)(?:$|[^a-z0-9])")


def is_test_device(name) -> bool:
    return bool(TEST_DEVICE.search(str(name or "").lower()))


def load(paths, since):
    rows = []
    for p in paths:
        try:
            for line in p.read_text(errors="ignore").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("at", 0) >= since and not is_test_device(r.get("device")):
                    rows.append(r)
        except OSError:
            continue
    rows.sort(key=lambda r: r.get("at", 0))
    return rows


def when(ts: float) -> str:
    return time.strftime("%-I:%M:%S %p", time.localtime(ts))


def clip(text: str, n: int = 90) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 3] + "..."


# Two lines carrying the same words are a fault only when the second one came out on its
# own: asked the same thing twice, the same answer back is consistency, the rule the repeat
# guard keeps. Both turns have to have started with the speaker's own words that match, so a doubled
# dispatch off one utterance (one shared qid) is still raised, and anything never asked
# for (an announcement, a late answer, a relay) is untouched. The words heard are the test
# rather than the "question" field, because only a reply carries one. Whole transcripts are
# compared first and then their sentences, because two asks of the same thing almost never
# reach the log as the same string ("Sunday, Sunday, what time is it?" and "Monday, what
# time is it?").
def _asked_again(a, b, asked_for):
    if a.get("qid") == b.get("qid"):
        return False
    qa, qb = asked_for.get(a.get("qid")), asked_for.get(b.get("qid"))
    if not qa or not qb:
        return False
    if norm(qa) == norm(qb) or similar(qa, qb):
        return True
    return any(x == y or similar(x, y) for x in ask_core(qa) for y in ask_core(qb))


def _said_twice(said, asked_for) -> list:
    """A line said again unasked, or a sentence twice in one reply."""
    found = []
    for i, a in enumerate(said):
        for b in said[i + 1:]:
            if b["at"] - a["at"] > 1800:
                break
            # One announcement goes to every connected speaker and each logs its own line, so one
            # qid on two devices is one thing said in two rooms, not said twice.
            if a.get("qid") == b.get("qid") and a.get("device") != b.get("device"):
                continue
            if same_line(spoken_text(a), spoken_text(b)):
                if _asked_again(a, b, asked_for) or asked_to_repeat(asked_for.get(b.get("qid"))):
                    continue
                kind = "late-relay" if a.get("source") == b.get("source") == "relay" else "repeat"
                found.append((b["at"], kind, f'{when(b["at"])} said again ({b.get("source")}, first at {when(a["at"])}): '
                                             f'"{clip(spoken_text(b))}"'))
                break
        seen = set()
        for s in (a.get("sentences") or [])[: a.get("played", 0)]:
            k = norm(s)
            if len(k) >= 20 and k in seen:
                found.append((a["at"], "repeat", f'{when(a["at"])} one reply said the same sentence twice: "{clip(s)}"'))
            seen.add(k)
    return found


# Its own voice taken for the speaker's. A line the server itself threw away was never taken for the speaker's,
# so the echo guard catching one is not a fault.
def _self_heard(heard, said) -> list:
    """Its own speech heard as a question."""
    found = []
    for h in heard:
        if h.get("discarded"):
            continue
        for s in said:
            if 0 <= h["at"] - s["at"] <= 90 and len(norm(h.get("text"))) >= 20 and similar(h.get("text"), spoken_text(s)):
                found.append((h["at"], "self-heard", f'{when(h["at"])} heard its own speech as a question: "{clip(h.get("text"))}"'))
                break
    return found


# The same words heard twice in a minute with nothing said back in between. The silence is
# the whole signal: the speaker repeats because the first try got no answer, which is either
# the gate dropping them or the pipeline handing the same utterance over twice. Once
# answered, saying it again is conversation. Words first dropped as its own voice and
# then answered are an echo-leak (the echo guard read the same words twice and changed its
# mind); caught both times, there is nothing to raise. A line dropped for holding no words
# (had_no_words), and one always listening took from the room and the judge read as said to
# someone else (room_repeating), are not the speaker either, and neither is a second copy of
# one of those. Words the
# server did take up, whose reply it then dropped for the turn that answered (took_its_place),
# are the speaker talking over himself rather than going unanswered.
def _heard_twice(heard, answered_back, turns, opened) -> list:
    """The same words heard twice, unanswered, or dropped as an echo and then answered."""
    found = []
    for i, a in enumerate(heard):
        for b in heard[i + 1:]:
            if b["at"] - a["at"] > 60:
                break
            if not norm(a.get("text")) or norm(a.get("text")) != norm(b.get("text")):
                continue
            if any(a["at"] <= s["at"] <= b["at"] for s in answered_back):
                break
            if was_echo(a):
                # Answered means the server kept it. Dropped a second time, for whatever
                # reason of its own, is not it changing its mind about the words.
                if not b.get("discarded"):
                    found.append((b["at"], "echo-leak", f'{when(b["at"])} answered words it had dropped as its own voice at '
                                                        f'{when(a["at"])}: "{clip(b.get("text"))}"'))
                break
            if had_no_words(a) or room_repeating(a):
                break
            if took_its_place(a, turns, opened):
                break
            if had_no_words(b) or was_echo(b) or room_repeating(b):
                continue
            found.append((b["at"], "double-heard", f'{when(b["at"])} heard the same words twice in a minute with nothing '
                                                   f'said back: "{clip(b.get("text"))}"'))
            break
    return found


def _stale(heard, said) -> list:
    """Answers given after a newer question."""
    found = []
    answered = [h for h in heard if not h.get("discarded")]
    for s in said:
        if s.get("source") not in ("reply", "followup") or not s.get("asked_at"):
            continue
        newer = [h for h in answered if s["asked_at"] < h["at"] < s["at"] and h.get("qid") != s.get("qid")]
        if newer:
            found.append((s["at"], "stale", f'{when(s["at"])} answered "{clip(s.get("question"), 60)}" after a newer question '
                                            f'("{clip(newer[-1].get("text"), 60)}" at {when(newer[-1]["at"])})'))
    return found


def audit(rows, window_start):
    said = [r for r in rows if r.get("kind") == "said" and r.get("played", 0) > 0 and r.get("source") != "filler"]
    # Filler is not a reply, but the listener hears it, so it counts as an answer when telling an
    # unanswered repeat from an answered one.
    answered_back = [r for r in rows if r.get("kind") == "said"
                     and (r.get("played", 0) > 0 or r.get("filler_played"))]
    heard = [r for r in rows if r.get("kind") == "heard"]
    # Every turn the server opened, in order and by the words that started it, so one dropped
    # before it spoke can be followed to the turn that took its place. A turn that spoke takes
    # the qid: one announcement reaches every speaker, and only the copies that played were heard.
    opened = [r for r in rows if r.get("kind") == "said"]
    turns = {}
    for t in opened:
        q = t.get("qid")
        if q and (q not in turns or (t.get("played", 0) > 0 and not turns[q].get("played", 0))):
            turns[q] = t
    # What the speaker said that started each turn, by qid. A line the server threw away
    # started nothing, so it is not an ask.
    asked_for = {}
    for h in heard:
        if h.get("qid") and not h.get("discarded") and norm(h.get("text")):
            asked_for.setdefault(h["qid"], h["text"])

    found = (_said_twice(said, asked_for) + _self_heard(heard, said)
             + _heard_twice(heard, answered_back, turns, opened) + _stale(heard, said))
    found = [f for f in found if f[0] >= window_start]
    found.sort()
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--log", default=str(DATA / "speech.jsonl"))
    ap.add_argument("--report", default=str(DATA / "speech-audit.md"))
    a = ap.parse_args()

    now = time.time()
    window_start = now - a.hours * 3600
    log = Path(a.log)
    paths = [log] + sorted(log.parent.glob(log.name + ".*"))
    rows = load(paths, window_start - 1800)     # half an hour of lead-in for repeats
    found = audit(rows, window_start)

    said = sum(1 for r in rows if r.get("kind") == "said" and r["at"] >= window_start)
    heard = sum(1 for r in rows if r.get("kind") == "heard" and r["at"] >= window_start)
    cut = sum(1 for r in rows if r.get("kind") == "said" and r["at"] >= window_start and r.get("interrupted"))
    dropped = sum(1 for r in rows if r.get("kind") == "said" and r["at"] >= window_start
                  and (r.get("interrupted") or {}).get("cause") == "superseded")
    lines = [f"# Speech audit, {time.strftime('%Y-%m-%d %-I:%M %p', time.localtime(now))}", "",
             f"Last {a.hours:g} hour(s): {heard} heard, {said} said, {cut} cut off, {dropped} stale replies dropped "
             "before speaking.", ""]
    if found:
        kinds = {}
        for _, k, _ in found:
            kinds[k] = kinds.get(k, 0) + 1
        lines.append("Problems: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) + ".")
        lines.append("")
        lines += [f"- [{k}] {t}" for _, k, t in found]
    else:
        lines.append("No repeats or stale answers.")
    report = "\n".join(lines) + "\n"
    try:
        Path(a.report).write_text(report)
    except OSError:
        pass
    print(report)
    if found:
        kinds = sorted({k for _, k, _ in found})
        print(f"ROUTINE-STATUS: attention Sunday's speech log shows {len(found)} problem(s) in the last "
              f"{a.hours:g}h ({', '.join(kinds)}); see {a.report}")
    else:
        print("ROUTINE-STATUS: ok")


if __name__ == "__main__":
    main()
