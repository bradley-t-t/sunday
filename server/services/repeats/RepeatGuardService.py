#!/usr/bin/env python3
"""The repeat guard: Sunday never says aloud again what he has already heard since he last
asked for it. It is enforced here, in code, at the one place every line goes to a speaker
(CubeSession.speak in VoiceServer.py), whatever produced the line: an answer, a follow-up,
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

Him asking again moves the starting point, so a question asked twice is answered twice. A
line is a repeat of one said since that point when it is:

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

A refused line is silent: nothing about it is said aloud. SpeechOutService.py writes it to the
speech log as {"kind": "repeat"} with the earlier line it matched, and to the main log.

    RepeatGuardService.py check "<new line>" --said "<earlier line>" [--said ...]
"""

import asyncio
import difflib
import itertools
import json
import logging
import os
import re
import time
from collections import Counter

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from services.barge_ins import BargeInService as barge
from services.claude_sessions import ClaudeCLIService as claude_cli
from constants.profiles import MTOAConfig as mtoa_config
from utils.files.FileUtility import prompt_text
from utils.texts.TextUtility import clock
from utils.commands.CommandUtility import cli_pairs

_render = mtoa_config.render
log = logging.getLogger("voice")

NEWS_WINDOW = float(os.environ.get("VOICE_NEWS_WINDOW", "1800"))        # what an announcement is checked against
GREETING_WINDOW = float(os.environ.get("VOICE_GREETING_WINDOW", "120"))  # a greeting after this much quiet is fine
KEEP_FOR = 6 * 3600                 # an answer keyed on a request this old still sees what was said since
NEAR_EXTRA = 0.25                   # near: the longer line may add this share of meaningful words
NEAR_ORDER = 0.6                    # and the two must line up this well, word for word
CONTAINED = 0.85                    # contained: this share of the line, in runs of 2+ words, inside an earlier one
CONTAINED_MIN = 4                   # meaningful words a line needs before containment alone condemns it
COVER = float(os.environ.get("VOICE_REPEAT_COVER", "0.6"))   # restated: the share of a line's telling
                                    # words what it repeats must hold, before the judge is asked and after

# ---------------------------------------------------------------- one form for every line

# Words that carry no meaning of their own. "not", "no" and "never" are not among them:
# "the site is live" and "the site is not live" are different news.
_STOP = set("""a an the is are was were be been being am to of in on at for and or but it its this that
these those i you he she we they me him her us them my your his our their so do does did as by with from
will would shall have has had just then there here up out about into over than also very really can could
should may might must get got gets getting go goes going one ones all any some there's oh well okay ok yes
yeah sure right now""".split()) | {barge.ORDINAL_MARK}


def _stem(w: str) -> str:
    """Enough to make "sites" and "site", "built" and "builds" one word on both sides."""
    if w.isdigit() or len(w) <= 3:
        return w
    for end, keep in (("ing", 4), ("ies", 3), ("ed", 3), ("es", 3), ("s", 3)):
        if w.endswith(end) and len(w) - len(end) >= keep and not w.endswith("ss"):
            return w[: -len(end)] + ("y" if end == "ies" else "")
    return w


# The words of a line in one form: lower case, contractions spelled out, punctuation gone, and
# each number as one token however it was written or said, the same reading barge.strip_echo uses.
words = barge.compared_words


# Words that carry meaning but not news: too general to tell one piece of news from another,
# so they never count towards a line being covered by what was said before it. Only coverage
# reads this; the exact, near and contained rules still compare every meaningful word.
_GENERIC_WORDS = """only every each when before after through already more most less much many still again even
too what which who whom how why where because if while until since both other another such same own around
anything anywhere nothing something someone anyone everything everywhere somewhere thing things way lot lots
see saw seen said say says tell told know knew think make made need want like let keep put take come came back
off under"""


class Line:
    """One thing said aloud, or about to be."""
    _ids = itertools.count(1)
    __slots__ = ("id", "at", "text", "words", "content", "nums", "telling", "qid", "device", "kind", "source")

    def __init__(self, text: str, at: float = 0.0, qid=None, device=None, kind: str = "content", source: str = ""):
        self.id = next(Line._ids)
        self.at = at or time.time()
        self.text = " ".join((text or "").split())
        self.words = words(self.text)
        self.nums = Counter(w for w in self.words if w.isdigit())
        self.content = Counter(_stem(w) for w in self.words if not w.isdigit() and w not in _STOP)
        # What it tells him: its meaningful words less the general ones, and its numbers.
        self.telling = {w for w in self.content if w not in _GENERIC} | set(self.nums)
        self.qid, self.device, self.kind, self.source = qid, device, kind, source

    def __repr__(self):
        return f"Line({self.text!r}, {self.kind}, {self.qid})"


