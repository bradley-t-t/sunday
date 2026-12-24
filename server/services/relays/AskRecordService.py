"""The record of each question put to a chat, one file each: asked, answered, taken. Read and written under one lock."""
import contextlib
import fcntl
import hashlib
import re
from pathlib import Path

from utils.files.FileUtility import read_json, write_json

HERE = Path(__file__).resolve().parents[2]  # the top of server/
REPLIES = HERE / "data" / "replies"


def ask_key(sid: str, question: str) -> str:
    said = " ".join(re.sub(r"[^a-z0-9]+", " ", question.lower()).split())
    return hashlib.sha1(f"{sid}|{said}".encode()).hexdigest()[:16]


@contextlib.contextmanager
def asks_locked():
    REPLIES.mkdir(parents=True, exist_ok=True)
    with open(REPLIES / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def ask_file(key: str) -> Path:
    return REPLIES / f"ask-{key}.json"


def state(key: str) -> dict:
    return read_json(ask_file(key))


def save(key: str, st: dict):
    write_json(ask_file(key), st)
