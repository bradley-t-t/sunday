#!/usr/bin/env python3
"""The repeat guard: Sunday never says aloud again what he has already heard since he last
asked for it. It is enforced here, in code, at the one place every line goes to a speaker
(CubeSpeaker.speak in CubeSpeakerService.py), whatever produced the line: an answer, a follow-up,
the filler said while an answer is worked out, a /say announcement or relayed reply, a /late
answer. Nothing about it rests on the prompt.

What a line is checked against depends on what it answers:

  an answer        what was said aloud since the request it answers. A request is something
                   he said with words in it: "Sunday", "hey", "oh" ask for nothing, so an
                   answer to one of those is keyed on his request before it.
  /say answer=1    what was said since his latest request, or since ?asked= when given.
  /late            what was said since the question it answers was asked.
  /say, relayed    everything said in the last half hour: nobody asked for it.
  a command's line only what is being said at the same moment.
  a holding line   what was said in the last five minutes, whatever he asked since.

Him asking again moves the starting point, so a question asked twice is answered twice; a
holding line, which answers nothing, is the one thing it does not make new. A line is a repeat
of one said since that point when it is:

  exact      the same words once case, punctuation, contractions and numbers are put in one
             form ("11:13" is "eleven thirteen", "I'm" is "I am", "twenty-two" is "22")
  near       the same words give or take one in four that carry meaning, the same numbers
             exactly ("plant 401" is never "plant 410"), and in much the same order
  contained  word for word a part of a longer line said earlier
  restated   the same information in other words, which only a model can see: a Haiku judge.
             It is asked only when what was said since holds most of the line's telling words
             (its meaningful words and numbers, less ones too general to tell news apart), and
             its "restated" stands only when the earlier lines it names hold most of them too.
             A short line that shares a topic word ("Repeat check.") can never stand in for a
             longer one that carries facts it does not.

The first three are decided here in microseconds and cannot fail. The judge fails open: when
it errors or is slow the line is said and the failure is logged as an error.

Greetings and acknowledgements ("I'm here", "What do you need?", "Yes?", "Go ahead", "Anything
else?") and the filler said while an answer is worked out carry no news, so they are not
compared word by word. One is said only when nothing else has been said since his latest
request and in the last two minutes: an answer, an announcement or another greeting has
already told him Sunday is here.

A holding line ("Still checking on that", "I don't have a straight answer for that yet", "I'll
tell you the moment it comes back") answers nothing either, so him asking again does not make it
new the way it makes an answer new: one is said only when no holding line has been said in the
last five minutes, or when news has been said since the last one. He heard it the first time,
and saying it again tells him nothing twice.

A refused line is silent: nothing about it is said aloud. SpeechOutService.py writes it to the
speech log as {"kind": "repeat"} with the earlier line it matched, and to the main log.

    RepeatGuardService.py check "<new line>" --said "<earlier line>" [--said ...]
"""

import json
import logging
import os
import time
from collections import Counter

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from services.barge_ins import BargeInService as barge
from services.repeats.RepeatJudgeService import cited, judge, restated
from utils.commands.CommandUtility import cli_pairs
from utils.repeats.LineKindUtility import has_content, kind_of
from utils.repeats.SpokenLineUtility import Line, _contained, compare, covered, words

log = logging.getLogger("voice")

NEWS_WINDOW = float(os.environ.get("VOICE_NEWS_WINDOW", "1800"))        # what an announcement is checked against
GREETING_WINDOW = float(os.environ.get("VOICE_GREETING_WINDOW", "120"))  # a greeting after this much quiet is fine
HOLD_WINDOW = float(os.environ.get("VOICE_HOLD_WINDOW", "300"))          # a holding line after this much is fine
KEEP_FOR = 6 * 3600                 # an answer keyed on a request this old still sees what was said since
COVER = float(os.environ.get("VOICE_REPEAT_COVER", "0.6"))   # restated: the share of a line's telling
                                    # words what it repeats must hold, before the judge is asked and after