def _contained(short: Line, long: Line) -> bool:
    """short is word for word a part of long: every meaningful word of it is there, and most of
    it lines up in runs of two or more words, in order. One word swapped is not containment:
    "the plan for the Dallas site is final" is not inside "the plan for the Austin site is final"."""
    if sum(short.content.values()) < CONTAINED_MIN or short.nums - long.nums or short.content - long.content \
            or len(short.words) > len(long.words):
        return False
    blocks = difflib.SequenceMatcher(None, short.words, long.words, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size >= 2) >= CONTAINED * len(short.words)


def compare(new: Line, old: Line) -> str:
    """"exact", "near", "contained" or "" for a new line against one said earlier."""
    if new.words and new.words == old.words:
        return "exact"
    if new.nums == old.nums and (new.content or old.content):
        short, long = sorted((new.content, old.content), key=lambda c: sum(c.values()))
        extra = sum((long - short).values())
        if not (short - long) and extra <= int(NEAR_EXTRA * sum(long.values())) and \
                difflib.SequenceMatcher(None, new.words, old.words, autojunk=False).ratio() >= NEAR_ORDER:
            return "near"
    if _contained(new, old):
        return "contained"
    return ""


_GENERIC = {_stem(w) for w in _GENERIC_WORDS.split()}


def covered(new: Line, earlier: list) -> float:
    """The share of the new line's telling words that the earlier lines hold between them.
    A line can only restate what was said when this is most of it: "Repeat check." holds two
    of the nineteen in "My answers never went through the repeat check, only announcements
    did, so I now check every line in code before it reaches the speaker", and the facts in
    the other seventeen were never said. A line with no telling words is never covered."""
    if not new.telling:
        return 0.0
    have = set().union(*(x.telling for x in earlier)) if earlier else set()
    return len(new.telling & have) / len(new.telling)


# ---------------------------------------------------------------- greetings and his requests

# Sounds and the wake word, which ask for nothing. A line of his made only of these is not a
# request, so it does not move the starting point and never earns a greeting of its own.
_NOT_ASKING = set("sunday hey hi hello oh ohh um umm uh uhh hmm hm mm mmm mhm ah ahh er erm yo so well like huh".split())


def has_content(heard: str) -> bool:
    """Whether what he said asks for anything: anything beyond the wake word and sounds."""
    return any(w not in _NOT_ASKING for w in words(heard))


_NAMES = tuple(dict.fromkeys(w for w in (str(mtoa_config.get("user.name", "")).split()[:1]
                                          + str(mtoa_config.get("assistant.name", "Sunday")).split()[:1])
                              for w in [w.lower()] if w))
_GREETING_LEAD = set("yes yeah yep yup hi hey hello sure okay ok oh right alright so well mhm".split()) | set(_NAMES)
_GREETINGS = {" ".join(words(p)) for p in """i'm here|i'm still here|still here|right here|here|i'm listening|listening|
i'm all ears|all ears|what do you need|what do you need me to do|what can i do for you|what can i help with|
what can i help you with|how can i help|how can i help you|how can i help you today|what's up|what is it|
what would you like|what would you like me to do|what do you want|what else|anything else|is there anything else|
what else can i do for you|anything else i can help with|anything else you need|go ahead|go on|i'm ready|
ready when you are|you called|you rang|did you need something|do you need something|need something|
what did you need|what can i do|at your service|talk to me|i'm back|i'm here for you|yes i'm here""".split("|")}


def is_greeting(text: str) -> bool:
    """A line that only says Sunday is here or invites him to talk: "I'm here", "What do you
    need?", "Yes?", "Hey, go ahead". "Yes." answering a question is not one."""
    parts = [p for p in re.split(r"[,.;:!?—-]+\s*", text or "") if p.strip()]
    if not parts:
        return False
    for i, part in enumerate(parts):
        ws = words(part)
        lead = []
        while ws and ws[0] in _GREETING_LEAD:
            lead.append(ws.pop(0))
        while ws and ws[-1] in _NAMES:
            ws.pop()
        if ws:
            if " ".join(ws) not in _GREETINGS:
                return False
        elif not (text.rstrip().endswith("?") or {"hi", "hey", "hello"} & set(lead)
                  or len(parts) > 1 and lead):
            return False
    return True


# ---------------------------------------------------------------- what has been said

