"""Settings from the environment and from ~/.claude/config/machine.env."""

import os
from pathlib import Path


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def env_flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, "1" if default else "0") == "1"


def machine_env(name: str) -> str:
    """One value from ~/.claude/config/machine.env (KEY=value lines, as the routines source it), or ""."""
    try:
        lines = (Path.home() / ".claude" / "config" / "machine.env").read_text().splitlines()
    except OSError:
        return ""
    for line in lines:
        key, sep, value = line.strip().removeprefix("export ").strip().partition("=")
        if sep and key.strip() == name:
            return value.strip().strip("'\"")
    return ""
