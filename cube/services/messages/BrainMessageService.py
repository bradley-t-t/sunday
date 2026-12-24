"""What the brain tells the cube, and what the cube does about each message."""
import asyncio
import json
import re

from services.audio.CubeAudioService import chime, log
from services.tasks.BackgroundTaskService import spawn

TRIGGER_WORDS = re.compile(r"\b(sunday|stop)\b")


class BrainMessages:
    def __init__(self, state, speaker, ring, ducking, listener, injection):
        self.state = state
        self.speaker = speaker
        self.ring = ring
        self.ducking = ducking
        self.listener = listener
        self.injection = injection
        self.out_pending = bytearray()
        self.cur_seq = -1                # the brain's sentence its audio belongs to now

    async def handle(self, msg):
        if isinstance(msg, bytes):
            pcm = self.out_pending + msg
            even = len(pcm) - len(pcm) % 2
            self.speaker.play(bytes(pcm[:even]), final=False, seq=self.cur_seq)
            self.out_pending = bytearray(pcm[even:])
            return
        m = json.loads(msg)
        t = m.get("type")
        told = self.TOLD.get(t) if isinstance(t, str) else None
        if told:
            told(self, m)

    def told_speech(self, m):
        # Words confirmed: a waiting or held wake chimes and lights now, or just lights for the
        # answer if the speaker already finished.
        if self.listener.chime_pending and self.state.listening and not self.state.voice_muted:
            chime(self.speaker, True, over=self.state.speaking or self.speaker.busy())
        self.listener.chime_pending = False
        if self.listener.held_wake:
            self.listener.held_wake = False
            log("speech: words, " + ("held for the voice check" if self.listener.verify_hold else "not a sound"))
            if not (self.state.speaking or self.speaker.busy()):
                self.ring.led("listening" if self.state.listening else "thinking")
        if self.listener.duck_pending:
            self.listener.duck_pending = False
            if self.state.speaking or self.speaker.busy():
                self.ducking.duck("listening over its own speech")

    def told_always(self, m):
        if bool(m.get("on")) != self.state.always:
            log("always listening " + ("on: the ear stays open while quiet" if m.get("on") else "off"))
        self.state.always = bool(m.get("on"))

    def told_verify(self, m):
        if bool(m.get("hold")) != self.listener.verify_hold:
            log("wakes wait for the voice check" if m.get("hold") else "wakes chime at once")
        self.listener.verify_hold = bool(m.get("hold"))
        if bool(m.get("words")) != self.listener.words_hold:
            log("wakes wait for words: no chime, ring or turning down for a sound" if m.get("words")
                else "wakes no longer wait for words")
        self.listener.words_hold = bool(m.get("words"))

    def told_standdown(self, m):
        # The Mac already has this one: drop it without a sound and put the ring back.
        log("stood down:", m.get("why", ""))
        self.listener.chime_pending = False
        self.listener.held_wake = False
        self.listener.duck_pending = False
        self.state.listening = False
        self.ducking.unduck("stood down")
        if not (self.state.speaking or self.speaker.busy()):
            self.ring.rest_led()

    def told_stop_listening(self, m):
        self.listener.chime_pending = False
        self.state.listening = False
        self.injection.injected.clear()
        if not self.listener.held_wake:
            self.ring.led("speaking" if (self.state.speaking or self.speaker.busy()) else "thinking")
            spawn(self.ring.thinking_watchdog())

    def told_idle(self, m):
        self.listener.held_wake = False
        self.listener.duck_pending = False
        self.ring.rest_led_if_idle()

    def told_sentence(self, m):
        words = m.get("text", "").lower()
        self.speaker.tag = bool(TRIGGER_WORDS.search(words))
        self.cur_seq = m.get("seq", -1)
        if m.get("boot") and m["boot"] != self.speaker.boot:
            self.speaker.new_boot(m["boot"])
        self.speaker.start_clause()

    def told_clause_end(self, m):
        self.speaker.end_clause(m.get("seq"))

    def told_sentence_end(self, m):
        self.speaker.end_clause(m.get("seq"), sentence=True)

    def told_speak_start(self, m):
        if not self.state.speaking:
            self.speaker.begin()
        self.state.speaking = True
        self.ring.led("speaking")

    def told_speak_end(self, m):
        self.speaker.flush()
        spawn(self.finish_speaking())

    def told_stop_audio(self, m):
        self.listener.followup_gen += 1
        self.speaker.stop("server" + self.injection.since_injection())
        self.ducking.unduck("stopped")
        self.state.speaking = False

    def told_duck(self, m):
        if m.get("on"):
            self.ducking.duck(m.get("why") or "he is talking to another device")
        else:
            self.ducking.unduck("the brain says it carries on" + self.injection.since_injection())

    def told_mute(self, m):
        self.state.voice_muted = bool(m.get("muted"))
        log("voice mute", "on" if self.state.voice_muted else "off")
        self.ring.rest_led_if_idle()

    def told_computer_audio(self, m):
        if bool(m.get("playing")) != self.state.computer_playing:
            log("computer audio", "playing" if m.get("playing") else "quiet")
        self.state.computer_playing = bool(m.get("playing"))

    def told_listen(self, m):
        spawn(self.listener.listen_after_reply())

    def told_error(self, m):
        log("server error:", m.get("text"))
        self.ring.rest_led()
        self.state.listening = False

    # What the brain can tell it, by message type.
    TOLD = {
        "speech": told_speech,
        "always": told_always,
        "verify": told_verify,
        "standdown": told_standdown,
        "stop_listening": told_stop_listening,
        "idle": told_idle,
        "sentence": told_sentence,
        "clause_end": told_clause_end,
        "sentence_end": told_sentence_end,
        "speak_start": told_speak_start,
        "speak_end": told_speak_end,
        "stop_audio": told_stop_audio,
        "duck": told_duck,
        "mute": told_mute,
        "computer_audio": told_computer_audio,
        "listen": told_listen,
        "error": told_error,
    }

    async def finish_speaking(self):
        while self.speaker.busy():
            await asyncio.sleep(0.05)
        self.state.speaking = False
        if not self.state.listening:
            self.ring.rest_led()
