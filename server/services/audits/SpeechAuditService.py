#!/usr/bin/env python3
"""Flag repeats, self-heard, double-heard, echo-leak, stale, stale-wait and late-relay lines in the speech log.
Usage: SpeechAuditService.py [--hours 1] [--log ...] [--report ...]; ends with the routine status line."""

import argparse
import difflib
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]  # the top of server/
DATA = HERE / "data"

sys.path.insert(0, str(HERE))  # the top of server/, for the import below
from services.waits import WaitLineService as waits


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


# Two lines that differ only in a number still score as similar, so the repeat rules compare
# numbers too. The self-heard rule doesn't: the mic mangles numbers ("twenty eight" as "128").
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
    """The same line said twice. A cut-off reply loses its later numbers, so a prefix of the other's
    numbers still matches; a different number in the same place does not."""
    na, nb = numbers(a), numbers(b)
    short, long = sorted((na, nb), key=len)
    return long[:len(short)] == short and similar(a, b)


# The wake word as the transcript spells it ("Monday, what time is it?"). Wider than
# nonspeech.SUNDAY_LIKE and kept local, so a loose log reading never widens what the gate wakes on.
ASK_NOISE = re.compile(r"^(?:sunday|sundays|sunday's|sundae|sundaes|someday|sonday|sundy"
                       r"|monday|mondays|sunny|hey|ok|okay|yo|um|uh|so|and)$")


# Asking to hear something again, so the repeat it asks for is not a fault, as in the repeat
# guard. It must be the whole utterance: "What did you say about the roofer?" is a new question.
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
    """The questions in what the speaker said, wake word and order removed, so one ask spelled many
    ways matches. Fragments of a few words are dropped: "thanks" is not an ask."""
    parts = []
    for chunk in re.split(r"[.!?;,]+", text or ""):
        k = without_noise(chunk)
        if len(k) >= 8 and k not in parts:
            parts.append(k)
    return parts


def was_echo(rec: dict) -> bool:
    """The server dropped this line because it recognised its own voice in it."""
    return str(rec.get("discarded", "")).startswith("its own voice")


# Drop reasons that mean the line held nothing to answer, so silence after it is not a fault.
# Any other drop reason, twice in a minute, is the gate dropping the speaker.
NOTHING_TO_ANSWER = re.compile(r"^(?:no words\b|under \d+ words?\b|filler\b)")


def had_no_words(rec: dict) -> bool:
    """The server dropped this line for having nothing in it to answer."""
    return bool(NOTHING_TO_ANSWER.match(str(rec.get("discarded") or "")))


# Always listening mostly hears the room, so a line the judge read as said to someone else was
# rightly left unanswered. A drop on the voiceprint alone, or with no verdict, is still a fault.
def room_repeating(rec: dict) -> bool:
    """Always listening heard this line, and the judge read it as said to someone else."""
    return (rec.get("speaker") or {}).get("kind") == "always listening" \
        and "not said to Sunday" in str(rec.get("discarded") or "")


def dropped_for_newer(turn: dict) -> float:
    """The moment the server threw this reply away unspoken to answer newer words, if it did."""
    cut = turn.get("interrupted") or {}
    return float(cut.get("at") or 0) if cut.get("cause") == "superseded" else 0.0


# Words said again while the first reply is being worked out drop that reply, so the silence is
# not a fault. Following the turns forward still catches a question that is never answered.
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


# A device named with "test" or "fake" as a word is a harness: its replays look exactly like
# double-heard lines, so no rule sees it.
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


# The same answer to the same question asked twice is not a repeat. Sentences are compared too:
# one ask rarely reaches the log twice as the same string ("Monday, what time is it?").
def _asked_again(a, b, asked_for):
    if a.get("qid") == b.get("qid"):
        return False
    qa, qb = asked_for.get(a.get("qid")), asked_for.get(b.get("qid"))
    if not qa or not qb:
        return False
    # The name on its own is one ask however it reaches the log ("Sunday", "Hey Sunday"), and each
    # call is answered, so the same greeting to two of them is not a line said again.
    if not without_noise(qa) and not without_noise(qb):
        return True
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


# A repeat with no reply between means the first try got no answer. Lines with no words, room
# talk and replies dropped for a newer turn are skipped (had_no_words, room_repeating, took_its_place).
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


# An answer sent out while the wait line covering it was still being heard: two voices at once.
# It is read from sent_at, when the answer went out, and not from answer_at, when it came back: when a
# question is answered is the model's doing and no fault of the server's, and an answer that lands
# mid-line is held until the line is over (VoiceServer.wait_line_left). A row from before sent_at was
# written has only answer_at to go on, and is read the old way.
def _stale_waits(rows) -> list:
    """Wait lines still being heard when their answer was said: "still on it" under a done answer."""
    lines = {r.get("qid"): r for r in rows if r.get("kind") == "wait" and r.get("qid")}
    found = []
    for a in rows:
        if a.get("kind") != "wait_answer" or a.get("here") or not a.get("voiced_at"):
            continue
        out = a.get("sent_at") or a.get("answer_at")
        if not out:
            continue
        w = lines.get(a.get("qid")) or {}
        if out < a["voiced_at"] + waits.speaking_s(w.get("line")):
            found.append((out, "stale-wait", f'{when(out)} the answer to "{clip(w.get("heard"), 60)}" was said '
                                             f'while "{clip(w.get("line"), 60)}" was still playing'))
    return found


def audit(rows, window_start):
    said = [r for r in rows if r.get("kind") == "said" and r.get("played", 0) > 0 and r.get("source") != "filler"]
    # Filler is not a reply, but the listener hears it, so it counts as an answer when telling an
    # unanswered repeat from an answered one.
    answered_back = [r for r in rows if r.get("kind") == "said"
                     and (r.get("played", 0) > 0 or r.get("filler_played"))]
    heard = [r for r in rows if r.get("kind") == "heard"]
    # Every turn opened, in order, so one dropped before it spoke can be followed to the turn that
    # took its place.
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
             + _heard_twice(heard, answered_back, turns, opened) + _stale(heard, said) + _stale_waits(rows))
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
    twins = sum(1 for r in rows if r.get("kind") == "twin" and r["at"] >= window_start)
    swapped = sum(1 for r in rows if r.get("kind") == "wait_swapped" and r["at"] >= window_start)
    lines = [f"# Speech audit, {time.strftime('%Y-%m-%d %-I:%M %p', time.localtime(now))}", "",
             f"Last {a.hours:g} hour(s): {heard} heard, {said} said, {cut} cut off, {dropped} stale replies dropped "
             f"before speaking, {twins} questions heard on the phone and in the house answered once, {swapped} wait "
             "lines replaced by their answer.", ""]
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
