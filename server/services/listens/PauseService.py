"""Pauses in a listen: whether the speaker has finished."""

import asyncio
import contextlib
import time

import numpy as np

from constants.voices.VoiceConfig import (
    END_SILENCE, log, MIC_SETTLE, NAME_WAIT_S, RATE, spawn, TURN_CHECK, WORDS_DONE_S)
from services.devices.CubeRegistryService import said_lately, words_past_name
from services.speakers.WhoseVoiceService import speaker_score
from services.startups.OptionalPartService import turn_end
from services.utterances import NonspeechService as nonspeech
from services.voices.VoiceModelService import transcribe_scored, turn_ender


class PauseReader:
    """Reads each pause: finished, thinking, or its name and nothing yet."""

    def __init__(self, cube):
        self.cube = cube

    async def read_all(self, audio: np.ndarray) -> tuple:
        """(text, scored) for `audio`, ending TURN_CHECK into the pause. Reuses a running transcript that
        started after the last word, so the recognizer never runs twice on the same words."""
        last_word = len(audio) - int(max(0.0, TURN_CHECK - 0.1) * RATE)

        def covering():
            pr = self.cube.mic.partial_read
            return (pr[1], pr[2]) if pr is not None and pr[0] >= last_word else None
        if (got := covering()) is not None:
            return got
        if self.cube.mic.partial_busy and self.cube.mic.partial_len >= last_word:
            # Wait for its transcript only, not its directed-judge call, which can take a second.
            for _ in range(75):
                if (got := covering()) is not None:
                    return got
                if not self.cube.mic.partial_busy:
                    break
                await asyncio.sleep(0.02)
        if (got := covering()) is not None:
            return got
        return await asyncio.get_running_loop().run_in_executor(None, transcribe_scored, audio)

    async def end_check(self, qid, vad, read: tuple | None = None, snap: tuple | None = None):
        """At a TURN_CHECK pause, decide finished or thinking (TurnEndService.py) with the mic still open.
        Finished ends the turn now; unfinished waits out END_SILENCE and checks again."""
        loop = asyncio.get_running_loop()
        # snap: (the audio as it was at the pause, when) - name_only's, read before this.
        audio, paused = snap if snap is not None else (np.concatenate(self.cube.heard_audio)[MIC_SETTLE:], time.monotonic())
        self.cube.t_last_word = paused - TURN_CHECK
        pre = self.cube.preroll
        spk_task = loop.create_task(speaker_score(np.concatenate([pre, audio]) if pre is not None else audio))
        text, scored, verdict, text_ms = None, None, {"done": False, "why": "not read"}, 0
        # How the speaker sounded is read beside the transcript, not after it; decide() then finds it
        # remembered. The snapshot ends TURN_CHECK into the silence.
        sounded = loop.run_in_executor(None, turn_ender.probability, audio, TURN_CHECK) \
            if turn_ender.has_model else None
        try:
            # What name_only already read is used as it is (read).
            text, scored = read if read is not None else await self.read_all(audio)
            text_ms = int((time.monotonic() - paused) * 1000)
            if sounded is not None:
                with contextlib.suppress(Exception):
                    await sounded
            verdict = await loop.run_in_executor(None, turn_ender.decide, audio, text or "",
                                                 TURN_CHECK + time.monotonic() - paused, TURN_CHECK)
        except Exception:
            log.exception("reading his pause failed; waiting out the full pause")
            verdict = {"done": False, "why": "the check failed"}
        if self.cube.qid != qid or self.cube.vad is not vad:
            spk_task.cancel()            # the listen ended another way meanwhile
            return
        self.end_busy = False
        if self.end_spoke:
            spk_task.cancel()
            self.end_text = None
            return                       # the speaker went on: the next pause is read again
        took = int((time.monotonic() - paused) * 1000)
        if verdict.get("done"):
            self.end_why = f"finished ({verdict.get('why', '')}), read in {took} ms (text at {text_ms} ms)"
            log.info("end of his turn on %s at a %.1f s pause: %s: %s", self.cube.device, TURN_CHECK, self.end_why,
                     (text or "")[:80])
            await self.cube.mic.end_utterance(text, scored, spk_task)
            return
        # The voice score is kept for the turn the wait may end in, so it isn't read twice.
        self.end_spk = spk_task
        # Words that read finished wait less (WORDS_DONE_S): the model misses some finished questions,
        # and real thinking pauses mostly follow unfinished words.
        words_done = bool(text) and turn_end.explain(text)[0]
        wait = WORDS_DONE_S if words_done else END_SILENCE
        self.end_why = f"sounded unfinished ({verdict.get('why', '')}), waited {wait:.1f} s"
        self.end_text = (text, scored)
        self.end_until = paused + (wait - TURN_CHECK)
        log.info("his pause on %s sounded unfinished (%s, %d ms): %s", self.cube.device, verdict.get("why", ""), took,
                 (text or "")[-60:])

    def may_wait_for_words(self) -> bool:
        """The speaker paused in a Mac listen that nothing has cleared and that has its name in it: it
        may hold its name and nothing else yet (name_only)."""
        if not (self.cube.ear and self.cube.by_word and not self.cube.words_ok and not self.cube.unmute_only and not self.cube.barge):
            return False
        said = self.cube.last_said
        return self.cube.named or bool(said and nonspeech.wake_word_heard(*said))

    async def name_only(self, qid, vad):
        """A pause in a Mac listen: words after its name end it normally; its name alone keeps the mic open
        NAME_WAIT_S for the request; no name at all means it was a sound, and it is dropped."""
        loop = asyncio.get_running_loop()
        audio = np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]
        snapped = time.monotonic()
        text, scored, name = "", [], False
        try:
            text, scored = await self.read_all(audio) if self.cube.mic.short_vad else \
                await loop.run_in_executor(None, transcribe_scored, audio, False)
            name = nonspeech.wake_word_heard(text, scored)
            if not name and not self.cube.named and self.cube.preroll is not None and not words_past_name(text, scored):
                name = nonspeech.wake_word_heard(*await loop.run_in_executor(
                    None, transcribe_scored, np.concatenate([self.cube.preroll, audio]), False))
        except Exception:
            log.exception("reading a pause after its name failed; ending the utterance")
        if self.cube.qid != qid or self.cube.vad is not vad:
            return
        self.name_busy = False
        if name and not nonspeech.wake_word_heard(said_lately(time.monotonic() - 3.0)):
            self.cube.named = True
        if self.cube.words_ok or not self.cube.named or words_past_name(text, scored):
            if self.cube.mic.short_vad and (self.cube.words_ok or words_past_name(text, scored)):
                # Words after its name: the same finished-or-thinking check as any pause (end_check).
                spoke = self.end_spoke
                self.end_busy, self.end_spoke, self.end_until = True, False, 0.0
                if spoke:
                    await self.end_check(qid, vad)
                else:
                    await self.end_check(qid, vad, (text, scored), (audio, snapped))
                return
            await self.cube.mic.end_utterance()
            return
        self.name_wait_until = time.monotonic() + NAME_WAIT_S
        log.info("its name and nothing after it yet on %s (%r): the mic stays open %.0f s for what he wants, "
                 "and nothing chimes until it is in", self.cube.device, text[:60], NAME_WAIT_S)

    async def paused(self) -> bool:
        """The detector heard the speaker pause: read whether the turn is over. True when the listen ends here."""
        if not self.cube.vad.empty() and not self.name_busy and not self.end_busy:
            if self.may_wait_for_words():
                # A pause after its name, perhaps with nothing else said: read it before the mic
                # closes on the speaker (name_only), and keep listening meanwhile.
                self.name_busy, self.end_spoke = True, False
                while not self.cube.vad.empty():
                    self.cube.vad.pop()
                spawn(self.name_only(self.cube.qid, self.cube.vad))
            elif self.cube.mic.short_vad:
                # A short pause: whether the speaker has finished is read from the words and how they were
                # said (end_check), while the mic stays open.
                while not self.cube.vad.empty():
                    self.cube.vad.pop()
                self.end_busy, self.end_spoke, self.end_until = True, False, 0.0
                spawn(self.end_check(self.cube.qid, self.cube.vad))
            else:
                await self.cube.mic.end_utterance()
                return True
        return False

    async def pause_ended(self) -> bool:
        """The wait after a pause that sounded unfinished. True when the listen ends here."""
        if self.end_until and not self.end_busy:
            # The speaker sounded unfinished: the rest of the long wait, unless speech resumes.
            if self.cube.vad.is_speech_detected():
                self.end_until = 0.0
                if (spk := getattr(self, "end_spk", None)) is not None:
                    spk.cancel()         # the speaker went on: the turn is scored on all of it
                    self.end_spk = None
            elif time.monotonic() >= self.end_until:
                # Nothing said since the pause was read, so what was read then is all of it,
                # and so is the voice scored then.
                text, scored = getattr(self, "end_text", None) or (None, None)
                spk, self.end_spk = getattr(self, "end_spk", None), None
                await self.cube.mic.end_utterance(text, scored, spk if text is not None else None)
                return True
        return False

    async def name_wait_ended(self) -> bool:
        """The wait for the speaker's words after its name. True when the listen ends here."""
        if self.name_wait_until and not self.name_busy and time.monotonic() > self.name_wait_until \
                and not self.cube.vad.is_speech_detected():
            log.info("nothing after its name on %s in %.0f s: the mic closes", self.cube.device, NAME_WAIT_S)
            await self.cube.mic.end_utterance()
            return True
        return False
