"""The gateway's log and its JSON files."""
import json
import os
import threading
import time
from pathlib import Path

from constants.cars.CarConfig import LOG


def log(text):
    try:
        with open(LOG, "a") as f:
            f.write("%s  %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), text))
    except OSError:
        pass


def read_json(path, default=None):
    """The JSON in path, or default ({} when not given) when it is missing, unreadable, or not
    the same kind of value as default."""
    default = {} if default is None else default
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_json(path, data, indent=None):
    """data written to path whole: into a temporary file beside it, then moved over path. Raises OSError."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("%s.%d.%d.tmp" % (path.name, os.getpid(), threading.get_ident()))     # one per writer, or two mix in it
    tmp.write_text(json.dumps(data, indent=indent))
    tmp.replace(path)
