"""Files read and written whole: JSON, prompts kept beside the code, atomic writes."""

import json
import os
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