class Guard:
    """Every line said aloud lately and every request he made, and the rule over them."""

    def __init__(self):
        self.lines: list = []        # Line, oldest first
        self.requests: list = []     # (when, what he said) for each request with words in it
        self.version = 0             # moves whenever what counts as said changes
        self.judged: dict = {}       # (line words, ids it was judged against) -> matched text or ""

    # what he asked

    def heard(self, at: float, text: str):
        if has_content(text):
            self.requests.append((at, " ".join((text or "").split())))
            self.requests = [r for r in self.requests if r[0] > time.time() - KEEP_FOR][-500:]

    def last_request(self, before: float | None = None) -> float | None:
        """When he last asked for something, at or before `before`."""
        for at, _ in reversed(self.requests):
            if before is None or at <= before + 0.5:
                return at
        return None

    # what was said

    def said(self, line: Line):
        self.lines.append(line)
        now = time.time()
        self.lines = [x for x in self.lines if now - x.at < KEEP_FOR][-2000:]
        self.version += 1

    def settle(self, qid, device, played: list):
        """An utterance has ended on one speaker: anything of it that never finished playing
        was not heard, so it no longer counts as said. Its reservation (the lines recorded
        with no speaker when it was sent out) goes too: what played is recorded per speaker."""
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

    # the rule

    def earlier(self, line: Line, since: float) -> list:
        """Content said since `since` that this line is compared with: anything another
        utterance said, and what this one already said on the same speaker. The same
        announcement on two speakers at once is one line, not a repeat."""
        return [x for x in self.lines if x.at >= since and x.kind == "content" and x is not line
                and (x.qid != line.qid or x.device == line.device)]

    def decide(self, line: Line, since: float, greet_since: float) -> dict:
        """The deterministic verdict on one line. {"say": False, "rule", "matched"} refuses it;
        {"say": True, "ask": [...]} says it unless the judge finds it restates one of "ask"."""
        if line.kind in ("greeting", "filler"):
            prior = [x for x in self.lines if x.at >= greet_since and x.qid != line.qid]
            if prior:
                return {"say": False, "rule": "greeting", "matched": prior[-1]}
            return {"say": True, "ask": []}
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
        reason to say again what he heard a minute before it."""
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
                    kind = "greeting" if is_greeting(s) else "content"
                    self.lines.append(Line(s, at + i * 0.01, r.get("qid"), r.get("device"), kind, r.get("source", "")))
                for s in r.get("filler_played") or []:
                    self.lines.append(Line(s, at, r.get("qid"), r.get("device"), "filler", r.get("source", "")))
        self.lines.sort(key=lambda x: x.at)
        self.requests.sort()
        self.version += 1


# ---------------------------------------------------------------- the judge, for restatements

JUDGE_PROMPT = _render(prompt_text("repeat_judge_prompt.md"))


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


async def vet(guard: Guard, lines: list, since: float, greet_since: float, use_judge: bool = True) -> list:
    """The verdict on each of several lines about to be said in this order: a dict per line,
    {"say": True} or {"say": False, "rule", "matched", "by", "ms"}. Deterministic rules first;
    one judge call covers every line that shares enough with something said, and its
    verdicts are kept so the same question is never asked twice."""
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
            # line tells him. Otherwise it is new information, and it is said.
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
    """Where the comparison starts for a line from this source: what was said aloud from this
    moment on is what it must not repeat.

      reply, followup  the request it answers; an answer to "Sunday" or "hey" alone answers
                       his request before it
      anchor given     /say answer=1 (his latest request, or ?asked=) and /late (when asked)
      say, relay       the last half hour: an announcement answers nothing he asked
      anything else    now: a command's confirmation only refuses what is said at the same moment"""
    if anchor is not None:
        return anchor
    if source in ("reply", "followup") and asked_at:
        return asked_at if has_content(question) else (guard.last_request(asked_at) or asked_at - NEWS_WINDOW)
    if source in ("say", "relay"):
        return now - NEWS_WINDOW
    return now


def greeting_since(guard: Guard, now: float) -> float:
    """A greeting is refused when anything was said from here on: since his latest request,
    and within the last two minutes."""
    return max(guard.last_request(now) or 0.0, now - GREETING_WINDOW)


async def _check_cli(argv):
    new, said = argv[0], []
    for flag, value in cli_pairs(argv[1:]):
        if flag == "--said":
            said.append(value)
    guard = Guard()
    t0 = time.time() - 60
    for k, s in enumerate(said):
        guard.said(Line(s, t0 + k, f"old{k}", "cube"))
    lines = [Line(s, time.time(), "new", "cube", "greeting" if is_greeting(s) else "content")
             for s in barge.sentences(new)]
    v = await vet(guard, lines, t0 - 1, t0 - 1)
    for line, r in zip(lines, v):
        print(json.dumps({"text": line.text, "say": r["say"], "rule": r.get("rule", ""), "by": r.get("by"),
                          "ms": r.get("ms"), "matched": r["matched"].text if not r["say"] else ""}))
    judge.close()


if __name__ == "__main__":
    barge.run_cli(_check_cli, __doc__)
