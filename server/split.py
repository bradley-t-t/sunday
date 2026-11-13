#!/usr/bin/env python3
"""Splitting a request into parts that are worked on at the same time.

Every request he makes is judged, as it starts being answered, for whether it is really
several separate things ("What's the weather in Denver, is my site up, and start a job to fix
the footer"). One thing goes on as before. Several go to parts of their own, each answered on
its own session side by side, so the slowest part sets the wait instead of the sum of them.

The judge comes in two steps, so a plain request costs nothing:

- Code first (maybe_several): a short request with no joining word in it ("and", "also",
  "then", a second question) is one thing, judged in no time and never sent to a model.
- Anything else goes to a small model on a warm spare (Splitter), with SPLIT_PROMPT. It answers
  ONE for one thing, seen on its first word, or the parts, one line each in his own words,
  carrying what it needs from the rest. Code checks what comes back (parse,
  grounded): two to four parts, each an "ask" (a question, a check, a quick action) or a
  "work" (real work that takes minutes, which becomes a background job), none adding words he
  never said. Anything else, or no answer within JUDGE_TIMEOUT, is one thing.

The judge runs beside the answer, never in front of it: the agent and the quick voice start on
the whole request at the same moment, and a split only takes over while nothing has been said
and nothing has been done.

    split.py selftest          the code judge, the parser and the lines, no model calls
    split.py try "<request>"   the whole judge on one request, model included
"""

import asyncio
import json
import os
import re
import sys
import time

import fast

MAX_PARTS = 4
JUDGE_TIMEOUT = float(os.environ.get("VOICE_SPLIT_TIMEOUT", "4"))

SPLIT_PROMPT = """You judge one request someone said aloud to their home voice assistant: does it ask for two or more separate things? The assistant works on separate things at the same time, each on its own, so splitting them brings every answer sooner.

Reply ONE, and nothing else, when it asks for one thing. That includes:
- one thing, however long or complicated;
- the same question about several days, or one question that one source answers as a whole ("what's on my calendar today and tomorrow", "how are my sites doing");
- steps where one needs another's result ("find the number and text it to Bob", "check the site and fix it if it's down", "look them up and tell me which is cheaper");
- a request with its own details or reason ("text Bob I'm late because of traffic and I'll be there at six");
- anything unclear.

Otherwise, when it asks for two to four separate things that each make sense alone, reply with one line per thing and nothing else:
ask: <the thing>
work: <the thing>

- Different questions are separate things, however short each one is and even when both are about his own things ("is my site up? how many previews went out today?", "is taylorurl.com up, and is the error reporter running?", "what time is it and what's the weather?", "turn off the lights and play some jazz"), and so are things joined by "then" when neither needs the other's result ("check my calendar for tomorrow, then start a job to fix the footer").
- Write each thing on its own, as he would have asked it alone, in his words. Carry over every name, place, time and detail it needs from the rest: "the weather in Denver and Austin" is "ask: What's the weather in Denver?" and "ask: What's the weather in Austin?". Never add anything he did not ask for, and never drop anything he did.
- "work" is real work that takes minutes: changing or fixing a site, code or a document, research, writing something long, building or setting something up. "ask" is anything else: a question, a check, a lookup, or a quick action like lights, music, volume, a timer or a message."""

# What runs a request past the model: a word that joins two requests, a second question, or
# enough words to hold two. Without one of these it is one thing.
_LEAD = re.compile(r"^(?:(?:hey|ok(?:ay)?|so|um|uh|and)[,.!]?\s+)*(?:sunday[,.!]?\s*)*(?:(?:and|so|also)\s+)*", re.I)
_JOINS = re.compile(r"\b(?:and|also|plus|then|as well|after that|while you'?re at it|at the same time)\b|[;&]"
                    r"|\?\s*\w", re.I)
LONG_WORDS = 14


def plain(heard: str) -> str:
    return " ".join((heard or "").split())


def maybe_several(heard: str) -> bool:
    """Whether the request might hold more than one thing (so the model judges it)."""
    words = _LEAD.sub("", plain(heard))
    n = len(words.split())
    if n < 5:
        return False
    return n >= LONG_WORDS or bool(_JOINS.search(words))


# Words a part may use that he did not say: the ones it takes to make a part a request of its
# own ("What's the weather in Austin?" from "...and Austin").
_FREE = set("""what whats is are was were the a an of in on at to for and or my me i you your it its
this that there their them they he she his her how who when where why which can could would will
please tell check start job jobs today tonight tomorrow right now also too do does did any some
up down off set turn get give find look show about with from by be been has have had just""".split())


