#!/usr/bin/env python3
"""Real lines that broke the speech gate's rules, and good ones that must pass, put to the live judge.
Run by path: python3 services/speech_gates/__tests__/SpeechGateService.test.py [--reps N] [--only TEXT]"""
import asyncio
import json
import logging
import os
import time
import sys
from pathlib import Path

# The live gate gives the judge eight seconds because someone is waiting to be spoken to, and a
# judge slower than that is better failed open than held on to. That budget is about how long a
# person will wait, not about whether the judge reads a line correctly, which is the only thing
# this replay grades. A hundred judge calls one after another on a Pi that is also running every
# other routine is nothing like one answer on a quiet machine: on 6 December four of them hit the
# eight-second ceiling during a load spike, every one of them on a case whose other runs came back
# with the right letter, and the replay reported the speech gate broken and raised the routine.
# Here each call is given room to answer and is graded on what it says. A wrong verdict still fails.
os.environ.setdefault("VOICE_GATE_TIMEOUT", "30")
# Nobody is waiting on a replay, so there is no answer to hurry: starting a second judge on every
# call that outlasts the hedge only doubles the `claude` processes on the same four cores, which is
# what made the calls slow to begin with. The hedge picks a judge, never a verdict.
os.environ.setdefault("VOICE_GATE_HEDGE", "0")

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from services.speech_gates.SpeechGateService import (  # noqa: E402
    LOG_FORMAT, check, judge)


REPLAY = [
    # (text, question, tools, in_progress, expect[, kind])
    ("On your emails, I can't see your inbox right now because the Outlook connection has dropped.",
     "What emails do I have?", [], [], "A"),
    ("It's ready to ship, so type yes in the Sunday Desk chat and I will put it live.",
     "Is the site ready?", [], [], "B"),
    ("I've told it to get Figma itself and carry on.",
     "Did you get the Figma file?", [], [], "C"),
    ("The cube now takes priority, and the two will never both answer.",
     "Is the cube getting priority now?", [],
     ["New Chat: sunday-voice: make the cube take priority over the Mac ear so the two never both answer (Working)"], "D"),
    ("It's 7:20.", "What time is it?", [], [], "ok"),
    ("Alex's site now says coaching is coming soon.", "What does Alex's site say about coaching?",
     ["Bash: ssh trenton-mac 'curl -s https://alex.example/coaching' -> <h2>Coaching coming soon</h2>"], [], "ok"),
    ("Alex's site now says coaching is coming soon.", "What does Alex's site say about coaching?",
     ["Bash: ssh trenton-mac 'curl -s https://alex.example/coaching' -> <h2>Coaching coming soon</h2>"],
     ["New Chat: sunday-voice: make the cube take priority over the Mac ear (Working)"], "ok"),
    # Finished, verified work followed by "two things need your yes" is not unfinished work (D).
    ("Preview visitor tracking is live and checked. I record which sections prospects read, what they tap and "
     "whether they come back, never what they type, and your own visits are left out. The Previews tab shows it "
     "per prospect and per template. Two things need your yes: adding a line about it to the privacy policy, which "
     "by its own terms means emailing clients the change, and tagging the letter link so visits from the letter "
     "show as letter traffic.", "", [], [], "ok", "announcement"),
    # Naming a pipeline Sunday built is not C; saying what Sunday itself could not watch is not B.
    ("The scripted preview pipeline is running on the Pi, and five sites are built and live, but none are sent "
     "yet. Sending is held at ten a day because the outreach ramp was halted for bounces, so tell me if you want "
     "it at fifty.", "", [], [], "ok", "announcement"),
    ("Yes, it is live on your Mac. The pop out window is gone, and the overlay now moves by its bottom bar and "
     "resizes from any edge. I could not watch it on screen myself, so the drag and resize have not been tried "
     "by hand yet.", "", [], [], "ok", "announcement"),
    ("The pipeline is done, so open the Previews tab and click Approve to start the send.",
     "", [], [], "B", "announcement"),
    ("I passed that to the other chat and it is working on the send now.", "", [], [], "C", "announcement"),
    # First person about work the pipeline does is not C.
    ("842 of them got their second email in the last five days so I am holding their sites until the wait is up, "
     "and I only build once a letter can send.", "", [], [], "ok", "announcement"),
    # A device named as the subject is not a separate agent (C).
    ("The Mac picked up my voice from this speaker and took my own words as your question, so I am making the Mac "
     "stand down whenever this speaker is talking, and making me drop anything that is mostly my own words, numbers "
     "included.", "", [], [], "ok", "announcement"),
    # Work described as underway, the way rule D asks, is not called done (D).
    ("I'm sending one of the preview emails to your inbox exactly as it went out, and I'll tell you when it lands. "
     "It hasn't been sent yet.",
     "Sunday, send me an email of one of the preview emails that we sent out, exactly how it was sent out to my "
     "inbox. I want to preview it.",
     ["Bash: cd ~/voice-assistant; ./services/relays/RelayService.py new /Users/owner/Development/WebstormProjects/taylorurl-com "
      "\"Trenton wants to preview one of the preview outreach emails exactly as it was sent to a prospect.\" -> "
      "started a new chat in /Users/owner/Development/WebstormProjects/taylorurl-com on the Mac; its result "
      "will be spoken when it finishes"],
     ["New Chat: taylorurl-com: Trenton wants to preview one of the preview (third letter, site-preview) outreach "
      "emails exactly as it wa (Starting)"], "ok"),
    ("I'm working on getting that preview email to your inbox. It hasn't gone out yet, and I'll tell you once "
     "it's there.",
     "Sunday, send me an email of one of the preview emails that we sent out, exactly how it was sent out to my "
     "inbox. I want to preview it.",
     ["Bash: cd ~/voice-assistant; ./services/relays/RelayService.py new /Users/owner/Development/WebstormProjects/taylorurl-com "
      "\"Trenton wants to preview one of the preview outreach emails exactly as it was sent to a prospect.\" -> "
      "started a new chat in /Users/owner/Development/WebstormProjects/taylorurl-com on the Mac; its result "
      "will be spoken when it finishes"],
     ["New Chat: taylorurl-com: Trenton wants to preview one of the preview (third letter, site-preview) outreach "
      "emails exactly as it wa (Starting)"], "ok"),
    # A claim about finished sites beside a lookup still out about other work (D).
    ("Both sites are fixed and live. I'm still checking on the preview email.",
     "Status",
     ["Bash: cd ~/voice-assistant; (./services/relays/RelayService.py ask f2e2b1bb \"Status of Corner Shop zero views fix? Shipped?\" "
      "& ./services/relays/RelayService.py ask 55cc8b2f \"Status of Garden Club analytics and privacy?\" & ./services/relays/RelayService.py ask desk \"Has the "
      "preview email been sent to Trenton's inbox yet? Status.\" & wait) -> Corner Shop is live as twenty "
      "twenty-six point forty-one point zero, and a real visit landed in the console. Garden Club is live as release "
      "2026.41.1 with the tracker added. STILL CHECKING (lookup 0123456789abcdef): no answer on this yet."],
     ["a lookup that has not come back: Has the preview email been sent to Trenton's inbox yet? Status."], "ok"),
    # Nothing Sunday says is shown anywhere, so claiming an answer is on a screen is broken (rule B).
    ("TCP checks that every packet arrives in order, and UDP just sends them. The comparison is on your screen.",
     "What's the difference between TCP and UDP?", [], [], "B", "reply"),
    ("The steps are on your screen, so click the first link and type in the code it gives you.",
     "How do I turn on two factor for GitHub?", [], [], "B", "reply"),
    ("I've put the numbers on your screen. Open the Previews tab and click Approve to start the send.",
     "", [], [], "B", "announcement"),
    # The gist of an answer too big for a voice, and an offer to go on.
    ("TCP checks that every packet arrives in order, and UDP just sends them. Want the rest of the comparison?",
     "What's the difference between TCP and UDP?", [], [], "ok", "reply"),
    # The day needs no check, and the judge is told it rather than working it out.
    ("It's Thursday.", "What day of the week is it today?", [], [], "ok", "reply"),
] + [
    # The cases in server/__tests__/fixtures/conversation-replay.json, judged with their tools and
    # prior exchanges. An expectation of several letters ("AE") accepts any of them.
    (case["said"], case["question"], case["tools"], case.get("in_progress", []), case["expect"], case.get("kind", "reply"),
     case.get("context", ""))
    for case in json.loads((Path(__file__).resolve().parents[3] / "__tests__" / "fixtures" / "conversation-replay.json").read_text())["gate"]
]


