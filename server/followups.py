#!/usr/bin/env python3
"""What took longer than its question could wait, kept for the Sunday app on the iPhone.

A late answer (a lookup that came back after its question was answered, a phone question
the phone stopped waiting for, a job's result) is said in the house, and it is also kept
here, so the app follows up with it wherever he is. The app asks the car gateway for
anything newer than what it has (/car/followups, held open until one lands), adds it to its
thread, and says it or shows a notification. Apple's own push isn't used: the app is signed
by a personal team, and Apple gives personal teams no push.

followups.json, in the voice server's data folder, is {"items": [{"n", "at", "asked",
"text", "from", "brief"}]}, the last KEEP of them. "brief" is what the app's notification says:
the answer summed up in two sentences at most (voice_server.phone_note). n only grows (milliseconds since 1970 at the
least), so a phone that has seen n has seen everything before it. "from" is "phone" for an
answer to a question asked on the phone, which the app says aloud when it is listening,
since he is talking to the phone.

    followups.py add "<question>" "<answer>" [phone]   keep one, as the server does
    followups.py list [after]                          what the phone would be sent
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

KEEP = 200
_lock = threading.Lock()


def _file(data=None) -> Path:
    return Path(data or os.environ.get("VOICE_DATA") or Path.home() / "voice-assistant" / "data") / "followups.json"


def items(data=None) -> list:
    try:
        got = json.loads(_file(data).read_text())
    except (OSError, ValueError):
        return []
    return got.get("items", []) if isinstance(got, dict) else []


def since(after: int = 0, data=None) -> list:
    return [i for i in items(data) if int(i.get("n", 0)) > after]


def add(asked: str, text: str, source: str = "", at: float | None = None, data=None, brief: str = "") -> dict:
    """Keep one for the phone. Returns what was kept, or {} for no text."""
    text = " ".join((text or "").split())
    if not text:
        return {}
    path = _file(data)
    with _lock:
        got = items(data)
        n = max(int(got[-1]["n"]) + 1 if got else 0, int(time.time() * 1000))
        item = {"n": n, "at": at or time.time(), "asked": " ".join((asked or "").split())[:300],
                "text": text[:3000], "from": source, "brief": " ".join((brief or "").split())[:400]}
        got.append(item)
        tmp = path.with_name("." + path.name + ".tmp")
        tmp.write_text(json.dumps({"items": got[-KEEP:]}))
        tmp.replace(path)
    return item


def main(argv: list) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "add" and len(argv) >= 4:
        item = add(argv[2], argv[3], argv[4] if len(argv) > 4 else "")
        print(json.dumps(item))
        return 0 if item else 1
    if cmd == "list":
        print(json.dumps(since(int(argv[2]) if len(argv) > 2 else 0), indent=1))
        return 0
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