def _words(text: str) -> list:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", (text or "").lower())


def grounded(parts: list, heard: str) -> bool:
    """Every part says only what he said: at most two words of it that are not his, besides the
    words any request is made of."""
    his = set(_words(heard))
    his |= {w.split("'")[0] for w in his}
    for p in parts:
        new = [w for w in _words(p["text"]) if w not in his and w.split("'")[0] not in his and w not in _FREE]
        if len(new) > 2:
            return False
    return True


_NONE = re.compile(r"^\W*one\b", re.I)
_LINE = re.compile(r"^\W*(ask|work)\s*:\s*(.+?)\s*$", re.I)
_JOB_ASK = re.compile(r"^(?:(?:please|can you|could you)\s+)?(?:start|run|kick off|spin up)\s+(?:a|the|another)\s+"
                      r"(?:background\s+)?job\s*(?:to|that|which|for|:)?\s*", re.I)


def parse(text: str) -> list:
    """The parts the judge wrote, one "ask: ..." or "work: ..." line each, or [] for ONE or for
    anything that isn't two to four good parts."""
    if _NONE.match(text or ""):
        return []
    out = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        m = _LINE.match(line)
        if not m:
            return []
        said, do = plain(m.group(2)).strip('"'), m.group(1).lower()
        if fast.asks_job(said):
            # "Start a job to ..." in his words is work, whatever the judge called it.
            do, said = "work", _JOB_ASK.sub("", said, count=1)
            said = said[:1].upper() + said[1:]
        if not said or len(said) > 400:
            return []
        out.append({"do": do, "text": said})
    if not 2 <= len(out) <= MAX_PARTS or len({p["text"].lower() for p in out}) < len(out):
        return []
    return out


_HOW_MANY = {2: "both", 3: "all three", 4: "all four"}


def opening_line(parts: list) -> str:
    """What is said as the parts start, written by code from how many there are and what kind,
    so it can say nothing untrue: no part's answer is known yet."""
    n, work = len(parts), sum(p["do"] == "work" for p in parts)
    if work == n:
        return f"Starting {_HOW_MANY.get(n, 'all the')} jobs."
    if work:
        return "Starting the job, and doing the rest at the same time." if work == 1 else \
            "Starting the jobs, and doing the rest at the same time."
    return f"Doing {_HOW_MANY.get(n, 'them all')} at once."


def part_request(part: dict) -> str:
    """A part as its own session is asked it: work as a job started in so many words."""
    return part["text"] if part["do"] == "ask" else f"Start a job: {part['text']}"


class Splitter:
    """The model half of the judge: a small model with no tools on a warm, reusable spare."""

    def __init__(self, model: str, count: int = 1, reuse: int = 4):
        self.model = model
        self.spares = fast.Spares(self._argv, lambda: {**os.environ, "MAX_THINKING_TOKENS": "0"}, count=count,
                                  max_age=900, reuse=reuse, warm="HE SAID:\nTurn the kitchen lights off.")

    def _argv(self) -> list:
        return ["claude", "-p", "--model", self.model,
                "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose",
                "--setting-sources", "", "--strict-mcp-config", "--tools", "",
                "--system-prompt", SPLIT_PROMPT]

    async def judge(self, heard: str, timeout: float = JUDGE_TIMEOUT) -> dict:
        """{"parts": [...] or [], "by": "code"|"model", "ms", "why"}. Never raises: a judge that
        fails or runs out of time leaves the request whole."""
        t0 = time.monotonic()
        words = plain(heard)
        if not maybe_several(words):
            return {"parts": [], "by": "code", "ms": 0, "why": "one thing"}

        def early(text):
            return bool(_NONE.match(text))
        try:
            out = await asyncio.wait_for(self.spares.run(f"HE SAID:\n{words}", early), timeout)
        except Exception as e:
            return {"parts": [], "by": "model", "ms": int((time.monotonic() - t0) * 1000),
                    "why": f"no verdict: {type(e).__name__}: {e}"[:200]}
        raw = out["text"].strip()
        parts = [] if out["stopped"] else parse(raw)
        why = "one thing" if not parts and (out["stopped"] or _NONE.match(raw)) else raw[:200]
        if parts and not grounded(parts, words):
            parts, why = [], "parts with words he never said: " + raw[:160]
        return {"parts": parts, "by": "model", "ms": int((time.monotonic() - t0) * 1000), "why": why}


