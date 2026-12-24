"""What clears a listen before it chimes, lights or shows: words, and the owner's voice."""

import asyncio
import contextlib
import time

import numpy as np

from constants.commands.SpokenCommandConstants import MUTE_SAID, STOP_SAID
from constants.voices.VoiceConfig import log, MIC_SETTLE, RATE, spawn, SPEAKER_HIS, WORD_CHECK_S
from services.barge_ins import BargeInService as bargein
from services.devices.CubeRegistryService import said_lately, viewers, words_past_name
from services.outputs.SpeechOutService import broadcast
from services.speakers.WhoseVoiceService import directed, not_his_line, own_playback, speaker_action, speaker_score
from services.utterances import NonspeechService as nonspeech
from services.voices.VoiceModelService import transcribe_scored
from utils.barge_ins.BargeInPhraseUtility import go_on
from utils.voices.LoudnessUtility import loudness

LEVEL_EVERY = 0.05           # the popups hear how loud the speaker is this often at most


class WakeCheck:
    """Checks an open listen's words and voice, and shows it once they clear."""

    def __init__(self, cube):
        self.cube = cube
        self.spk_ok = False            # the speaker check has cleared this wake
        self.spk_busy = False
        self.shown = False             # the popups were told of this listen
        self.level_at = 0.0            # when they last heard how loud the speaker is
        self.words_busy = False
        self.duck_later = []           # devices talking at the wake, turned down once words are heard

    async def early_check(self, what: str):
        """While a held wake listens: score what there is so far, and clear it the moment it
        is plainly the owner's voice. Anything less waits for the whole utterance, unseen and unheard."""
        if self.spk_busy or self.spk_ok or not self.cube.hold:
            return
        self.spk_busy = True
        qid = self.cube.qid
        try:
            audio = self.cube.preroll if what == "wake word" else self.wake_audio()
            spk = await speaker_score(audio)
            self.cube.spk_early = spk
            if self.cube.qid != qid or self.cube.vad is None:
                return
            action, why = speaker_action(spk, barge=bool(self.cube.barge), playback=own_playback(self.cube.wake_info))
            if spk.get("verdict") == "accept" and action == "pass":
                log.info("speaker check (%s) on %s: %.3f, his voice: chime %.0f ms after the wake", what, self.cube.device,
                         spk["score"], (time.monotonic() - self.cube.listen_started) * 1000)
                await self.verified()
            else:
                log.info("speaker check (%s) on %s: %s %s, holding the chime (%s)", what, self.cube.device,
                         spk.get("score"), spk.get("verdict"), why)
        finally:
            self.spk_busy = False

    async def verified(self):
        """The voice is the speaker's: once words have been heard too, the device chimes and lights,
        and the overlay shows."""
        if self.spk_ok:
            return
        self.spk_ok = True
        if self.cube.words_ok:
            await self.show()

    async def word_check(self):
        """Check that "Sunday" is in the second before the wake fired. Nothing chimes, lights or shows until
        real words arrive (partial()), so coughs and TV never get that far."""
        if self.cube.words_ok or self.words_busy or self.cube.preroll is None:
            return
        self.words_busy = True
        qid, began = self.cube.qid, time.monotonic()
        try:
            text, scored = await asyncio.get_running_loop().run_in_executor(
                None, transcribe_scored, self.cube.preroll[-int(WORD_CHECK_S * RATE):], False)
        except Exception:
            log.exception("wake word check failed")
            return
        finally:
            self.words_busy = False
        if self.cube.qid != qid or self.cube.vad is None or self.cube.words_ok:
            return
        ms = (time.monotonic() - began) * 1000
        named = nonspeech.wake_word_heard(text, scored)
        if named and nonspeech.wake_word_heard(said_lately(began - 3.0)):
            named = False      # a word like its name, in what a device was just saying itself
        if named:
            # Its name alone is not a request: nothing chimes until the speaker's words are in (words_in).
            log.info("wake word heard on %s in %.0f ms: %s; nothing chimes until his words are in",
                     self.cube.device, ms, text)
            self.cube.named = True
        elif self.cube.ear and self.cube.barge and self.cube in self.cube.barge["devices"]:
            # A nameless wake while it talks is its own reply: close the mic now and leave the
            # speaker's words to the open ear.
            log.info("no wake word in the wake on %s over its own reply (%.0f ms, %r): the mic closes",
                     self.cube.device, ms, text)
            self.cube.log_heard(qid, text, discarded="no words: no name in a wake over its own reply")
            self.cube.vad = None
            await self.cube.barges.release_barge(self.cube.barge, go_on("no name over its own reply"), "", qid)
            await self.cube.close_mic(qid)
        else:
            # Its name may still turn up in what the speaker goes on to say (words_in).
            log.info("no wake word in the wake on %s (%.0f ms, %r): nothing chimes, lights or shows until "
                     "words are heard", self.cube.device, ms, text)

    async def words_in(self, text: str, scored: list):
        """A running transcript of an uncleared listen. A stop or mute clears it; otherwise it needs real
        words and its name (a follow-up needs only words), then words_for_sunday."""
        plain = " ".join(text.split())
        if MUTE_SAID.match(plain) or STOP_SAID.match(plain) or bargein.STOP.match(plain):
            await self.heard_words("a stop")
            return
        if not words_past_name(text, scored):
            return
        if self.cube.named:
            why = "words after its name"
        elif nonspeech.wake_word_heard(text, scored):
            self.cube.named = True
            why = "its name, as he goes on"
        elif self.cube.by_word:
            return     # a wake no name has cleared: a cough, a television or the room, until its name turns up
        else:
            why = "words"
        # Off the running transcripts, so a stop said meanwhile is still caught at once.
        self.ask_if_his(why, text)

    def ask_if_his(self, why: str, text: str):
        """Put these words to words_for_sunday: now, or next if it is already asking."""
        self.said_next = (why, text)
        if not self.said_busy:
            self.said_busy = True
            spawn(self.words_for_sunday())

    async def words_for_sunday(self):
        """Check that the newest words are the owner's (voice score, else the directed judge; a late judge
        lets them through). Nothing chimes or shows until then; nothing is dropped here."""
        qid, vad = self.cube.qid, self.cube.vad
        try:
            while self.said_next and self.cube.qid == qid and self.cube.vad is vad and not self.cube.words_ok:
                (why, text), self.said_next = self.said_next, None
                n = len(nonspeech.words(text))
                if n <= self.said_upto:
                    continue
                self.said_upto = n
                spk = await speaker_score(self.wake_audio())
                score = spk.get("score")
                verdict = None
                if score is not None and score >= SPEAKER_HIS:
                    # The owner's voice clears the chime and duck; without a name or wake, the words
                    # still show only once the final judge accepts them.
                    ok, by = True, f"his voice, {score:.2f}"
                elif n < 2:
                    continue        # one word is too little for the judge, which calls it overheard
                elif self.cube.idle and score is not None and score < not_his_line(self.cube):
                    continue        # always listening: plainly someone else's, dropped when it ends
                else:
                    verdict = await directed(text, self.cube.idle)
                    ok, by = verdict is not False, "said to Sunday" if verdict else "no verdict in time"
                if self.cube.qid != qid or self.cube.vad is not vad or self.cube.words_ok:
                    return
                if ok:
                    self.judged = by == "said to Sunday"
                    if verdict is True:
                        self.show_ok = True     # no verdict in time clears the listen, but shows nothing
                    await self.heard_words(f"{why}; {by}")
                    return
                log.info("words on %s read as overheard (voice %s): nothing shows yet: %s", self.cube.device,
                         "unscored" if score is None else f"{score:.2f}", text[:80])
        finally:
            if self.cube.qid == qid and self.cube.vad is vad:
                self.said_busy = False      # otherwise the next listen has begun, and is its own

    async def heard_words(self, why: str):
        """Words, not a sound: whatever was talking turns down for the speaker now, and once the voice
        is the speaker's too (when that is checked) the device chimes and lights and the overlay shows."""
        if self.cube.words_ok:
            return
        self.cube.words_ok = True
        log.info("words on %s (%s), %.0f ms after the mic opened", self.cube.device, why,
                 (time.monotonic() - self.cube.listen_started) * 1000)
        await self.duck_others()
        if not self.cube.hold or self.spk_ok:
            await self.show()

    async def duck_others(self):
        devs, self.duck_later = self.duck_later, []
        for dev in devs:
            await dev.send(type="duck", on=True)

    async def show(self):
        await self.cube.send(type="speech")
        if self.show_pending and not self.cube.unmute_only:
            self.show_listening()
        self.show_pending = False

    def show_listening(self):
        """The popups hear that this listen is open, whether its name opened it, and whether it cut in on
        what was being said."""
        self.shown = True
        broadcast(type="listening", id=self.cube.qid, device=self.cube.device, ear=self.cube.ear, followup=self.cube.followup,
                  named=self.cube.named, cut=bool(self.cube.barge))

    def show_level(self, samples: np.ndarray):
        """The popups hear how loud the speaker is, in a listen they were told of."""
        now = time.monotonic()
        if not viewers or not self.shown or now - self.level_at < LEVEL_EVERY or not len(samples):
            return
        self.level_at = now
        with contextlib.suppress(Exception):     # never in the way of the audio itself
            broadcast(type="level", who="you", id=self.cube.qid, v=loudness(samples, -50, -12))

    async def his_turn(self, vad):
        """The popups hear that the mic is open for the speaker to go on, until the window closes or
        someone talks in it."""
        qid = self.cube.qid
        broadcast(type="turn", on=True, id=qid, seconds=self.cube.mic.no_speech_timeout)
        while self.cube.vad is vad and not self.cube.heard_speech:
            await asyncio.sleep(0.05)
        broadcast(type="turn", on=False, id=qid)

    def wake_audio(self) -> np.ndarray:
        """The wake word, if the device sent it, and everything heard since."""
        parts = ([self.cube.preroll] if self.cube.preroll is not None else []) + \
            ([np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]] if self.cube.heard_audio else [])
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
