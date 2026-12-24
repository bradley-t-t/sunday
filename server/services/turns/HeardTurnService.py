"""One turn as it was heard: the words, whose voice, and whether they were for Sunday."""

import asyncio
import time

import numpy as np

from constants.commands.SpokenCommandConstants import (
    ELEVEN_OFF_SAID, ELEVEN_ON_SAID, MUTE_SAID, OVERLAY_OFF_SAID, OVERLAY_ON_SAID, STOP_SAID, UNMUTE_SAID)
from constants.voices.VoiceConfig import log, SPEAKER, SPEAKER_HIS
from services.barge_ins import BargeInService as bargein
from services.devices.CubeRegistryService import computer_playing, words_past_name
from services.modes import TalkModeService as talk
from services.outputs.SpeechOutService import broadcast
from services.speakers.WhoseVoiceService import (
    directed, not_for_sunday, not_his_line, own_playback, speaker_action, speaker_log, speaker_score, words_decide)
from services.utterances import NonspeechService as nonspeech
from services.memories.VoiceNotesService import notes
from services.voices.VoiceModelService import transcribe_scored, voiceprint
from utils.barge_ins.BargeInPhraseUtility import go_on


class HeardTurn:
    """One turn as it was heard (CubeSession.hear_turn): the speaker's words, whose voice, and what they are."""

    def __init__(self, cube, qid: str, followup: bool, barge: dict | None):
        self.cube, self.qid, self.followup, self.barge = cube, qid, followup, barge

    def spk_done(self, done: str) -> dict:
        rec = speaker_log(self.kind, self.cube.device, self.qid, self.spk, self.action, self.spk_why, done,
                          self.heard or "", self.spk_extra)
        self.cube.archive(self.spk_audio, {"qid": self.qid, "device": self.cube.device, "text": self.heard, **rec,
                                           "followup": self.followup, "barge": bool(self.barge)})
        return rec


