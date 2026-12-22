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
from constants.profiles import OwnerConfig as owner_config
from utils.files.FileUtility import prompt_text
from utils.texts.TextUtility import clock
from utils.commands.CommandUtility import cli_pairs

_render = owner_config.render
log = logging.getLogger("voice")

NEWS_WINDOW = float(os.environ.get("VOICE_NEWS_WINDOW", "1800"))        # what an announcement is checked against
GREETING_WINDOW = float(os.environ.get("VOICE_GREETING_WINDOW", "120"))  # a greeting after this much quiet is fine
HOLD_WINDOW = float(os.environ.get("VOICE_HOLD_WINDOW", "300"))          # a holding line after this much is fine
KEEP_FOR = 6 * 3600                 # an answer keyed on a request this old still sees what was said since
NEAR_EXTRA = 0.25                   # near: the longer line may add this share of meaningful words
NEAR_ORDER = 0.6                    # and the two must line up this well, word for word
CONTAINED = 0.85                    # contained: this share of the line, in runs of 2+ words, inside an earlier one
CONTAINED_MIN = 4                   # meaningful words a line needs before containment alone condemns it
COVER = float(os.environ.get("VOICE_REPEAT_COVER", "0.6"))   # restated: the share of a line's telling
                                    # words what it repeats must hold, before the judge is asked and after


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


# Words too general to tell one piece of news from another. Only coverage skips them; the exact,
# near and contained rules still compare every meaningful word.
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
        # What it tells: its meaningful words less the general ones, and its numbers.
        self.telling = {w for w in self.content if w not in _GENERIC} | set(self.nums)
        self.qid, self.device, self.kind, self.source = qid, device, kind, source

    def __repr__(self):
        return f"Line({self.text!r}, {self.kind}, {self.qid})"


def _contained(short: Line, long: Line) -> bool:
    """Whether every meaningful word of short is in long and most of it lines up in runs of 2+ words.
    One word swapped ("Dallas" for "Austin") is not containment."""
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
    """The share of the new line's telling words the earlier lines hold between them; a line can only
    restate what was said when this is most of it. No telling words: never covered."""
    if not new.telling:
        return 0.0
    have = set().union(*(x.telling for x in earlier)) if earlier else set()
    return len(new.telling & have) / len(new.telling)


# A line made only of these asks for nothing, so it never moves the point answers are checked from;
# it is still the speaker talking, so Guard.calls keeps it and a greeting may answer it.
_NOT_ASKING = set("sunday hey hi hello oh ohh um umm uh uhh hmm hm mm mmm mhm ah ahh er erm yo so well like huh".split())


def has_content(heard: str) -> bool:
    """Whether what the speaker said asks for anything: anything beyond the wake word and sounds."""
    return any(w not in _NOT_ASKING for w in words(heard))


_NAMES = tuple(dict.fromkeys(w for w in (str(owner_config.get("user.name", "")).split()[:1]
                                          + str(owner_config.get("assistant.name", "Sunday")).split()[:1])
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
    """A line that only says Sunday is here or invites the speaker to talk: "I'm here", "What do you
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


# A holding line says only that the answer is not here yet: it answers nothing, so being asked
# again does not make it new. Each shape is matched against a whole clause, in the compared form
# ("I'm" is "i am", "one" is "1"), so a line that names anything of its own is never one of them.
_HOLD_LEAD = set("and so but okay ok well oh right alright now then also".split())
_HOLDING_SHAPES = [
    # still at it
    r"(?:i am |we are )?still (?:checking|looking|working|digging|going|running|waiting|at it|on it"
    r"|on that|on this)(?:(?: on| into| through| for| at)? (?:that|it|this|them|those))?(?: 1)?",
    r"(?:i am )?(?:checking|looking|working) on (?:that|it|this)(?: 1)?(?: (?:now|still))?",
    # nothing to give yet
    r"(?:i )?(?:do not|cannot) (?:have|give you) (?:a |an |the )?"
    r"(?:straight |clear |real |firm |full |good )?(?:answer|read|verdict|result|number)"
    r"(?:(?: on| for)? (?:that|it|this|you))?(?: yet)?",
    r"(?:i have )?(?:no|nothing) (?:word |answer |news |result )?(?:back )?yet",
    r"(?:there is |i have )?(?:no|not) (?:word|answer|news|result) (?:back )?yet",
    # the promise to come back with it
    r"(?:i will|i am going to) (?:tell|let) you (?:know )?(?:as soon as|the moment|the second|when"
    r"|once) (?:it|i|that|they) (?:comes? back|come back|know|hear|hears? back|have it|has it"
    r"|lands?|is done|are done|finish(?:es)?|turns? up)",
    r"(?:i will|i am going to) (?:come|get) back to you(?:(?: on| about)? (?:that|it|this))?(?: 1)?",
    # it is still out there
    r"(?:it|that|this) is still (?:running|going|working|out|open)",
    r"(?:i am )?(?:waiting|hanging) on (?:it|that|them|a reply|an answer|the result)",
    # asking for a moment
    r"(?:just )?give me (?:a|1) (?:minute|moment|second|sec|bit)(?:(?: on| with)? (?:that|it|this))?(?: 1)?",
    r"(?:that|this)(?: 1)? is taking (?:a (?:minute|moment|bit|while)"
    r"|longer than (?:i |we )?(?:would like|expected|thought))",
]
_HOLDING = re.compile("|".join(f"(?:{shape})" for shape in _HOLDING_SHAPES))


def is_holding(text: str) -> bool:
    """A line that only says the answer is not here yet: "Still checking on that", "I don't have a
    straight answer for that yet", "I'll tell you the moment it comes back". Every clause of it must
    be nothing but the wait, so "Still checking the 401 schedule" carries news and is not one."""
    parts = [p for p in re.split(r"[,.;:!?\u2014-]+\s*", text or "") if p.strip()]
    if not parts:
        return False
    for part in parts:
        ws = words(part)
        while ws and ws[0] in _HOLD_LEAD:
            ws.pop(0)
        if not ws or not _HOLDING.fullmatch(" ".join(ws)):
            return False
    return True


def kind_of(text: str) -> str:
    """What one line said aloud is: a greeting, a holding line that says the answer is not here
    yet, or content that carries news. Every path that records or vets a line decides it here."""
    return "greeting" if is_greeting(text) else "holding" if is_holding(text) else "content"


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
        speaker only, so one announcement on two speakers is not a repeat."""
        return [x for x in self.lines if x.at >= since and x.kind == "content" and x is not line
                and (x.qid != line.qid or x.device == line.device)]

    def holding(self, line: Line) -> dict:
        """The verdict on a line that only says the answer is not here yet. It answers nothing, so a
        question asked again does not make it new: one already said in the last HOLD_WINDOW, with no
        news said since, has told the listener this. The same words twice inside one reply are a
        repeat whatever they say, so that is checked first."""
        held = [x for x in self.lines if x.at >= line.at - HOLD_WINDOW and x.kind == "holding"]
        for x in reversed(held):
            if x.qid == line.qid:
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
