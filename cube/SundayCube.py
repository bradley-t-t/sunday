#!/usr/bin/env python3
"""The cube side, deployed to /data/sunday by deploy/deploy-cube.sh. Mics and speaker reference come in
on one loopback stream (hw:0,4); speech plays out through hw:0,1."""

import asyncio
import os
import threading
from pathlib import Path

from services.audio.CubeAudioService import EchoCanceller, Sound, Speaker, chime, log
from services.audio.EchoMeterService import EchoMeter
from services.audio.MicService import Mic
from services.ducking.DuckingService import Ducking
from services.injections.SoundInjectionService import SoundInjection
from services.links.BrainLinkService import BrainLink
from services.listening.ListenerService import Listener
from services.messages.BrainMessageService import BrainMessages
from services.rings.RingLightService import RingLight
from services.settings.CubeSettingService import load_config, save_config
from services.states.CubeStateService import CubeState
from services.wakes.WakeWordService import WakeWords

TFLITE = Path("/usr/lib/python3.11/site-packages/pymicro_wakeword/lib/libtensorflowlite_c.so")
KEY_FIFO = "/tmp/sunday-keys"
MIC_GPIO = "/sys/class/gpio/gpio438/value"


class Cube:
    def __init__(self):
        self.cfg = load_config()
        self.speaker = Speaker()
        self.speaker.volume = self.cfg["volume"] / 100
        aec = EchoCanceller(self.cfg["echo_tail_ms"])
        self.state = CubeState()
        sound = Sound()             # its own speaker audible in the room, by the loopback
        echo = EchoMeter()
        self.injection = SoundInjection()
        self.wakes = WakeWords(self.cfg, self.state, self.speaker, sound, echo, self.injection, TFLITE)
        self.ring = RingLight(self.state, self.speaker)
        self.ducking = Ducking(self.cfg, self.state, self.speaker)
        self.link = BrainLink(self.cfg, self.state, self.speaker, sound, self.ring)
        self.listener = Listener(self.cfg, self.state, self.speaker, self.ring, self.ducking, self.wakes,
                                 self.injection, self.link)
        self.wakes.on_wake_word = self.listener.on_wake_word
        self.wakes.on_stop_word = self.listener.on_stop_word
        self.messages = BrainMessages(self.state, self.speaker, self.ring, self.ducking, self.listener, self.injection)
        self.mic = Mic(self.cfg, self.state, self.speaker, aec, sound, echo, self.wakes, self.injection, self.link)

    def on_key(self, key: str):
        log("key", key)
        if key in ("Home", "Tap"):
            if self.state.speaking or self.speaker.busy():
                self.listener.on_stop_word("stop button")
            else:
                self.listener.start_listening()
        elif key in ("Volup", "Voldown"):
            step = 10 if key == "Volup" else -10
            self.cfg["volume"] = max(10, min(100, self.cfg["volume"] + step))
            self.speaker.volume = self.cfg["volume"] / 100
            save_config(self.cfg)
            chime(self.speaker, key == "Volup")
        elif key == "Mute":
            if self.state.voice_muted and not self.state.muted:
                # Muted by voice: the button is the way back.
                asyncio.ensure_future(self.link.safe(self.link.ws.send_json(type="unmute", by="button")))
                self.state.voice_muted = False
                self.ring.rest_led()
            else:
                self.set_muted(not self.state.muted)

    def set_muted(self, muted: bool):
        self.state.muted = muted
        try:
            Path(MIC_GPIO).write_text("0" if muted else "1")
        except OSError:
            pass
        if muted:
            self.state.listening = False
            self.link.held_since = None
            self.link.held_audio = []
        self.ring.rest_led()
        # Muted by the button, the cube hears nothing, so the Mac answers instead.
        if self.link.ws:
            asyncio.ensure_future(self.link.safe(self.link.ws.send_json(type="hw_mute", muted=muted)))

    async def keys(self):
        if not os.path.exists(KEY_FIFO):
            os.mkfifo(KEY_FIFO)
        while True:
            line = await asyncio.to_thread(lambda: open(KEY_FIFO).readline())
            if line.strip():
                self.on_key(line.split()[0])

    async def run(self):
        self.mic.loop = self.wakes.loop = asyncio.get_running_loop()
        self.ring.led_listener = self.link.report_light
        self.set_muted(False)
        threading.Thread(target=self.mic.mic_thread, daemon=True).start()
        await asyncio.gather(self.link.connect_forever(self.messages, self.listener.release_held_wake),
                             self.keys(), self.ducking.duck_watchdog(),
                             self.injection.inject(self.wakes, self.listener))


if __name__ == "__main__":
    asyncio.run(Cube().run())