class Guard:
    """Every line said aloud lately and every request the speaker made, and the rule over them."""

    def __init__(self):
        self.lines: list = []        # Line, oldest first
        self.requests: list = []     # (when, what the speaker said) for each request with words in it
        self.calls: list = []        # when the speaker talked, asking for something or only calling
        self.version = 0             # moves whenever what counts as said changes
        self.judged: dict = {}       # (line words, ids it was judged against) -> matched text or ""

    def heard(self, at: float, text: str):
        if words(text):
            self.calls.append(at)
            self.calls = [c for c in self.calls if c > time.time() - KEEP_FOR][-500:]
        if has_content(text):
            self.requests.append((at, " ".join((text or "").split())))
            self.requests = [r for r in self.requests if r[0] > time.time() - KEEP_FOR][-500:]

    def last_request(self, before: float | None = None) -> float | None:
        """When the speaker last asked for something, at or before `before`."""
        for at, _ in reversed(self.requests):
            if before is None or at <= before + 0.5:
                return at
        return None

    def last_call(self, before: float | None = None) -> float | None:
        """When the speaker last said anything, at or before `before`, whether it asked for
        something or only called the name."""
        for at in reversed(self.calls):
            if before is None or at <= before + 0.5:
                return at
        return None

    def said(self, line: Line):
        self.lines.append(line)
        now = time.time()
        self.lines = [x for x in self.lines if now - x.at < KEEP_FOR][-2000:]
        self.version += 1

    def settle(self, qid, device, played: list):
        """An utterance ended on one speaker: what never finished playing no longer counts as said, and
        its reservation (lines recorded with no speaker) goes, since playback is recorded per speaker."""
        left = Counter(" ".join(p.split()) for p in played)
        keep = []
        for x in self.lines:
            if x.qid == qid and x.device == "" and qid is not None:
                self.version += 1
                continue
            if x.qid == qid and x.device == device:
                if left[x.text] > 0:
                    left[x.text] -= 1
                else:
                    self.version += 1
                    continue
            keep.append(x)
        self.lines = keep

    def earlier(self, line: Line, since: float) -> list:
        """Content since `since` to compare this line with: other utterances, and this one on the same
        speaker only, so one announcement on two speakers is not a repeat. Of two announcements reserved at
        once, only the later is held against the other, so they cannot refuse each other."""
        mine = next((x.id for x in self.lines if x.qid == line.qid and x.device == ""), None)
        return [x for x in self.lines if x.at >= since and x.kind == "content" and x is not line
                and (x.qid != line.qid or x.device == line.device)
                and not (mine and x.device == "" and x.id > mine)]

    def holding(self, line: Line) -> dict:
        """The verdict on a line that only says the answer is not here yet: refused when this reply already said it,
        or when one was said in the last HOLD_WINDOW with no news since, whatever was asked again."""
        held = [x for x in self.lines if x.at >= line.at - HOLD_WINDOW and x.kind == "holding"]
        for x in reversed(held):
            if x.qid == line.qid and x.device == line.device:
                rule = compare(line, x)
                if rule:
                    return {"say": False, "rule": rule, "matched": x}
        prior = [x for x in held if x.qid != line.qid]
        if prior and not [x for x in self.lines if x.kind == "content" and x.at > prior[-1].at]:
            return {"say": False, "rule": "holding", "matched": prior[-1]}
        return {"say": True, "ask": []}

    def decide(self, line: Line, since: float, greet_since: float) -> dict:
        """The deterministic verdict on one line. {"say": False, "rule", "matched"} refuses it;
        {"say": True, "ask": [...]} says it unless the judge finds it restates one of "ask"."""
        if line.kind in ("greeting", "filler"):
            prior = [x for x in self.lines if x.at >= greet_since and x.qid != line.qid]
            if prior:
                return {"say": False, "rule": "greeting", "matched": prior[-1]}
            return {"say": True, "ask": []}
        if line.kind == "holding":
            return self.holding(line)
        earlier = self.earlier(line, since)
        for x in reversed(earlier):
            rule = compare(line, x)
            if rule:
                return {"say": False, "rule": rule, "matched": x}
        # A line can also sit inside an earlier answer said as several sentences.
        whole: dict = {}
        for x in earlier:
            if x.qid != line.qid:
                whole.setdefault((x.qid, x.device), []).append(x)
        for parts in whole.values():
            if len(parts) > 1:
                joined = Line(" ".join(p.text for p in parts), parts[0].at, parts[0].qid, parts[0].device)
                if _contained(line, joined):
                    return {"say": False, "rule": "contained", "matched": joined}
        # The judge is asked only when what was said since holds most of what this line tells:
        # a line carrying facts nobody said is new, however many topic words it shares.
        ask = [x for x in earlier if x.qid != line.qid and line.telling & x.telling]
        return {"say": True, "ask": ask if covered(line, ask) >= COVER else []}

    def cached(self, line: Line, against: list):
        key = (tuple(line.words), tuple(x.id for x in against))
        return self.judged.get(key)

    def remember(self, line: Line, against: list, matched: str):
        self.judged[(tuple(line.words), tuple(x.id for x in against))] = matched
        if len(self.judged) > 400:
            for k in list(self.judged)[:200]:
                self.judged.pop(k, None)

    def seed(self, records: list):
        """Rebuild the record from the speech log after a restart, so a restart is never a
        reason to say again what the listener heard a minute before it."""
        now = time.time()
        for r in records:
            at = r.get("at", 0)
            if now - at > KEEP_FOR:
                continue
            if r.get("kind") == "heard" and not r.get("discarded") and not r.get("command"):
                self.heard(at, r.get("text", ""))
            elif r.get("kind") == "said":
                played = (r.get("sentences") or [])[: r.get("played", 0)]
                for i, s in enumerate(played):
                    kind = kind_of(s)
                    self.lines.append(Line(s, at + i * 0.01, r.get("qid"), r.get("device"), kind, r.get("source", "")))
                for s in r.get("filler_played") or []:
                    self.lines.append(Line(s, at, r.get("qid"), r.get("device"), "filler", r.get("source", "")))
        self.lines.sort(key=lambda x: x.at)
        self.requests.sort()
        self.calls.sort()
        self.version += 1