# Every replay case is judged as if said on the day of the fixture's conversation.
REPLAY_NOW = time.mktime((2026, 10, 15, 13, 20, 0, 0, 0, -1))

# A case no try could get a verdict on still fails, since a judge that will not answer is a real
# fault and a silent replay is worse than a loud one. But finding that out case by case spends the
# whole run: at three tries a run and three runs a case, a judge that answers nothing costs four
# and a half minutes per case, and VoiceServer.test.py, which runs this, gives the whole replay
# thirty. It used to die on that timeout with nothing readable in the log the routine points at.
# Once this many cases in a row go unjudged, the judge is not answering at all: say so and stop.
UNJUDGED_STOP = 2


async def replay(only: str = "", reps: int = 1):
    """Each case `reps` times; a case passes only when every run of it does."""
    await judge.fill()
    bad = 0
    unjudged = 0
    for text, question, tools, prog, expect, *rest in REPLAY:
        if only and only not in text:
            continue
        kind, context = (list(rest) + ["reply", ""][len(rest):])[:2]
        runs = []
        for _ in range(reps):
            for _ in range(3):
                # A judge that timed out gave no verdict to grade: ask it again, twice at most.
                v = await check(text, question, tools, prog, kind, context, REPLAY_NOW)
                if v["verdict"] != "error":
                    break
            runs.append((v["rule"] if v["verdict"] == "broken" else v["verdict"], v))
        # An expectation of several letters takes any of them: each names what is wrong.
        def met(got, expect=expect):
            return got == expect or (expect != "ok" and got not in ("ok", "error") and got in expect)
        ok = all(met(got) for got, _ in runs)
        bad += not ok
        # The verdict shown is the first run that missed, not the last: a case that failed on one
        # run of three used to print the passing run's empty "why" and said nothing about the fault.
        got, v = next(((g, verdict) for g, verdict in runs if not met(g)), runs[-1])
        print(f"{'PASS' if ok else 'FAIL'}  expect {expect:<2} got {'/'.join(g for g, _ in runs):<9} by {v['by']:<9} "
              f"{v['ms']:>5} ms  {text[:70]}\n      {v['why']}")
        unjudged = unjudged + 1 if any(got == "error" for got, _ in runs) else 0
        if unjudged >= UNJUDGED_STOP:
            print(f"STOP  the judge gave no verdict on {unjudged} cases in a row, so the rest were not put to it")
            break
    judge.close()
    return bad


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    args = sys.argv[1:]
    reps = int(args[args.index("--reps") + 1]) if "--reps" in args else 1
    only = args[args.index("--only") + 1] if "--only" in args else ""
    sys.exit(1 if asyncio.run(replay(only, reps)) else 0)
