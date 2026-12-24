"""Opening the mic to the brain: on a wake, a button or a follow-up, and with no brain to hear it yet."""
import asyncio
import base64
import time

from services.audio.CubeAudioService import chime, log
from services.tasks.BackgroundTaskService import spawn
from services.wakes.WakeWordService import probability

HOLD_WAKE_S = 10            # a wake heard while disconnected waits this long for the brain


class Listener:
    def __init__(self, cfg, state, speaker, ring, ducking, wakes, link):
        self.cfg = cfg
        self.state = state
        self.speaker = speaker
        self.ring = ring
        self.ducking = ducking
        self.wakes = wakes
        self.link = link
        self.chime_pending = False     # a doubtful wake's chime, waiting for speech
        self.followup_gen = 0            # bumped by a wake or a stop: a follow-up window still waiting is dropped
        self.verify_hold = False         # the brain checks the voice first: chime and ring wait for "speech"
        self.words_hold = False          # the brain checks for words first, the same way
        self.held_wake = False           # a wake waiting on that check
        self.duck_pending = False        # a held wake over its own speech: it turns down only once cleared

    def on_wake_word(self):
        # A clear "sunday" chimes at once. A doubtful one (a rattle, a word like it)
        # lights the ring and listens quietly; the chime waits until the brain hears speech.
        self.wakes.wake_prob = probability(self.wakes.wake_model)
        sure = self.wakes.wake_prob >= self.cfg["sure_wake"]
        log(f"wake word {self.wakes.wake_prob:.2f} at {self.wakes.wake_level:.0f} dBFS"
            + (" (chime and ring wait for words)" if self.words_hold
               else "" if sure else " (unsure, chime waits for speech)"))
        self.start_listening(chime_up=True, chime_now=sure, by_word=True)

    def on_stop_word(self, by="stop word"):
        log(by)
        self.followup_gen += 1
        self.speaker.stop(by)
        self.ducking.unduck(by)
        self.state.speaking = False
        self.ring.rest_led()
        if self.link.ws:
            # The brain keeps the speech log, so it needs to know where the speaker cut it off.
            asyncio.ensure_future(self.link.safe(self.link.ws.send_json(type="stopped", by=by)))

    def start_listening(self, chime_up=True, chime_now=True, by_word=False):
        if chime_up:
            # The speaker has asked something new: the follow-up window the last reply asked for is moot.
            self.followup_gen += 1
        if not self.link.ws:
            self.hold_wake(chime_up)
            return
        # The brain checks a wake for words (and voice) before any chime or light, so a cough gets
        # nothing; the button is always the owner.
        self.held_wake = chime_up and by_word and (self.verify_hold or self.words_hold)
        talking = self.state.speaking or self.speaker.busy()
        self.duck_pending = False
        if talking and self.held_wake:
            self.duck_pending = True
        elif talking:
            self.ducking.duck("listening over its own speech")
        else:
            self.speaker.stop("listening")
            self.state.speaking = False
        self.chime_pending = chime_up and (not chime_now or self.held_wake) and not self.state.voice_muted
        if chime_up and chime_now and not self.held_wake and not self.state.voice_muted:
            chime(self.speaker, True, over=talking)
        self.state.listening = True
        self.listen_since = time.monotonic()
        if not self.held_wake:
            self.ring.led("listening")
        # The wake's probability and level let the brain weigh it against the Mac's; the wake audio
        # and echo figures let it check whose voice it was.
        pcm, self.wakes.wake_pcm = (self.wakes.wake_pcm if by_word else b""), b""
        asyncio.ensure_future(self.link.safe(self.link.ws.send_json(
            type="wake", word=chime_up, sure=chime_up and chime_now,
            prob=round(self.wakes.wake_prob, 3) if chime_up else None,
            level=round(self.wakes.wake_level, 1) if chime_up else None,
            by="word" if by_word else "button" if chime_up else None,
            echo=self.wakes.wake_echo if by_word else None,
            preroll=base64.b64encode(pcm).decode() if pcm else None)))
        spawn(self.listen_watchdog(self.listen_since))

    def hold_wake(self, chime_up=True):
        """No brain to talk to: answer anyway, keep what is said, and hand it
        over if the connection comes back in time."""
        log("wake held: not connected")
        self.speaker.stop("listening")
        self.state.speaking = False
        if chime_up:
            chime(self.speaker, True)
        since = self.link.held_since = time.monotonic()
        self.link.held_audio = []
        self.state.listening = True
        self.ring.led("listening")
        if self.link.reconnect:
            self.link.reconnect.set()
        spawn(self.held_watchdog(since))

    async def held_watchdog(self, since):
        await asyncio.sleep(HOLD_WAKE_S)
        if self.link.held_since == since:
            log("held wake dropped: still not connected")
            self.link.held_since = None
            self.link.held_audio = []
            self.state.listening = False
            self.ring.led("off")

    async def release_held_wake(self):
        """Connected again with a wake waiting: open the mic on the brain and send
        what was said meanwhile, then let the stream carry on as normal."""
        if self.link.held_since is None:
            return
        log(f"held wake released after {time.monotonic() - self.link.held_since:.1f}s")
        self.link.held_since, self.link.releasing = None, True
        self.listen_since = time.monotonic()
        try:
            await self.link.ws.send_json(type="wake")
            while self.link.held_audio:
                await self.link.ws.send_bytes(self.link.held_audio.pop(0))
        finally:
            self.link.releasing = False
            self.link.held_audio = []
        spawn(self.listen_watchdog(self.listen_since))

    async def listen_watchdog(self, since):
        await asyncio.sleep(75)        # longer than the brain's own utterance limit
        if self.state.listening and self.listen_since == since:
            log("no answer from the server while listening, giving up")
            self.state.listening = False
            self.ring.rest_led()

    async def listen_after_reply(self):
        """The reply asked a question: keep the mic open once it has finished talking."""
        gen = self.followup_gen
        while self.speaker.busy() or self.state.speaking:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.15)
        if gen != self.followup_gen or self.state.listening:
            log("follow-up window dropped: he spoke over the reply or stopped it")
            return
        self.start_listening(chime_up=False)