async def vet(guard: Guard, lines: list, since: float, greet_since: float, use_judge: bool = True) -> list:
    """Per line, in order: {"say": True} or {"say": False, "rule", "matched", "by", "ms"}. Rules first,
    then one judge call for every line left; verdicts are cached so no question is asked twice."""
    out = []
    pending = []          # (index, line, what it is compared with) for the judge
    for i, line in enumerate(lines):
        d = guard.decide(line, since, greet_since)
        if not d["say"]:
            out.append({"say": False, "rule": d["rule"], "matched": d["matched"], "by": "code", "ms": 0})
            continue
        out.append({"say": True, "by": "code", "ms": 0})
        if d["ask"]:
            hit = guard.cached(line, d["ask"])
            if hit is None:
                pending.append((i, line, d["ask"]))
            elif hit:
                out[i] = {"say": False, "rule": "restated", "matched": Line(hit, 0), "by": "judge", "ms": 0}
    if pending and use_judge:
        against = sorted({x.id: x for _, _, ask in pending for x in ask}.values(), key=lambda x: x.at)
        v = await restated([line for _, line, _ in pending], against)
        for k, (i, line, ask) in enumerate(pending):
            quotes = v["repeats"].get(k)
            if quotes is None:
                if v["by"] == "judge":
                    guard.remember(line, ask, "")
                out[i] = {"say": True, "by": v["by"], "ms": v["ms"], "why": v["why"]}
                continue
            # The judge's "restated" stands only when the lines it names hold most of what this
            # line tells. Otherwise it is new information, and it is said.
            olds = cited(quotes, ask)
            share = covered(line, olds)
            if share < COVER:
                guard.remember(line, ask, "")
                log.info("repeat judge overruled: it named %s, which holds %d%% of what this line tells, "
                         "under %d%%; saying it: %s", [x.text[:60] for x in olds] or quotes[:2],
                         share * 100, COVER * 100, line.text[:160])
                out[i] = {"say": True, "by": "judge", "ms": v["ms"], "overruled": True,
                          "why": f"named lines hold {share:.0%} of it"}
                continue
            old = Line(" ".join(x.text for x in olds), olds[-1].at, olds[-1].qid, olds[-1].device) \
                if len(olds) > 1 else olds[0]
            guard.remember(line, ask, old.text)
            out[i] = {"say": False, "rule": "restated", "matched": old, "by": "judge", "ms": v["ms"],
                      "covered": round(share, 2)}
    return out


def since_for(guard: Guard, source: str, now: float, question: str = "", asked_at: float | None = None,
              anchor: float | None = None) -> float:
    """The moment from which a line from this source must not repeat what was said: the request it
    answers (reply, followup), the anchor if given, the last half hour (say, relay), else now."""
    if anchor is not None:
        return anchor
    if source in ("reply", "followup") and asked_at:
        return asked_at if has_content(question) else (guard.last_request(asked_at) or asked_at - NEWS_WINDOW)
    if source in ("say", "relay"):
        return now - NEWS_WINDOW
    return now


def greeting_since(guard: Guard, now: float) -> float:
    """Anything said after this refuses a greeting: the speaker's last talk, at most
    GREETING_WINDOW back. The bare name counts: met with silence, the speaker calls again."""
    return max(guard.last_call(now) or 0.0, guard.last_request(now) or 0.0, now - GREETING_WINDOW)


async def _check_cli(argv):
    new, said = argv[0], []
    for flag, value in cli_pairs(argv[1:]):
        if flag == "--said":
            said.append(value)
    guard = Guard()
    t0 = time.time() - 60
    for k, s in enumerate(said):
        guard.said(Line(s, t0 + k, f"old{k}", "cube", kind_of(s)))
    lines = [Line(s, time.time(), "new", "cube", kind_of(s))
             for s in barge.sentences(new)]
    v = await vet(guard, lines, t0 - 1, t0 - 1)
    for line, r in zip(lines, v):
        print(json.dumps({"text": line.text, "say": r["say"], "rule": r.get("rule", ""), "by": r.get("by"),
                          "ms": r.get("ms"), "matched": r["matched"].text if not r["say"] else ""}))
    judge.close()


if __name__ == "__main__":
    barge.run_cli(_check_cli, __doc__)
