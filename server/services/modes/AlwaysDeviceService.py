"""Always listening: whether it is on, and the one device that does it."""

import asyncio
import time

from constants.voices.VoiceConfig import DATA, log
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import cubes
from services.modes import TalkModeService as talk
from services.outputs.SpeechOutService import broadcast, he_is_away
from utils.environments.EnvironmentUtility import env_float

# Always listening: one device (always_device) keeps its mic open like a follow-up window.
# Never two at once, so nothing is answered twice.
listen_always = talk.Always(DATA / "always_listen.json", log)
ALWAYS_STICKY = env_float("VOICE_ALWAYS_STICKY", 600)
ALWAYS_AT_MAC = env_float("VOICE_ALWAYS_AT_MAC", 900)   # used this recently: the speaker is at it
last_spoke_to = {"device": "", "at": 0.0}
always_state = {"dev": None}


def always_device():
    """The device listening all the time, or None: where the speaker was last (spoken to within
    ALWAYS_STICKY, or used within ALWAYS_AT_MAC), else a home cube; never a cube while away."""
    if not listen_always.on or mute.muted:
        return None
    live = [c for c in cubes if c.is_open() and c.successor is None and not c.hw_muted]
    away = he_is_away()
    now = time.time()
    signs = []
    spoke_ago = time.monotonic() - last_spoke_to["at"]
    if spoke_ago < ALWAYS_STICKY:
        signs += [(now - spoke_ago, c) for c in live if c.device == last_spoke_to["device"]]
    signs += [(c.used_at, c) for c in live if c.ear and now - c.used_at < ALWAYS_AT_MAC]
    for _, c in sorted(signs, key=lambda x: -x[0]):
        if c.ear or not away:
            return c
    home_cubes = [c for c in live if not c.ear]
    return home_cubes[0] if home_cubes and not away else None


async def always_upkeep():
    """Tell each device whether it is the one listening all the time, whenever that changes."""
    while True:
        try:
            want = always_device()
            if want is not always_state["dev"]:
                log.info("always listening: %s", want.device if want else "nobody (" + (
                    "off" if not listen_always.on else "muted" if mute.muted else "no device he is at") + ")")
                always_state["dev"] = want
            for c in list(cubes):
                on = c is want
                if c.always_sent != on and c.is_open():
                    c.always_sent = on
                    await c.send(type="always", on=on)
        except Exception:
            log.exception("always listening upkeep")
        await asyncio.sleep(2)


def set_always(on: bool, by: str) -> bool:
    changed = listen_always.set(on, by)
    if changed:
        broadcast(type="always", on=listen_always.on)
    return changed


def always_status() -> dict:
    dev = always_state["dev"]
    return {"on": listen_always.on, "device": dev.device if dev else None}
