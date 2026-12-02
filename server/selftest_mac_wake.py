"""A Mac wake word wake is answered only if its name was heard. Real Mac wakes, replayed through
a Mac ear's session as the Mac sends them: the wake, then once it is told to go ahead the wake
word and what it heard after, in real time, until the brain closes the mic.

Words that never hold its name chime nothing and are never answered, however loud the word
that woke it and however quiet the moment after (a loud "Sit." or "Huh?" then a pause is not its
name said alone). "Sunday" and a question is answered, with its name in the wake word or only in
what he went on to say. The judge is stubbed out (every word reads as said to Sunday), so only
the name decides. Run from the voice-assistant directory:

    VOICE_DATA=/tmp/mac-wake-test venv/bin/python selftest_mac_wake.py
"""
import asyncio, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voice_server as V
import selftest_fakes as fakes

# (clip, the wake word's probability and level as the Mac reported them, answered?)
CASES = [
    ("sit-good-girl.wav", 0.681, -21.6, False),          # the dog told to sit
    ("huh-nice-booty.wav", 0.72, -18.8, False),
    ("huh-no-i-didnt.wav", 0.723, -13.9, False),
    ("hello.wav", 0.625, -17.0, False),
    ("sunday-what-time.wav", 0.69, -16.4, True),         # its name in the wake word
    ("sunday-square-root.wav", 0.605, -15.8, True),
    ("yeah-sunday-what-time.wav", 0.641, -33.4, True),   # the wake word read as "Yeah."
]

answered: list = []


class Answered(Exception):
    pass


def stop_at_answer(spk):
    """Reached only once a turn is to be answered: stop it there, before any model is asked."""
    answered.append(True)
    raise Answered


def quiet_answered(loop, context):
    """A turn stopped at its answer is the outcome being tested, not an error."""
    if not isinstance(context.get("exception"), Answered):
        loop.default_exception_handler(context)


async def said_to_sunday(heard, idle=False):
    return True


V.followed_up = stop_at_answer
V.directed = said_to_sunday


async def replay(name: str, prob: float, level: float) -> tuple:
    """(answered, chimed): whether the turn got as far as an answer, and whether the Mac was
    told to chime."""
    answered.clear()
    ws, run = await fakes.replay(fakes.FakeMac, name, prob, level, poll=0.2)
    ws.inbox.put_nowait(None)
    await run
    V.cubes.discard(ws.session)
    return bool(answered), "speech" in ws.sent


async def main():
    asyncio.get_running_loop().set_exception_handler(quiet_answered)
    fails = 0
    for name, prob, level, want in CASES:
        got, chimed = await replay(name, prob, level)
        ok = got == want and chimed == want
        fails += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {'answered' if got else 'not answered'}, "
              f"{'chimed' if chimed else 'no chime'} (wanted {'both' if want else 'neither'})")
    print("FAILURES:", fails)
    return fails


sys.exit(asyncio.run(main()))