# ---------------------------------------------------------------- selftest

SEVERAL_CASES = [
    ("What time is it?", False),
    ("Sunday, what's the weather?", False),
    ("Turn off the lights.", False),
    ("Is taylorurl.com up right now?", False),
    ("Fix the contact form on the bakery site.", False),
    ("What's the weather in Denver and in Austin?", True),
    ("Is my site up? How many previews went out today?", True),
    ("Turn off the lights and play some jazz in the kitchen.", True),
    ("Check my calendar, then start a job to fix the footer on taylorurl.", True),
    ("Hey Sunday, and what time is it", False),
    ("Research the five best project management tools for a small agency with pricing for each one", True),
]
PARSE_CASES = [
    ("ONE", []),
    ("One.", []),
    ("ask: What's the weather in Denver?\nask: What's the weather in Austin?",
     [{"do": "ask", "text": "What's the weather in Denver?"}, {"do": "ask", "text": "What's the weather in Austin?"}]),
    ("ask: Is my site up?", []),
    ("ask: A\nlater: B", []),
    ("ask: A\nask: a", []),
    ("Sure! Here you go: ask: A", []),
    ("work: Fix the footer on taylorurl.\n\nask: Is the truck locked?",
     [{"do": "work", "text": "Fix the footer on taylorurl."}, {"do": "ask", "text": "Is the truck locked?"}]),
    ("ask: a\nask: b\nask: c\nask: d\nask: e", []),
    ("ask: Start a job to create done.txt in /tmp/a\nask: Start another job to create done.txt in /tmp/b",
     [{"do": "work", "text": "Create done.txt in /tmp/a"}, {"do": "work", "text": "Create done.txt in /tmp/b"}]),
]
GROUNDED_CASES = [
    ([{"do": "ask", "text": "What's the weather in Denver?"}, {"do": "ask", "text": "What's the weather in Austin?"}],
     "What's the weather in Denver and Austin?", True),
    ([{"do": "ask", "text": "Turn off the lights."}, {"do": "ask", "text": "Send Bob an email saying the invoice is late."}],
     "Turn off the lights and play some jazz.", False),
]
LINE_CASES = [
    ([{"do": "ask"}, {"do": "ask"}], "Doing both at once."),
    ([{"do": "ask"}, {"do": "ask"}, {"do": "ask"}], "Doing all three at once."),
    ([{"do": "work"}, {"do": "work"}], "Starting both jobs."),
    ([{"do": "work"}, {"do": "ask"}], "Starting the job, and doing the rest at the same time."),
]


def selftest() -> int:
    bad = 0

    def expect(name, got, want):
        nonlocal bad
        ok = got == want
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'}  {name}" + ("" if ok else f": got {got!r}, want {want!r}"))
    for text, want in SEVERAL_CASES:
        expect(f"maybe several: {text}", maybe_several(text), want)
    for raw, want in PARSE_CASES:
        expect(f"parse: {raw[:50]}", parse(raw), want)
    for parts, heard, want in GROUNDED_CASES:
        expect(f"grounded: {heard}", grounded(parts, heard), want)
    for parts, want in LINE_CASES:
        expect(f"line for {[p['do'] for p in parts]}", opening_line(parts), want)
    expect("work goes as a job", part_request({"do": "work", "text": "Fix the footer."}), "Start a job: Fix the footer.")
    expect("a question goes as itself", part_request({"do": "ask", "text": "Is it up?"}), "Is it up?")
    expect("ONE seen on its first word", bool(_NONE.match("ON")), False)
    expect("ONE seen once written", bool(_NONE.match("ONE")), True)

    async def code_judge():
        s = Splitter("unused")
        return await s.judge("What time is it?")
    got = asyncio.run(code_judge())
    expect("a plain request never reaches the model", (got["parts"], got["by"]), ([], "code"))
    print("selftest:", "passed" if not bad else f"{bad} failed")
    return 1 if bad else 0


async def _try(requests: list, model: str) -> int:
    s = Splitter(model, reuse=8)
    await s.spares.fill()
    for r in requests:
        got = await s.judge(r)
        print(json.dumps({"heard": r, **got}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    if len(sys.argv) > 2 and sys.argv[1] == "try":
        sys.exit(asyncio.run(_try(sys.argv[2:], os.environ.get("VOICE_QUICK_MODEL", "claude-haiku-4-5-20251001"))))
    print(__doc__)
    sys.exit(2)
