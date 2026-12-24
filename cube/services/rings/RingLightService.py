"""The ring light, driven through the factory's LED service."""
import asyncio
import subprocess

LED_DIR = "/usr/share/thirdreality/animation/"
# The flag is tr_ledring's "return to idle when done": off holds the animation
# for as long as the state lasts, on plays it once and goes dark.
LED = {
    "listening": ("active-waking.animation", False),
    "thinking": ("active-thinking.animation", False),
    "speaking": ("active-talking.animation", False),
    "idle": ("active-ending.animation", True),
    "muted": ("mics-off_on.animation", True),
    "off": ("none.animation", True),
}
LIT = ("listening", "thinking", "speaking")


class RingLight:
    def __init__(self, state, speaker):
        self.state = state
        self.speaker = speaker
        self.led_state = None
        self.led_listener = None       # told whether the ring is lit, so the brain can pass it on

    def led(self, state: str):
        if state == self.led_state:
            return
        self.led_state = state
        if self.led_listener:
            self.led_listener(state in LIT)
        name, to_idle = LED[state]
        subprocess.Popen(
            ["dbus-send", "--system", "--type=signal", "/com/3r/EventBus", "com._3reality.EventBus.LedShow",
             f"boolean:{'true' if to_idle else 'false'}", f"array:string:{LED_DIR}{name}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def rest_led(self):
        self.led("muted" if (self.state.muted or self.state.voice_muted) else "idle")

    def rest_led_if_idle(self):
        if not (self.state.listening or self.state.speaking or self.speaker.busy()):
            self.rest_led()

    async def thinking_watchdog(self):
        """Never leave the ring on "thinking" if the server goes quiet."""
        await asyncio.sleep(180)
        if self.led_state == "thinking" and not (self.state.listening or self.state.speaking or self.speaker.busy()):
            self.rest_led()
