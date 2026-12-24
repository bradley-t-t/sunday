"""The cube's settings: its defaults, and config.json over them, which the volume buttons write to."""
import json

from services.audio.CubeAudioService import HOME, log

CONFIG = HOME / "config.json"
DEFAULTS = {
    "server": "ws://sunday.local:8794",  # config.json holds the real one (deploy/deploy-cube.sh)
    "volume": 70,
    "wake_word": "sunday",
    "echo_tail_ms": 160,
    "mic_gain_db": 18,          # the PDM gain control does nothing; this is the real gain
    "wake_cutoff": 0.75,
    "speaking_wake_cutoff": 0.85,  # its own voice leaks through the canceller; ask for more
    # While one of the owner's computers is playing sound (the server says so), speech from it
    # can sound enough like "sunday" to wake it; ask for more.
    "playing_wake_cutoff": 0.85,
    "sure_wake": 0.95,             # at or above this a wake chimes at once
    "duck_volume": 0.35,           # how loud it keeps talking while the speaker talks over it
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG.read_text()))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log("config not read, defaults used:", repr(e))
    return cfg


def save_config(cfg: dict):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2))
    tmp.replace(CONFIG)
