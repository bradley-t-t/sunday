"""Helpers shared across the server: JSON files written whole, clock text, settings from the
environment."""

import json
import os
import time
from pathlib import Path


def read_json(path, default=None):
    """The JSON at path, or default ({} when not given) when it is missing, unreadable or of
    another type than default."""
    if default is None:
        default = {}
    try:
        value = json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        return default
    return value if isinstance(value, type(default)) else default


def write_json(path, data, **dump):
    """Write path whole: into a temporary beside it, then moved over it."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, **dump))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def clock(t: float | None = None) -> str:
    """"3:05 PM" for an epoch time, now when None."""
    return time.strftime("%-I:%M %p", time.localtime(t))


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def env_flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, "1" if default else "0") == "1"


def machine_env(name: str) -> str:
    """One value from ~/.claude/machine.env (KEY=value lines, as the routines source it), or ""."""
    try:
        lines = (Path.home() / ".claude" / "machine.env").read_text().splitlines()
    except OSError:
        return ""
    for line in lines:
        key, sep, value = line.strip().removeprefix("export ").strip().partition("=")
        if sep and key.strip() == name:
            return value.strip().strip("'\"")
    return ""
