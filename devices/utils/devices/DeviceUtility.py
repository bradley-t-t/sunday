"""Shared paths, JSON files and the log for the device manager."""

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The house's devices, kept beside the owner's profile and never in the repo (.agents/Devices.md).
REGISTRY = Path(os.environ.get("SUNDAY_DEVICES_REGISTRY") or Path.home() / ".config" / "owner" / "devices.json")
STATE = Path(os.environ.get("SUNDAY_DEVICES_STATE", ROOT / "state"))
LOG = ROOT / "devices.log"


class DeviceError(Exception):
    """A device that can't do what was asked, with the sentence that says why."""


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path: Path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2))
    tmp.replace(path)


def log(message: str) -> None:
    try:
        with LOG.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {message}\n")
    except OSError:
        pass


def last_json(text: str) -> dict | None:
    """The last line of text that is a JSON object."""
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None
