#!/usr/bin/env python3
"""FastAnswerService.py's test: the waiting lines and the responder's filters, no model calls. Run it by path:

    python3 services/answers/__tests__/FastAnswerService.test.py
"""
import asyncio
import time
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from services.answers.FastAnswerService import (  # noqa: E402
    asks_job, hedged, races, usable, waiting_line)


LINE_CASES = [
    ('Bash: ~/voice-assistant/services/relays/RelayService.py ask desk "What is on his calendar tomorrow?"', "Checking your calendar."),
    ('Bash: ~/voice-assistant/services/relays/RelayService.py ask desk "Any new emails from Alex?"', "Checking your mail."),
    ('Bash: ~/voice-assistant/services/relays/RelayService.py ask desk "Is the phone number fix live?"', "Checking on that work."),
    ('Bash: ~/voice-assistant/services/relays/RelayService.py ask desk "What did Stripe pay out this week?"', "Checking Stripe."),
    ("Bash: ~/voice-assistant/services/facts/FactService.py previews", "Checking today's previews."),
    ("Bash: cd ~/voice-assistant && python3 FactService.py voice 2>&1 | head -20", "Checking my own fixes."),
    ("Bash: ~/sunday-car/services/trucks/TruckService.py status", "Checking the truck."),
    ("Bash: ~/sunday-car/services/trucks/TruckService.py lock", None),
    ("Bash: curl -sL https://taylorurl.com | head", "Checking taylorurl.com."),
    ("Bash: curl -s localhost:8794/health", None),
    ("Bash: ssh trenton-mac 'osascript -e \"output volume of (get volume settings)\"'", "Checking your Mac's volume."),
    ("Bash: ssh trenton-mac 'ls ~/Development'", "Checking your Mac."),
    ("Bash: ssh -o ConnectTimeout=8 trenton-mac \"osascript -e 'output volume of (get volume settings)'\"",
     "Checking your Mac's volume."),
    ("Bash: ssh -o ConnectTimeout=8 trenton-mac \"pgrep -lx Spotify\"", "Checking your Mac."),
    ("Bash: ssh -i ~/.ssh/sunday_win trentons-desktop dir", "Checking your PC."),
    ("Bash: df -h /", "Checking the Pi."),
    ("Bash: systemctl --user status error-monitor.timer", "Checking the Pi."),
    ("Bash: date '+%A %I:%M %p'", None),
    ("Bash: python3 ~/voice-assistant/services/jobs/JobService.py start --where mac --folder ~/x \"do it\"", "Getting that started."),
    ("Bash: ~/voice-assistant/services/jobs/JobService.py change latest \"make it blue\"", "Changing that now."),
    ("Bash: ~/voice-assistant/services/jobs/JobService.py list", None),
    ("Bash: ~/voice-assistant/services/transcripts/TranscriptService.py search overlay", "Looking back through what we said."),
    ("WebSearch: Avatar Toph joins episode", "Searching the web."),
    ("WebFetch: https://en.wikipedia.org/wiki/Octopus", "Reading en.wikipedia.org."),
    ("Bash: ls /tmp", None),
    ("Read: /home/sunday/notes.txt", None),
]

RACE_CASES = [
    ("What's the capital of Australia?", True), ("Sunday, why is the sky blue?", True),
    ("How do I boil an egg?", True), ("Tell me a fun fact about octopuses.", True),
    ("Can you send Alex a text?", False), ("Could you open Safari?", False),
    ("Open the Hillside proposal on my MacBook", False), ("Hide the game overlay by default.", False),
    ("Set a reminder to call James Scott next week on Monday", False), ("What's up?", True),
    ("Is the truck locked?", True), ("Can you explain how a heat pump works?", True),
]

USABLE_CASES = [
    ("Canberra.", "Canberra."), ("PASS", ""), (" pass", ""), ("I'll check that for you.", ""),
    ("Let me look that up.", ""), ("It's seventy-two and sunny right now.", "It's seventy-two and sunny right now."),
    ("Done, I've sent it.", ""), ("Here's a list: **one**", ""), ("Mars has two moons, Phobos and Deimos.",
                                                                     "Mars has two moons, Phobos and Deimos."),
]


async def _hedge_cases() -> tuple:
    """hedged() with stand-in tries: (failures, cases)."""
    bad = 0
    finished = []

    def tries(*plan):
        it = iter(plan)

        def make():
            delay, value = next(it)

            async def one():
                await asyncio.sleep(delay)
                if isinstance(value, Exception):
                    raise value
                finished.append(value)
                return value
            return one()
        return make

    async def case(name, plan, after, want, within):
        nonlocal bad
        t0 = time.monotonic()
        try:
            got = await asyncio.wait_for(hedged(tries(*plan), after), 2)
        except Exception as e:
            got = type(e).__name__
        took = time.monotonic() - t0
        if got != want or took > within:
            bad += 1
            print(f"FAIL hedged {name}: {got!r} in {took:.2f} s, wanted {want!r} within {within} s")

    await case("a fast first try is kept, with no second", [(0.05, "first"), (0.0, "second")], 0.3, "first", 0.2)
    await case("a slow first try is beaten by the second", [(1.5, "slow"), (0.05, "second")], 0.2, "second", 0.5)
    await case("a second try that fails waits for the first", [(0.4, "first"), (0.0, RuntimeError("x"))], 0.1,
               "first", 0.6)
    await case("both failing is a failure", [(0.3, RuntimeError("a")), (0.0, RuntimeError("b"))], 0.1,
               "RuntimeError", 0.5)
    await case("a first try failing fast is not hedged", [(0.0, ValueError("v")), (0.0, "never")], 0.3,
               "ValueError", 0.2)
    await asyncio.sleep(1.6)       # the slow try that lost was left to finish
    if "slow" not in finished:
        bad += 1
        print("FAIL hedged: a try that lost was stopped instead of left to finish")
    return bad, 6


def selftest() -> int:
    bad = 0
    for entry, want in LINE_CASES:
        got = waiting_line(entry)
        if got != want:
            bad += 1
            print(f"FAIL line {entry!r}: {got!r} != {want!r}")
    for heard, want in RACE_CASES:
        if races(heard) != want:
            bad += 1
            print(f"FAIL races {heard!r}: {races(heard)} != {want}")
    for text, want in USABLE_CASES:
        if usable(text) != want:
            bad += 1
            print(f"FAIL usable {text!r}: {usable(text)!r} != {want!r}")
    for heard, want in (("Start a job: in the folder /tmp/x, create a file.", True),
                        ("Sunday, start a background job to tidy the logs", True),
                        ("Can you start a job that checks the deploys?", True),
                        ("How's the job going?", False), ("Stop that job.", False),
                        ("Start the timer for ten minutes", False)):
        if asks_job(heard) != want:
            bad += 1
            print(f"FAIL asks_job {heard!r}: {asks_job(heard)} != {want}")
    hedge_bad, hedge_total = asyncio.run(_hedge_cases())
    bad += hedge_bad
    total = len(LINE_CASES) + len(RACE_CASES) + len(USABLE_CASES) + hedge_total + 6
    print(f"FastAnswerService.test.py: {total - bad}/{total} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(selftest())
