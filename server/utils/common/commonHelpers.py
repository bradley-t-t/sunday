"""Helpers shared across the server: files written whole, clock text, sentences, settings
from the environment."""

import json
import os
import re
import time
from pathlib import Path

HAIKU_DATED = "claude-haiku-4-5-20251001"
HAIKU = "claude-haiku-4-5"
SONNET = "claude-sonnet-5-5"
TURN_FRESH = 1800          # a turn file older than this belongs to no question still being answered
VOICE_PORT_DEFAULT = 8794
WITH_CREDENTIAL = Path.home() / "bin" / "with-credential.py"
LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"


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


def prompt_text(name: str) -> str:
    """A prompt kept in its own file beside the code, without the newline that ends the file."""
    return (Path(__file__).resolve().parents[2] / "constants" / "prompts" / name).read_text(encoding="utf-8").removesuffix("\n")


def write_text_atomic(path, text, *, fsync=False, parents=False, encoding=None):
    """Write path whole: into a temporary beside it, then moved over it. fsync puts it on the disk
    before the move; parents makes the folders above it."""
    path = Path(path)
    if parents:
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding=encoding) as f:
            f.write(text)
            if fsync:
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path, data, *, fsync=False, parents=False, encoding=None, **dump):
    """write_text_atomic of data as JSON; dump goes to json.dumps."""
    write_text_atomic(path, json.dumps(data, **dump), fsync=fsync, parents=parents, encoding=encoding)


def clock(t: float | None = None) -> str:
    """"3:05 PM" for an epoch time, now when None."""
    return time.strftime("%-I:%M %p", time.localtime(t))


def sentences(text) -> list:
    """Its sentences, each on one line; [] for None."""
    return [s for s in re.split(r"(?<=[.!?])\s+", " ".join((text or "").split())) if s.strip()]


def cli_pairs(argv, strict=()) -> list:
    """argv taken two at a time, as (flag, value). A last one without a value is dropped, unless it
    is one of the flags in strict: then IndexError."""
    argv = list(argv)
    if len(argv) % 2 and argv[-1] in strict:
        raise IndexError("list index out of range")
    return list(zip(argv[::2], argv[1::2]))


def ssh_argv(host, *remote, batch=True, connect_timeout=8, alive=None, options=()) -> list:
    """The command that runs remote on host. alive is ServerAliveInterval in seconds; options are
    further -o settings, after the rest."""
    settings = ["BatchMode=yes"] if batch else []
    settings.append(f"ConnectTimeout={connect_timeout}")
    if alive is not None:
        settings.append(f"ServerAliveInterval={alive}")
    argv = ["ssh"]
    for setting in (*settings, *options):
        argv += ["-o", setting]
    return [*argv, host, *remote]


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
