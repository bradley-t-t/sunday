"""The voice mute. Read it as MuteService.muted: set_muted replaces the value."""

import time

from constants.voices.VoiceConfig import DATA, log, spawn
from services.devices.CubeRegistryService import cubes
from services.outputs.SpeechOutService import broadcast
from utils.files.FileUtility import read_json, write_json

# Voice mute: after the wake word only "unmute" is acted on. Kept on disk so a restart stays muted.
MUTE_FILE = DATA / "muted.json"
muted = bool(read_json(MUTE_FILE).get("muted"))


def set_muted(on: bool, by: str):
    """Mute or unmute by voice, endpoint, popup or button, and tell everyone."""
    global muted
    if on == muted:
        return
    muted = on
    try:
        write_json(MUTE_FILE, {"muted": on, "at": time.time(), "by": by})
    except OSError as e:
        log.warning("could not save the mute state: %s", e)
    log.info("%s by %s", "muted" if on else "unmuted", by)
    broadcast(type="mute", muted=on)
    for cube in list(cubes):
        spawn(cube.send(type="mute", muted=on))
        if on:
            cube.barges.cut_off("mute")
            if cube.vad is not None:
                cube.vad = None
                spawn(cube.send(type="stop_listening"))
            spawn(cube.send(type="stop_audio"))
