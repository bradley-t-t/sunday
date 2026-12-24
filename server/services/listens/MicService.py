"""One device's open mic, from opening to the end of the utterance."""

import asyncio
import time

import numpy as np

from constants.voices.VoiceConfig import (
    AUDIO_GATE, DATA, END_SILENCE, FOLLOWUP, FOLLOWUP_WINDOW, log, MAX_UTTERANCE, MIC_SETTLE, NO_SPEECH_RETRY_DB,
    NO_SPEECH_TIMEOUT, PARTIAL_EVERY, RATE, spawn, SPEAKER, SPEAKER_EARLY_S, TURN_CHECK, UNNAMED_CLOSE_S)
from services.barge_ins import BargeInService as bargein
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import computer_playing, said_lately, viewers, words_past_name
from services.modes import TalkModeService as talk
from services.modes.AlwaysDeviceService import last_spoke_to
from services.modes.TalkSwitchService import convo
from services.outputs.SpeechOutService import broadcast, new_qid
from services.utterances import NonspeechService as nonspeech
from services.voices.VoiceModelService import new_vad, transcribe_scored, turn_ender, voiceprint
from utils.barge_ins.BargeInPhraseUtility import go_on


class Mic:
    """Runs one listen at a time."""

    def __init__(self, cube):
        self.cube = cube
        self.last_audio = 0.0
        self.spk_next = SPEAKER_EARLY_S   # seconds heard at which a held wake is scored next

    def open_mic(self, followup: bool = False, sure: bool = True, idle: bool = False):
        self.cube.followup = followup       # opened after a reply, without the wake word
        self.cube.idle = idle               # opened by always listening, for speech it heard
        self.no_speech_timeout = convo.window(FOLLOWUP_WINDOW) if followup else NO_SPEECH_TIMEOUT
        enrolling = followup and time.monotonic() < self.cube.enroll_until
        if enrolling:
            # The answer to the voiceprint request: more time to start, and pauses between
            # sentences don't end it.
            self.no_speech_timeout = 12.0
        # A normal listen is checked for its end after a short pause (end_check, TurnEndService.py), and
        # ends for certain at END_SILENCE. Enrolling, and muted, keep the long wait.
        self.short_vad = turn_ender is not None and not enrolling and not mute.muted and TURN_CHECK < END_SILENCE
        self.cube.vad = new_vad(3.0, 40.0) if enrolling else new_vad(TURN_CHECK) if self.short_vad else new_vad()
        self.cube.pauses.end_busy, self.cube.pauses.end_until, self.cube.pauses.end_spoke, self.cube.pauses.end_why = False, 0.0, False, ""
        self.partial_read, self.partial_len = None, 0
        self.cube.listen_started = time.monotonic()
        self.last_audio = time.monotonic()
        self.cube.heard_speech = False
        self.audio_bytes = 0
        self.cube.heard_audio = []
        self.received = 0          # samples since the mic opened
        self.last_partial = 0.0
        self.partial_busy = False
        self.cube.qid = new_qid()           # this question's id, on every event about it
        self.cube.unmute_only = mute.muted       # muted: listen for "unmute" and nothing else
        if followup:
            self.cube.preroll, self.cube.wake_info = None, None
        # Enforcing, a wake is quiet and unseen until the voice is the speaker's (verified()).
        # A follow-up window has no chime to hold, but what shows of it waits the same way.
        self.cube.hold = SPEAKER and voiceprint.enforcing and not self.cube.unmute_only \
            and (self.cube.wake_info or {}).get("by") != "button"
        self.cube.checks.spk_ok, self.cube.checks.spk_busy, self.cube.spk_early, self.spk_next = False, False, None, SPEAKER_EARLY_S
        # Nothing chimes or shows until words are heard (word_check or words_in), which a cough
        # never has. The button means someone is at the cube, so it needs no words.
        button = (self.cube.wake_info or {}).get("by") == "button"
        self.cube.by_word = not followup and not button
        self.cube.words_ok, self.cube.checks.words_busy, self.cube.checks.duck_later = button, False, []
        self.cube.checks.said_busy, self.cube.checks.said_upto, self.cube.checks.said_next = False, 0, None   # words_for_sunday: asking now, how much it asked about, what is next
        self.cube.checks.judged = False            # the judge read words of this listen as said to Sunday
        self.cube.checks.show_ok = False           # the judge said yes to words of this listen: the popups may be told them
        self.cube.named = False             # "Sunday" itself was heard in this listen
        self.cube.last_said = None          # the newest running transcript, (text, scored)
        self.cube.pauses.name_busy, self.cube.pauses.name_wait_until = False, 0.0   # name_only: deciding, and open for the speaker's words until
        self.cube.checks.show_pending, self.cube.checks.shown = True, False
        if self.cube.words_ok and not self.cube.hold and not self.cube.unmute_only:
            self.cube.checks.show_listening()
            self.cube.checks.show_pending = False
        spawn(self.mic_watchdog(self.cube.vad))
        if followup and not idle:
            spawn(self.cube.checks.his_turn(self.cube.vad))

    async def mic_watchdog(self, vad):
        """Close the mic even if the cube stops sending audio, so it never waits forever."""
        await asyncio.sleep(self.no_speech_timeout + 1)
        while self.cube.vad is vad:
            stalled = time.monotonic() - self.last_audio > 1.5
            if self.cube.heard_speech and (stalled or time.monotonic() - self.cube.listen_started > MAX_UTTERANCE):
                # Background sound can keep the detector from ever hearing the speaker stop, and
                # the cube stops sending when muted. Answer what was heard rather than drop it.
                log.info("ending the utterance (%s): %d bytes of audio", "audio stopped" if stalled else "time limit",
                         self.audio_bytes)
                segment = np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]
                self.cube.vad = None
                self.cube.t_end = time.monotonic()
                await self.cube.send(type="stop_listening")
                self.cube.taker.start_turn(segment)
                return
            if not self.cube.heard_speech:
                log.info("closing the mic: %d bytes of audio arrived, speech %s", self.audio_bytes, self.cube.heard_speech)
                self.cube.vad = None
                if self.cube.barge:
                    await self.cube.barges.release_barge(self.cube.barge, go_on("no speech heard"), "", self.cube.qid)
                await self.cube.close_mic(self.cube.qid)
                return
            await asyncio.sleep(1)

    async def unnamed_check(self, qid, vad):
        """After UNNAMED_CLOSE_S, read the wake word and everything since as one stretch (more reliable than
        the wake's second alone). Its name clears the listen; otherwise the mic closes."""
        parts = ([self.cube.preroll] if self.cube.preroll is not None else []) + [np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]]
        try:
            text, scored = await asyncio.get_running_loop().run_in_executor(
                None, transcribe_scored, np.concatenate(parts), False)
        except Exception:
            log.exception("name check over the first seconds failed; leaving the mic open")
            return
        if self.cube.qid != qid or self.cube.vad is not vad or self.cube.words_ok:
            return
        if self.cube.named:
            return      # its name turned up meanwhile (name_only): the mic is open for the speaker's words
        if nonspeech.wake_word_heard(text, scored) and not nonspeech.wake_word_heard(said_lately(time.monotonic() - 3.0)):
            self.cube.named = True
            if words_past_name(text, scored):
                log.info("its name in the first seconds on %s: %s", self.cube.device, text[:80])
                self.cube.checks.ask_if_his("its name, with what followed", text)
            else:
                log.info("its name in the first seconds on %s, and no words yet: the mic stays open for them",
                         self.cube.device)
            return
        log.info("closing the mic on %s: no name in its first %.0f s (%r), so not said to Sunday",
                 self.cube.device, UNNAMED_CLOSE_S, text[:80])
        try:
            # Kept for reading back what a closed Mac wake really held: the last 30 of them.
            import soundfile
            keep = DATA / "closed-wakes"
            keep.mkdir(exist_ok=True)
            soundfile.write(keep / f"{time.strftime('%Y%m%d-%H%M%S')}-{self.cube.device}.wav", np.concatenate(parts), RATE)
            for old in sorted(keep.glob("*.wav"))[:-30]:
                old.unlink()
        except (ImportError, OSError, RuntimeError) as e:
            log.warning("a closed wake's audio could not be saved: %s: %s", type(e).__name__, e)
        except Exception:
            log.exception("a closed wake's audio could not be saved")
        self.cube.log_heard(qid, text, discarded="no words: no name in the first seconds")
        self.cube.vad = None
        if self.cube.barge:
            await self.cube.barges.release_barge(self.cube.barge, go_on("no name heard"), "", qid)
        await self.cube.close_mic(qid)

    async def end_utterance(self, heard: str | None = None, scored=None, spk_future=None):
        """The utterance is everything since the mic opened: the detector notices speech too late to mark
        its start, so it is trusted only for the end. Reuses what end_check already read."""
        segment = np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]
        self.cube.vad = None
        self.cube.t_end = time.monotonic()
        if not getattr(self.cube, "t_last_word", 0) or self.cube.t_last_word < self.cube.listen_started:
            self.cube.t_last_word = self.cube.t_end - (END_SILENCE if not self.short_vad else TURN_CHECK)
        await self.cube.send(type="stop_listening")
        self.cube.taker.start_turn(segment, heard, scored, spk_future)

    async def on_audio(self, pcm: bytes):
        self.audio_bytes += len(pcm)
        self.last_audio = time.monotonic()
        samples = talk.pcm_float(pcm)
        self.cube.heard_audio.append(samples)
        self.received += len(samples)
        self.cube.checks.show_level(samples)
        self.cube.vad.accept_waveform(samples)
        if self.cube.vad.is_speech_detected() and not self.cube.heard_speech:
            # The detector calls a cough speech too: what clears the wake is the words in the
            # running transcripts (words_in), never this.
            self.cube.heard_speech = True
        self.score_held()
        self.read_so_far()
        if (self.cube.pauses.end_busy or self.cube.pauses.name_busy) and self.cube.vad.is_speech_detected():
            self.cube.pauses.end_spoke = True        # the speaker went on while the pause was being read: it wasn't the end
        if await self.cube.pauses.paused() or await self.cube.pauses.pause_ended() or await self.cube.pauses.name_wait_ended():
            return
        self.check_unnamed()
        if not self.cube.heard_speech and time.monotonic() - self.cube.listen_started > self.no_speech_timeout:
            await self.no_speech()

    def score_held(self):
        """Whose voice a held wake is, while the speaker is still talking."""
        if self.cube.hold and not self.cube.checks.spk_ok and self.cube.heard_speech and not self.cube.checks.spk_busy \
                and self.received - MIC_SETTLE >= self.spk_next * RATE:
            # Held: score the wake word and what the speaker has said so far, again a little later if
            # the first try was not plainly the owner.
            self.spk_next += SPEAKER_EARLY_S
            spawn(self.cube.checks.early_check("so far"))

    def read_so_far(self):
        """The next running transcript, when one is due."""
        if self.cube.heard_speech and (viewers or self.cube.barge or not self.cube.words_ok) and not self.cube.unmute_only \
                and not self.partial_busy and not self.cube.pauses.end_busy and not self.cube.pauses.name_busy \
                and time.monotonic() - self.last_partial > PARTIAL_EVERY:
            self.partial_busy = True
            self.last_partial = time.monotonic()
            so_far = np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]
            self.partial_len = len(so_far)
            spawn(self.partial(so_far, self.cube.qid))

    def check_unnamed(self):
        """A Mac listen its name has not cleared in time is read for it once (unnamed_check)."""
        if self.cube.ear and self.cube.by_word and not self.cube.words_ok and not self.cube.named and not self.cube.unmute_only \
                and not getattr(self, "unnamed_qid", None) == self.cube.qid \
                and time.monotonic() - self.cube.listen_started > UNNAMED_CLOSE_S:
            self.unnamed_qid = self.cube.qid
            spawn(self.unnamed_check(self.cube.qid, self.cube.vad))

    async def no_speech(self):
        """The speaker said nothing before the window ran out: the mic closes."""
        self.cube.vad = None
        await self.cube.send(type="stop_listening")
        audio = np.concatenate(self.cube.heard_audio)[MIC_SETTLE:]
        frames = audio[: len(audio) // 800 * 800].reshape(-1, 800) if len(audio) >= 800 else audio.reshape(1, -1)
        peak = 20 * np.log10(max(float(np.sqrt((frames ** 2).mean(axis=1)).max()), 1e-9))
        if peak > NO_SPEECH_RETRY_DB:
            # The detector can miss the speaker right after a reply, while the echo canceller
            # settles. If there was real sound, let speech recognition decide.
            log.info("wake with no speech detected, peak %.0f dBFS: transcribing anyway", peak)
            self.cube.t_end = time.monotonic()
            self.cube.taker.start_turn(audio)
            return
        if self.cube.barge:
            await self.cube.barges.release_barge(self.cube.barge, go_on("no speech heard"), "", self.cube.qid)
        await self.cube.send(type="idle")
        broadcast(type="idle", id=self.cube.qid)
        log.info("wake with no speech, peak %.0f dBFS", peak)
        if self.cube.followup and not self.cube.idle:
            convo.end("a window passed with nothing said")
        if self.cube.followup and self.cube.enroll_until:
            self.cube.enroll_until = 0.0
            log.info("voiceprint: no answer to the request for his voice")

    async def partial(self, audio: np.ndarray, qid: str):
        """A running transcript while the speaker is still talking: what clears a wake that has not
        been cleared yet (words_in), and what the popups are told."""
        try:
            text, scored = await asyncio.get_running_loop().run_in_executor(None, transcribe_scored, audio, False)
            if self.cube.qid == qid:
                self.partial_read = (len(audio), text, scored)   # end_check takes it when it holds all the speaker said
            if text and self.cube.vad is not None and self.cube.qid == qid:
                self.cube.last_said = (text, scored)
                if not self.cube.words_ok:
                    await self.cube.checks.words_in(text, scored)
                if self.cube.words_ok and not (self.cube.hold and not self.cube.checks.spk_ok) \
                        and (self.cube.checks.show_ok or self.cube.named or not (self.cube.followup or self.cube.idle)):
                    # Held: nothing shows until it is the speaker's. With no name and no wake (a follow-up
                    # window, always listening), nothing shows until the judge says it was said to Sunday.
                    broadcast(type="partial", id=qid, text=text)
                barge = self.cube.barge
                if barge and self.cube not in barge["devices"] and not barge["early"] and self.cube.words_ok:
                    await self.cube.barges.barge_volume(barge, text)
                if barge and not barge["early"] and bargein.EARLY_STOP.match(" ".join(text.split())):
                    # "Stop", "hold on", "never mind" stay instant: cut now, while the speaker is still
                    # talking, and let the whole transcript decide whether anything follows.
                    barge["early"] = text
                    log.info("barge-in: stopped at once on %r", text)
                    await self.cube.barges.silence(list(dict.fromkeys(barge["devices"] + [self.cube])), "stop", barge["tasks"])
        finally:
            self.partial_busy = False

    async def follow_up(self, me, reply: str):
        """Open a follow-up window after a reply: FOLLOWUP_WINDOW, or TALK_WINDOW mid-conversation; none
        after a goodbye. An uncleared Mac listen defers it until that listen closes."""
        if reply:
            last_spoke_to.update(device=self.cube.device, at=time.monotonic())   # always listening stays here
        if FOLLOWUP and reply and not getattr(me, "goodbye", False) and not (AUDIO_GATE and computer_playing()) \
                and not (self.cube.turns - {me}) \
                and (self.cube.vad is None or (self.cube.ear and self.cube.barge is not None and not self.cube.words_ok)):
            await self.cube.send(type="listen")   # the cube answers with "wake" once it has finished speaking
