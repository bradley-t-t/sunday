"""Which device takes a wake that several heard."""

import asyncio
import time

from constants.voices.VoiceConfig import AUDIO_GATE, EAR_CUBE_BEFORE, EAR_LATE_CUBE, EAR_WAIT, log, spawn
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import (
    arb, at_it_now, computer_playing, cubes, cubes_hearing, cubes_listening, others_saying_trigger, over_woken,
    playing_machines, speakers)
from utils.barge_ins.BargeInPhraseUtility import go_on


class WakeArbiter:
    """Takes this device's wakes, or stands down for another device."""

    def __init__(self, cube):
        self.cube = cube

    async def standdown(self, why: str):
        log.info("%s stands down: %s", self.cube.device, why)
        if self.cube.vad is not None:
            self.cube.vad = None
        if self.cube.barge is not None:
            await self.cube.barges.release_barge(self.cube.barge, go_on("stood down: " + why), "", getattr(self.cube, "qid", None))
        await self.cube.send(type="standdown", why=why)
        if any(c.barge and self.cube in c.barge["devices"] for c in cubes if c is not self.cube):
            # The other device took this wake and the speaker is talking over this one: stay ducked.
            await self.cube.send(type="duck", on=True)

    async def cube_yields(self) -> bool:
        """A cube wake wins unless the Mac was already cleared for this word or is still listening, or
        the wake is the Mac saying "Sunday" in a reply."""
        now = time.monotonic()
        arb.cube_woke_at = now
        arb.cube_woke.set()
        at_mac = [c for c in cubes if at_it_now(c)]
        if at_mac and now - arb.ear_cleared_at >= EAR_LATE_CUBE:
            # The speaker is at a computer: its ear hears from a foot away and answers there. Its
            # report of this same word is waited for, as the Mac waits for the cube's otherwise.
            log.info("%s waits up to %d ms for %s: he is at it", self.cube.device, EAR_WAIT * 1000, at_mac[0].device)
            arb.cube_waiting += 1
            arb.ear_went.clear()
            try:
                await asyncio.wait_for(arb.ear_went.wait(), EAR_WAIT)
            except asyncio.TimeoutError:
                pass
            finally:
                arb.cube_waiting -= 1
            now = time.monotonic()
        mac = arb.ear_dev
        # The listen the Mac went ahead with, still open: this is the speaker going on there.
        mac_listening = mac is not None and mac.vad is not None and not mac.followup and mac.is_open()
        if now - arb.ear_cleared_at < EAR_LATE_CUBE or mac_listening:
            if mac is not None and mac.vad is not None and not mac.words_ok and not at_it_now(mac):
                # The Mac went ahead on a sound or a far-off word and has heard nothing
                # yet; the cube heard the name itself, so the speaker is by the cube: it answers.
                await mac.wakes.standdown("the cube heard it, and the Mac had heard no words yet")
            else:
                await self.standdown("he is at the Mac, and it heard him" if mac is not None and at_it_now(mac)
                                     else "the Mac already took this wake" if now - arb.ear_cleared_at < EAR_LATE_CUBE
                                     else "the Mac is already listening to him")
                return True
        if others_saying_trigger(self.cube):
            await self.standdown("heard another device say its own trigger word")
            return True
        return False

    async def ear_wake(self, sure: bool):
        """A wake from the Mac: held until the cube has had its chance, unless the speaker is at this
        computer now (at_it_now), when it answers where the speaker is."""
        now = time.monotonic()
        # The open ears' stretches are only taken over once the Mac goes ahead (on_wake): a
        # wake that stands down here leaves them to finish what they heard.
        if others_saying_trigger(self.cube):
            await self.standdown("another device is saying its own trigger word")
            return
        cubes_here = [c for c in speakers() if not c.ear and not c.hw_muted]
        if self.cube.away:
            why = "away from home"
        elif not cubes_here:
            why = "no cube listening"
        else:
            if hearing := cubes_hearing(now):
                await self.standdown(f"{', '.join(c.device for c in hearing)} could be heard when the word was said")
                return
            if listening := cubes_listening(now):
                await self.standdown(f"{', '.join(c.device for c in listening)} is already listening to him")
                return
        if not self.cube.away and cubes_here and at_it_now(self.cube):
            if now - arb.cube_woke_at < EAR_CUBE_BEFORE and not arb.cube_waiting:
                await self.standdown("the cube heard it first and is answering")
                return
            why = f"he is at it (used {time.time() - self.cube.used_at:.0f} s ago)"
        elif not self.cube.away and cubes_here:
            if now - arb.cube_woke_at < EAR_CUBE_BEFORE:
                await self.standdown("the cube heard it")
                return
            arb.cube_woke.clear()
            try:
                await asyncio.wait_for(arb.cube_woke.wait(), EAR_WAIT)
                await self.standdown(f"the cube heard it {(arb.cube_woke_at - now) * 1000:.0f} ms later")
                return
            except asyncio.TimeoutError:
                why = f"the cube did not hear it in {EAR_WAIT * 1000:.0f} ms"
            if hearing := cubes_hearing():
                await self.standdown(f"{', '.join(c.device for c in hearing)} started talking and hears him itself")
                return
        log.info("%s goes ahead: %s", self.cube.device, why)
        arb.ear_cleared_at = time.monotonic()
        arb.ear_dev = self.cube
        arb.ear_went.set()
        await self.on_wake(True, sure)
        # hold: the ding waits for the brain's "speech", which it sends once the wake word is
        # heard in what the Mac sends (and, enforcing, once the voice is the speaker's).
        await self.cube.send(type="go", hold=True)

    async def on_wake(self, word: bool = True, sure: bool = True):
        # Waking it while it talks cuts that answer, or an announcement, off. A question
        # still being looked into carries on until the speaker asks a newer one.
        if not word and self.cube.vad is not None:
            log.info("follow-up window already open; ignoring the second")
            return
        over_woken()
        if word:
            for c in list(cubes):
                if c is not self.cube:
                    c.quiet_ear.drop_idle(f"a wake on {self.cube.device}")
        if not word and mute.muted:
            await self.cube.send(type="stop_listening")
            await self.cube.send(type="idle")
            return
        if not word and AUDIO_GATE and computer_playing() and time.monotonic() >= self.cube.enroll_until:
            log.info("discarded follow-up window: computer audio playing on %s", ", ".join(playing_machines()))
            await self.cube.send(type="stop_listening")
            await self.cube.send(type="idle")
            return
        # A barge-in ducks every talking device rather than cutting it off, until BargeInService.py
        # decides. Real words only: a cough turns nothing down.
        talking = [d for d in [self.cube] + [c for c in cubes if c is not self.cube] if d.is_talking()]
        self.cube.barge = self.cube.barges.barge_context(talking) if talking else None
        self.cube.mic.open_mic(followup=not word, sure=word and sure)
        self.cube.checks.duck_later = [d for d in talking if d is not self.cube]
        if self.cube.words_ok:
            await self.cube.checks.duck_others()
        if self.cube.barge:
            log.info("barge-in on %s while %s talking: ducked once words are heard, not cut", self.cube.device,
                     ", ".join(d.device for d in talking))
        if self.cube.by_word and self.cube.preroll is not None:
            spawn(self.cube.checks.word_check())
        if self.cube.hold and self.cube.preroll is not None:
            # The wake word alone may already be plainly the owner's: then the chime comes at once.
            spawn(self.cube.checks.early_check("wake word"))
