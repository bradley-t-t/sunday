#!/usr/bin/env python3
"""ActionGateService.py's test: the classification and the voice step, offline (the reviewer is
stubbed with SUNDAY_GATE_JUDGE). Run it by path:

    python3 services/actions/__tests__/ActionGateService.test.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from services.actions import ActionGateService as gate  # noqa: E402


def selftest() -> int:
    tmp = Path(tempfile.mkdtemp())
    gate.DATA, gate.TURNS, gate.DECISIONS = tmp, tmp / "turns", tmp / "decisions.jsonl"
    TURNS, DECISIONS = gate.TURNS, gate.DECISIONS
    TURNS.mkdir()
    fails = 0

    def expect(name, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": got {got!r}, wanted {want!r}"))

    cases = [
        ('~/voice-assistant/services/relays/RelayService.py new ~/Development/taylorurl "email Hillside"', "start work on his accounts or projects"),
        ('~/voice-assistant/services/relays/RelayService.py send desk "hold the emails"', "change the course of work already running"),
        ('~/voice-assistant/services/relays/RelayService.py ask desk "what emails do I have"', None),
        ("ssh trenton-mac 'osascript -e \"tell app Messages to send\"'", "send or delete something on his Mac"),
        ("ssh trenton-mac 'osascript -e \"set volume output volume 30\"'", None),
        ("ssh trenton-mac 'shortcuts run \"Text Alex\"'", "send or delete something on his Mac"),
        ("ssh trenton-mac 'open -a Safari https://google.com'", None),
        ("ssh trenton-mac 'rm ~/Desktop/old.pdf'", "delete something on his Mac"),
        ("ssh trenton-mac ls ~/Development", None),
        ("gh pr merge 12 --squash", "change something on his GitHub"),
        ("gh pr list", None),
        ("~/bin/with-credential.py k=K -- curl -X POST https://api.example.com/x", "change something through one of his accounts"),
        ("~/bin/with-credential.py k=K -- curl https://api.example.com/x", None),
        ("~/voice-assistant/services/facts/FactService.py previews", None),
        ('echo RelayService.py new ~/Development/x "fix it"', None),
        ('cd ~ && ~/voice-assistant/services/relays/RelayService.py new ~/Development/x "fix it"', "start work on his accounts or projects"),
        ("ssh trenton-mac 'cd ~/Development/x && gh pr merge 3 --squash'", "change something on his GitHub"),
        ("grep -n 'RelayService.py send' ~/voice-assistant/constants/prompts/system_prompt.md", None),
        ('~/voice-assistant/services/jobs/JobService.py start --where mac --folder ~/Development/x "fix the menu"', "start work on his accounts or projects"),
        ('python3 ~/voice-assistant/services/jobs/JobService.py start --where pi --folder ~/voice-assistant "fix it"', "start work on his accounts or projects"),
        ('~/voice-assistant/services/jobs/JobService.py change latest "make it blue"', "change the course of work already running"),
        ("~/voice-assistant/services/jobs/JobService.py list", None),
        ("~/voice-assistant/services/jobs/JobService.py stop latest", None),
        ('echo JobService.py start --where pi --folder ~ "x"', None),
    ]
    for cmd, want in cases:
        expect("classify: " + cmd[:60], gate.classify(cmd), want)

    def turn(thread, **t):
        (TURNS / f"{thread}.json").write_text(json.dumps({"at": time.time(), "qid": "q1", "heard": "email Hillside",
                                                          "context": "", **t}))

    act = '~/voice-assistant/services/relays/RelayService.py new ~/Development/x "email Hillside I am late"'
    os.environ["SUNDAY_GATE_JUDGE"] = "go"
    expect("a lookup passes with no turn at all", gate.decide("~/voice-assistant/services/facts/FactService.py", "none")[0], True)
    expect("an action with no question behind it stops", gate.decide(act, "none")[0], False)
    turn("t1", source="voice", voice="reject", score=0.12)
    expect("the TV's words act on nothing", gate.decide(act, "t1")[0], False)
    turn("t2", source="voice", voice="pass", score=0.66)
    expect("his voice, reviewer says go: it runs", gate.decide(act, "t2")[0], True)
    os.environ["SUNDAY_GATE_JUDGE"] = "stop"
    expect("his voice, reviewer says stop: it doesn't", gate.decide(act, "t2")[0], False)
    os.environ["SUNDAY_GATE_JUDGE"] = "go"
    turn("t3", source="phone")
    expect("from his phone it runs", gate.decide(act, "t3")[0], True)
    turn("t4", source="voice", voice="borderline", score=0.44, why="0.44 between 0.40 and 0.45")
    expect("an uncertain voice goes to the reviewer", gate.decide(act, "t4")[0], True)
    (TURNS / "t5.json").write_text(json.dumps({"at": time.time() - gate.TURN_FRESH - 5, "source": "voice", "voice": "pass"}))
    expect("a stale turn stops it", gate.decide(act, "t5")[0], False)
    rows = [json.loads(l) for l in DECISIONS.read_text().splitlines()]
    expect("every action decided is recorded", len(rows), 7)
    print("selftest:", "passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(selftest())
