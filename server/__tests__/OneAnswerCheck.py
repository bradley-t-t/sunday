"""The one-answer part of VoiceServer.test.py: a wake a cube and a Mac both hear is answered once."""

import asyncio
import json
import time

import VoiceServer as V
from constants.voices.VoiceConfig import EAR_CUBE_LISTENING
from services.devices.CubeRegistryService import arb


def one_answer_main():
    class FakeWS:
        state = V.State.OPEN

        def __init__(self):
            self.msgs = []

        async def send(self, m):
            if isinstance(m, str):
                self.msgs.append(json.loads(m).get("type"))


    def mk(name, ear=False, hw_muted=False):
        s = V.CubeSession(FakeWS())
        s.device, s.ear, s.hw_muted = name, ear, hw_muted
        V.cubes.add(s)
        return s


    def listening(s, ago, named=False, words=False, followup=False):
        """A listen opened `ago` seconds back, as open_mic leaves it, without a detector."""
        s.vad, s.listen_started = object(), time.monotonic() - ago
        s.named, s.words_ok, s.followup, s.barge = named, words, followup, None


    def fresh():
        V.cubes.clear()
        arb.cube_woke_at, arb.ear_cleared_at, arb.ear_dev = -1e9, -1e9, None
        cube, mac = mk("test-cube"), mk("test-mac", ear=True)

        async def went_ahead(word=True, sure=True):
            mac.vad = object()        # what on_wake would open, without the models
        mac.wakes.on_wake = went_ahead
        return cube, mac


    async def mac_wake(cube_setup) -> str:
        """What a Mac wake is told while the cube is as cube_setup leaves it: go or standdown."""
        cube, mac = fresh()
        cube_setup(cube)
        await mac.wakes.ear_wake(True)
        return next((m for m in mac.ws.msgs if m in ("go", "standdown")), "nothing")


    async def cube_wake(mac_setup) -> tuple:
        """(the cube yields, the Mac is told to stand down) for a cube wake, with the Mac as
        mac_setup leaves it."""
        cube, mac = fresh()
        mac_setup(mac)
        yields = await cube.wakes.cube_yields()
        return yields, "standdown" in mac.ws.msgs


    def mac_went_ahead(ago, words=False, followup=False, still_open=True):
        def setup(mac):
            arb.ear_dev, arb.ear_cleared_at = mac, time.monotonic() - ago
            if still_open:
                listening(mac, ago, named=True, words=words, followup=followup)
        return setup


    async def main():
        fails = 0

        def check(what, got, want):
            nonlocal fails
            ok = got == want
            fails += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {what}: {got} (wanted {want})")

        # The Mac's wake, with the cube as it is.
        check("Mac wake, cube not listening", await mac_wake(lambda c: None), "go")
        check("Mac wake 4.4 s after the cube heard its name and is still waiting for his words",
              await mac_wake(lambda c: listening(c, 4.4, named=True)), "standdown")
        check("Mac wake while the cube takes down words it has cleared, 20 s in",
              await mac_wake(lambda c: listening(c, 20.0, words=True)), "standdown")
        check("Mac wake while a cube's follow-up window holds his words",
              await mac_wake(lambda c: listening(c, 3.0, words=True, followup=True)), "standdown")
        check("Mac wake while a cube woken by a sound listens, no name and no words",
              await mac_wake(lambda c: listening(c, 3.0)), "go")
        check(f"Mac wake {EAR_CUBE_LISTENING + 1:.0f} s after the cube heard its name and nothing since",
              await mac_wake(lambda c: listening(c, EAR_CUBE_LISTENING + 1, named=True)), "go")

        def muted_listening(c):
            listening(c, 3.0, named=True)
            c.hw_muted = True
        check("Mac wake while a muted cube listens", await mac_wake(muted_listening), "go")

        # The cube's wake, with the Mac as it is: (cube yields, Mac told to stand down).
        check("cube wake, the Mac not listening", await cube_wake(lambda m: None), (False, False))
        check("cube wake 0.5 s after the Mac went ahead, no words there yet",
              await cube_wake(mac_went_ahead(0.5)), (False, True))
        check("cube wake 4 s after the Mac went ahead, still no words there",
              await cube_wake(mac_went_ahead(4.0)), (False, True))
        check("cube wake 4 s after the Mac went ahead, taking down his words",
              await cube_wake(mac_went_ahead(4.0, words=True)), (True, False))
        check("cube wake 4 s after the Mac went ahead, its listen over",
              await cube_wake(mac_went_ahead(4.0, still_open=False)), (False, False))

        V.cubes.clear()
        print("FAILURES:", fails)
        return fails

    return asyncio.run(main())
