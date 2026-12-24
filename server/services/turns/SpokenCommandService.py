"""The commands Sunday acts on itself: mute, stop, the voice, the talk mode and the overlay."""

import asyncio

import numpy as np

from constants.commands.SpokenCommandConstants import (
    ELEVEN_OFF_SAID, ELEVEN_ON_SAID, MUTE_SAID, OVERLAY_OFF_SAID, OVERLAY_ON_SAID, STOP_SAID, UNMUTE_SAID)
from constants.voices.VoiceConfig import log
from services.barge_ins import BargeInService as bargein
from services.devices.CubeRegistryService import overlay_line
from services.devices.MuteService import set_muted
from services.modes import TalkModeService as talk
from services.modes.AlwaysDeviceService import set_always
from services.modes.TalkSwitchService import switch_talk
from services.outputs.SpeechOutService import broadcast
from services.turns.HeardTurnService import HeardTurn
from services.voices import ElevenTTSService as eleven_tts
from services.voices.VoiceModelService import transcribe
from services.voices.VoiceStreamService import eleven


class SpokenCommands:
    """Each returns True when it was asked for, which ends the turn."""

    def __init__(self, cube):
        self.cube = cube

    async def unmute_check(self, segment: np.ndarray):
        """Muted: a wake is only for "unmute". Anything else is dropped, unheard by Claude."""
        heard = await asyncio.get_running_loop().run_in_executor(None, transcribe, segment)
        if heard and UNMUTE_SAID.search(heard):
            set_muted(False, "voice")
        else:
            log.info("muted; dropped: %s", heard or "(nothing)")
        await self.cube.send(type="idle")

    async def said_talk_mode(self, said: "HeardTurn") -> bool:
        """Who holds the conversation. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        talk_to = talk.asked_mode(heard)
        if talk_to:
            # Switching to a brain that can't be had yet still switches: until it connects, answers come
            # the usual way, and the line says so.
            self.cube.log_heard(qid, heard, followup=followup, command="talk " + talk_to,
                           speaker=spk_done("talk mode switched"))
            got = await switch_talk(talk_to, "voice")
            await self.cube.confirm(qid, heard, talk.switch_line(talk_to, got["changed"], got["why_not"] or ""), followup)
            return True
        return False

    async def said_always(self, said: "HeardTurn") -> bool:
        """Listening all the time or only for its name. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        always_to = talk.asked_always(heard)
        if always_to is not None:
            self.cube.log_heard(qid, heard, followup=followup, command="always " + ("on" if always_to else "off"),
                           speaker=spk_done("always listening switched"))
            line = talk.always_line(always_to, set_always(always_to, "voice"))
            await self.cube.confirm(qid, heard, line, followup)
            return True
        return False

    async def said_voice(self, said: "HeardTurn") -> bool:
        """Which voice it speaks in. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        voice = "elevenlabs" if ELEVEN_ON_SAID.match(heard.strip()) else \
            "local" if ELEVEN_OFF_SAID.match(heard.strip()) else ""
        if voice:
            # Confirmed in the voice it switched to.
            self.cube.log_heard(qid, heard, followup=followup, command="voice " + voice,
                           speaker=spk_done("voice switched"))
            changed = eleven.set(voice == "elevenlabs", "voice")
            if voice == "local":
                line = "Okay, back to my normal voice." if changed else "I'm already using my normal voice."
            elif not eleven_tts.KEY:
                line = "I don't have an ElevenLabs key, so I'll keep my normal voice."
            else:
                await eleven.warm()
                line = "Okay, this is my ElevenLabs voice." if changed else "I'm already using ElevenLabs."
            await self.cube.confirm(qid, heard, line, followup)
            return True
        return False

    async def said_overlay(self, said: "HeardTurn") -> bool:
        """The Windows overlay, on or off. True when asked to switch it."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        overlay = "on" if OVERLAY_ON_SAID.match(heard.strip()) else \
            "off" if OVERLAY_OFF_SAID.match(heard.strip()) else ""
        if overlay:
            # Heard and answered the same either way; only that screen changes.
            self.cube.log_heard(qid, heard, followup=followup, command="overlay " + overlay,
                           speaker=spk_done("overlay switched"))
            line = overlay_line(overlay == "on")
            log.info("overlay %s by voice", overlay)
            broadcast(type="overlay", on=overlay == "on", by="voice")
            await self.cube.confirm(qid, heard, line, followup)
            return True
        return False

    async def said_command(self, said: "HeardTurn") -> bool:
        """Mute and stop. True when one was said."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        command = "mute" if MUTE_SAID.match(heard.strip()) else \
            "stop" if STOP_SAID.match(heard.strip()) or bargein.STOP.match(" ".join(heard.split())) else ""
        if command:
            # Done without a word: "mute" turns the microphone off, "stop" silences Sunday.
            self.cube.log_heard(qid, heard, followup=followup, command=command,
                           speaker=spk_done(f"{command}: acts whoever says it"))
            if command == "mute":
                set_muted(True, "voice")
            # Either way every speaker goes quiet now, whichever one heard it.
            await self.cube.barges.stop_everything(command)
            broadcast(type="done", id=qid, command=command)
            await self.cube.send(type="idle")
            return True
        return False
