#!/usr/bin/env python3
"""SplitService.py's test: the code judge, the parser and the lines, no model calls. Run it by path:

    python3 services/splits/__tests__/SplitService.test.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from services.splits.SplitService import (  # noqa: E402
    Splitter, _NONE, grounded, maybe_several, opening_line, parse, part_request)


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


if __name__ == "__main__":
    sys.exit(selftest())
