"""Helpers the car gateway's modules share. phone/ deploys to ~/sunday-phone as a directory of its own,
so it shares nothing with server/."""
import datetime
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path.home()
HERE = Path(__file__).resolve().parents[2]
CT = ZoneInfo("America/Chicago")
STATE = Path(os.environ.get("SUNDAY_CAR_STATE", str(HERE / "state")))   # server/services/pictures/LivePictureService.py reads it too
BRIEFING_FILE = STATE / "briefing.json"       # BriefingService.py's arm, play and words
TRUCK_STATUS = STATE / "truck-status.json"     # TruckService.py's last successful status read
TRUCK_EVENTS = STATE / "truck-events.json"     # the commands TruckService.py sent, and how each went
LOG = HERE / "car-gateway.log"
VOICE = "http://127.0.0.1:8794"
VOICE_DATA = HOME / "voice-assistant" / "data"
TRUCK = [sys.executable, str(HERE / "services" / "trucks" / "TruckService.py")]   # it finds its own venv, and its
# own login unless the caller already holds one in its environment, which saves it a vault read per command

REMOTE_START_S = 15 * 60    # a confirmed Ram remote start runs this long, then shuts off unless driven
DRIVE_RECENT_S = 5 * 60     # a briefing play (Driving Focus) this recent means the truck is still being driven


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


def clock(t, tz=None) -> str:
    """Epoch seconds as "3:05 PM", in tz (local time when None)."""
    return datetime.datetime.fromtimestamp(t, tz).strftime("%-I:%M %p")


def ask_truck(action, timeout, env=None):
    """TruckService.py's JSON answer to one action, or None when it gave none in time."""
    try:
        p = subprocess.run(TRUCK + [action], capture_output=True, text=True, timeout=timeout, env=env)
        if p.stderr.strip():
            log("TruckService.py %s: %s" % (action, p.stderr.strip()))
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


def voice_request(path, q=None, *, timeout, key=None):
    """The body (bytes) of the voice server's answer to path, asked with the fields in q. key goes
    in X-Sunday-Key, even when empty; None sends no such header. Raises as urlopen does."""
    req = urllib.request.Request(VOICE + path + ("?" + urllib.parse.urlencode(q) if q is not None else ""),
                                 headers={} if key is None else {"X-Sunday-Key": key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def voice_json(path, q=None, *, timeout, key=None):
    """voice_request's answer read as JSON, {} when it is empty. Raises ValueError when it isn't JSON."""
    return json.loads(voice_request(path, q, timeout=timeout, key=key).decode() or "{}")


def voice_words(pcm, *, timeout, key):
    """The words in a clip (16 kHz mono s16le), from the voice server's recognizer. It takes sound only over
    a websocket. Raises OSError when it can't be reached or refuses, ValueError when it can't use the clip."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect
    try:
        with connect(VOICE.replace("http", "ws", 1) + "/dictate", additional_headers={"X-Sunday-Key": key},
                     open_timeout=10) as ws:
            ws.send(pcm)
            answer = json.loads(ws.recv(timeout=timeout))
    except WebSocketException as e:
        raise ConnectionError(type(e).__name__) from e
    if "text" not in answer:
        raise ValueError(answer.get("error"))
    return answer["text"]
