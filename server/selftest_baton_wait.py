"""Baton's handoff has no time limit, and a turn that moves on leaves it running to the end.

Until 2026-11-06 the voice server waited 100 seconds for Baton and then killed it, which could
kill the commands Baton was running and always dropped its answer. Here a stand-in bridge
answers after a delay: the turn must wait for it and get its answer, and a turn cancelled
while it works (cut off or superseded) must leave it running until its commands finish.
Run from the voice-assistant directory:

    VOICE_DATA=/tmp/baton-test venv/bin/python selftest_baton_wait.py
"""
import sys, asyncio, inspect, pathlib, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voice_server as V

BRIDGE = '''
import json, sys, time, pathlib
req = json.loads(sys.stdin.read())
delay, mark = req["heard"].split("|")
time.sleep(float(delay))
pathlib.Path(mark).write_text("done")
print(json.dumps({"handed": True, "answer": "Made the file.", "kind": "decline"}))
'''


async def main():
    fails = 0

    def check(what, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {what}: {got} (wanted {want})")

    here = pathlib.Path(tempfile.mkdtemp())
    (here / "baton_bridge.py").write_text(BRIDGE)
    V.HERE = here
    V.baton_bridge.refused = lambda answer: True
    V.baton_bridge.whose = lambda who: ""
    V.baton_bridge.task_for = lambda heard, context, mac: heard
    V.action_gate.stopped = lambda qid: False
    V.speech_log = lambda record: None

    check("no time limit in the handoff", "wait_for" in inspect.getsource(V.handed_off), False)
    check("no BATON_TIMEOUT left", hasattr(V, "BATON_TIMEOUT"), False)

    # A slow handoff is waited for and its answer comes back.
    mark = here / "slow.txt"
    got = await V.handed_off("I can't do that.", f"3|{mark}", "q-slow", "")
    check("a slow handoff's answer", got, "Made the file.")
    check("its commands finished", mark.exists(), True)

    # A turn cancelled while Baton works leaves it running to the end.
    mark = here / "cut.txt"
    turn = asyncio.ensure_future(V.handed_off("I can't do that.", f"2|{mark}", "q-cut", ""))
    await asyncio.sleep(0.7)
    turn.cancel()
    try:
        await turn
    except asyncio.CancelledError:
        pass
    check("still running after its turn was cancelled", len(V.baton_left), 1)
    await asyncio.gather(*list(V.baton_left))
    check("its commands finished after the turn was gone", mark.exists(), True)

    print("PASS" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