class TurnHearing:
    """Reads a turn, and drops what was not said to Sunday."""

    def __init__(self, cube):
        self.cube = cube

    async def ignore(self, qid, heard: str, followup: bool, why: str, spk_rec: dict):
        """Not the owner's voice: nothing is said, nothing chimes, nothing shows."""
        log.info("ignored (%s): %s", why, heard)
        self.cube.log_heard(qid, heard, followup=followup, discarded=why, speaker=spk_rec)
        await self.cube.dropped(qid)

    async def hear_turn(self, segment, qid: str, followup: bool, playing: bool, barge: dict | None, heard: str | None,
                        wake: dict | None, spk: dict | None, pre_scored, spk_future) -> "HeardTurn":
        """What was said and whose voice it is: the transcription and the voice score, side by side."""
        loop = asyncio.get_running_loop()
        said = HeardTurn(self.cube, qid, followup, barge)
        said.heard, said.spk = heard, spk
        # The last word and how the end of the turn was read, for this turn's stopwatch (the next
        # listen moves both).
        said.t_end0 = getattr(self.cube, "t_last_word", 0) or self.cube.t_end
        said.end_why0 = getattr(self.cube.pauses, "end_why", "")
        said.enforce = SPEAKER and voiceprint.enforcing
        # Held, nothing shows until the voice is the owner's; the same while enforcing for anything else.
        # And nothing shows for a listen no words have cleared yet, until these are found to be words.
        said.words = not wake or wake.get("words", True)
        said.quiet = (said.enforce and not (wake and wake.get("cleared"))) or not said.words
        if not said.quiet:
            broadcast(type="status", id=qid, text="Thinking", kind="thinking")
        # Whose voice, scored alongside the transcription: the wake word and what followed it.
        said.spk_audio = None
        if segment is not None:
            pre = (wake or {}).get("preroll")
            said.spk_audio = np.concatenate([pre, segment]) if pre is not None else segment
        spk_task = spk_future or (loop.create_task(speaker_score(said.spk_audio)) if said.spk is None else None)
        said.scored = pre_scored        # how sure the recognizer was of each word (NonspeechService.py)
        try:
            if said.heard is None:      # already transcribed when the open ear heard it, or at the pause
                said.heard, said.scored = await loop.run_in_executor(None, transcribe_scored, segment)
        except BaseException:
            if spk_task:
                spk_task.cancel()
            if barge:
                await self.cube.barges.release_barge(barge, go_on("transcription failed"), "", qid)
            raise
        said.t_text = time.monotonic()
        if spk_task:
            said.spk = await spk_task
        said.spk = said.spk or {"score": None, "verdict": "off", "speech_s": 0.0, "ms": 0, "emb": None}
        waited = max(0.0, time.monotonic() - said.t_text)
        said.idle = bool((wake or {}).get("idle"))
        said.kind = "open ear" if segment is None else "always listening" if said.idle else "follow-up" if followup else \
            "wake over its speech" if barge else "wake"
        info = (wake or {}).get("info") or {}
        said.action, said.spk_why = speaker_action(said.spk, barge=bool(barge), playback=own_playback(info))
        if info.get("by") == "button":
            said.action, said.spk_why = "pass", "the button: someone at the cube"
        plain = " ".join((said.heard or "").split())
        said.always = bool(MUTE_SAID.match(plain) or STOP_SAID.match(plain) or bargein.STOP.match(plain)
                           or (barge and barge.get("early")))
        said.spk_extra = {"kind": said.kind, "waited_ms": int(waited * 1000), "prob": info.get("prob"),
                          "echo": info.get("echo"), "computer_audio": playing or computer_playing(),
                          "early": (self.cube.spk_early or {}).get("score") if wake else None}
        return said

    async def wordless(self, said: "HeardTurn", wake: dict | None, segment) -> str:
        """Why what was said has no words in it for Sunday, or ""."""
        # No real words means no answer and no sound. A plain stop or mute always acts.
        no_words = "" if said.always else nonspeech.junk(said.heard or "", said.scored)
        if not no_words and not said.always and not said.words and (wake or {}).get("by_word") \
                and not words_past_name(said.heard or "", said.scored):
            no_words = "its name and nothing after it"     # its name alone asks for nothing
        # A wake-word wake is answered only if its name was heard somewhere; otherwise a cough or the
        # TV woke it, whatever the voice score. A loud word then a pause ("Huh?") is not its name.
        if not no_words and not said.always and not said.words and (wake or {}).get("by_word") \
                and not (wake or {}).get("named") \
                and not nonspeech.wake_word_heard(said.heard, said.scored):
            pre = wake.get("preroll")
            whole = await asyncio.get_running_loop().run_in_executor(
                None, transcribe_scored, np.concatenate([pre, segment]), False) \
                if pre is not None and segment is not None else ("", [])
            if not nonspeech.wake_word_heard(*whole):
                no_words = "woken by a sound: its name is not in what it heard"
        return no_words

    def own_echo(self, said: "HeardTurn", barge: dict | None, recent: str) -> str:
        """Why what was heard is Sunday's own voice, or ""."""
        said_cmd = MUTE_SAID.match(said.heard.strip()) or STOP_SAID.match(said.heard.strip()) or UNMUTE_SAID.search(said.heard) \
            or talk.asked_mode(said.heard) or talk.asked_always(said.heard) is not None \
            or ELEVEN_ON_SAID.match(said.heard.strip()) or ELEVEN_OFF_SAID.match(said.heard.strip()) \
            or OVERLAY_ON_SAID.match(said.heard.strip()) or OVERLAY_OFF_SAID.match(said.heard.strip())
        own = None if said_cmd else bargein.own_voice(said.heard, " ".join(
            x for x in (recent, barge["saying"] if barge else "") if x))
        return own["why"] if own else ""

    async def said_own_voice(self, said: "HeardTurn", barge: dict | None, recent: str) -> bool:
        """Its own voice, written down as if the speaker had said it. True when that ends the turn."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        own = self.own_echo(said, barge, recent)
        if own:
            # Dropped whole. No answer, and nothing said about it either: no "didn't catch that", no apology.
            log.info("discarded (its own voice: %s): %s", own, heard)
            self.cube.log_heard(qid, heard, followup=followup, discarded="its own voice", reason=own,
                           speaker=spk_done("its own voice"))
            await self.cube.dropped(qid)
            return True
        return False

    async def not_his_voice(self, said: "HeardTurn") -> bool:
        """Plainly not the owner's voice, or borderline and not said to Sunday. True when that ends the turn."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        enforce, spk, action, idle = said.enforce, said.spk, said.action, said.idle
        # Whose voice: plainly not the owner's is ignored without a sound; a borderline score goes
        # ahead only if the words were said to Sunday.
        if enforce and action == "reject" and not words_decide(spk, self.cube):
            await self.ignore(qid, heard, followup, "not his voice", spk_done("ignored"))
            return True
        if enforce and action in ("borderline", "reject") and not nonspeech.opens_with_name(heard):
            # In a follow-up or always-listening listen no verdict in time is not a yes either.
            # A name-first line skips this, as in not_said_to_it: the judge reads it as room talk.
            verdict = await directed(heard, idle)
            if verdict is False or (verdict is None and followup):
                why = "not plainly his voice, and " + ("not said to Sunday" if verdict is False else "no verdict")
                await self.ignore(qid, heard, followup, why, spk_done("ignored after the directed check"))
                return True
        return False

    async def not_said_to_it(self, said: "HeardTurn", wake: dict | None, playing: bool) -> bool:
        """Whether the words were for Sunday. True when they were not, which ends the turn."""
        qid, followup, heard, barge, spk_done = said.qid, said.followup, said.heard, said.barge, said.spk_done
        words, idle, spk = said.words, said.idle, said.spk
        # Its name opened this listen: what follows is said to Sunday, whatever
        # the computer is playing.
        why = "" if ((wake or {}).get("named") and not followup) else \
            await not_for_sunday(heard, followup, playing or computer_playing())
        if not why and followup and not (wake or {}).get("judged") and not nonspeech.opens_with_name(heard) \
                and (verdict := await directed(heard, idle)) is not True:
            # Nameless follow-up words go to the judge with what Sunday just said; a late verdict is
            # not a yes. Words opening with its name skip the judge.
            why = "not said to Sunday: " + ("what always listening heard" if idle else "the follow-up") \
                + (" read as overheard" if verdict is False else ": no verdict")
        if not why and not words and wake and wake.get("by_word") and not barge \
                and spk.get("score") is not None and spk["score"] < not_his_line(self.cube) \
                and await directed(heard) is False:
            # Dropped only when both the words and the voice say it was the TV or the room; either
            # one alone keeps it.
            why = f"not said to Sunday: the words read as overheard and the voice scored {spk['score']:.2f}"
        spk_rec = spk_done("dropped: " + why if why else "answered")
        self.cube.log_heard(qid, heard, followup=followup, computer_audio=playing or computer_playing(),
                       discarded=why or None, speaker=spk_rec)
        if why:
            log.info("discarded (%s): %s", why, heard)
            if len(nonspeech.real_words(heard)) >= 3 and (not idle or (spk.get("score") or 0) >= SPEAKER_HIS):
                # Logged as dropped so "did you hear that?" gets the truth; from always listening,
                # only when it sounds like the owner, or the room fills the log.
                notes.log("dropped", heard)
            await self.cube.dropped(qid)
            return True
        return False
