"""The cube's connection to the brain: kept up, watched, and what goes out over it."""
import asyncio
import os
import time

from services.audio.CubeAudioService import log
from services.links.WebSocketService import WebSocket
from services.rings.RingLightService import LIT
from services.tasks.BackgroundTaskService import spawn

LINK_SILENT_S = 15          # nothing at all from the brain this long (it pings every 5 s): reconnect


class BrainLink:
    def __init__(self, cfg, state, speaker, sound, ring):
        self.cfg = cfg
        self.state = state
        self.speaker = speaker
        self.sound = sound
        self.ring = ring
        self.ws = None
        self.held_since = None        # a wake heard with no connection, waiting for one
        self.held_audio = []
        self.releasing = False       # held audio is being sent: live audio waits behind it
        self.reconnect = None

    def forward(self, data: bytes, ear: bool = False):
        if not ear and (self.held_since is not None or self.releasing):
            if self.state.listening:
                self.held_audio.append(data)   # what the speaker says after a held wake, sent on reconnect
        elif self.ws and (self.state.ear_on if ear else self.state.listening):
            asyncio.ensure_future(self.safe(self.ws.send_bytes(data)))

    def ear_state(self, on: bool):
        """The open ear starts or stops: the brain reads the audio between as heard over its speech."""
        if self.ws and self.state.linked:
            asyncio.ensure_future(self.safe(self.ws.send_json(type="ear", on=on)))

    async def safe(self, coro):
        try:
            await coro
        except Exception as e:
            log("send failed:", repr(e))

    async def link_watch(self, ws):
        """A link that has gone quiet is given up at once, so the reconnect (and the
        brain's resend of what was cut off) happens in seconds, not when TCP gives up."""
        while True:
            await asyncio.sleep(1)
            silent = time.monotonic() - ws.last_rx
            if silent > LINK_SILENT_S:
                log(f"nothing from the brain for {silent:.0f}s, reconnecting")
                ws.abort()
                return

    async def connect_forever(self, messages, release_held_wake):
        delay = 1
        watch = None
        while True:
            try:
                self.ws = await WebSocket.connect(self.cfg["server"])
                watch = spawn(self.link_watch(self.ws))
                resume = {"boot": self.speaker.boot, "have": self.speaker.have} if self.speaker.boot else None
                await self.ws.send_json(type="hello", device=os.uname().nodename, hw_muted=self.state.muted, resume=resume)
                await self.ws.send_json(type="light", on=self.ring.led_state in LIT)
                await self.ws.send_json(type="playing", on=self.sound.on, tail_ms=round(self.sound.tail() * 1000))
                self.state.linked = True
                log("connected to", self.cfg["server"])
                delay = 1
                if self.held_since is not None:
                    await release_held_wake()
                else:
                    self.ring.rest_led()
                while True:
                    await messages.handle(await self.ws.recv())
            except (OSError, ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
                log("connection lost:", e)
            self.state.linked = False
            self.state.always = False
            if watch:
                watch.cancel()
                watch = None
            if self.ws:
                self.ws.close()
                dropped = self.speaker.drop_incomplete()
                messages.out_pending = bytearray()
                if dropped:
                    log(f"dropped {dropped:.1f}s of a sentence cut off by the link; the brain sends it again")
            self.ws = None
            if self.held_since is None:
                self.state.listening = False
                self.ring.led("off")
            # A held wake retries every half second rather than waiting out the backoff.
            self.reconnect = asyncio.Event()
            try:
                await asyncio.wait_for(self.reconnect.wait(), 0.5 if self.held_since is not None else delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 30)

    def report_light(self, on: bool):
        if self.ws:
            asyncio.ensure_future(self.safe(self.ws.send_json(type="light", on=on)))

    def report_sound(self, on: bool):
        """Its speaker started or stopped being heard in the room: the brain lets the Mac's
        wake word go by this, not by when the playback should have ended by its own clock."""
        if self.ws and self.state.linked:
            asyncio.ensure_future(self.safe(self.ws.send_json(
                type="playing", on=on, tail_ms=round(self.sound.tail() * 1000))))
