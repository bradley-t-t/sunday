"""The mac-wake part of VoiceServer.test.py: real Mac wakes, each answered or left alone."""

import asyncio
import json

import MacWakeReplay as fakes
import VoiceServer as V
from services.open_ears import OverheardService as overheard
from services.turns import HeardTurnService as heard_turn
from services.turns import TurnService as turn
from services.wakes import WakeCheckService as wake_check


def mac_wake_main():
    # (clip, the wake word's probability and level as the Mac reported them, answered?)
    CASES = json.loads((fakes.CLIPS / "cases.json").read_text())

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


    turn.followed_up = stop_at_answer
    for part in (wake_check, overheard, heard_turn, turn):
        part.directed = said_to_sunday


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

    return asyncio.run(main())
