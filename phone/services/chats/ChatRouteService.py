"""The chats' routes of the gateway: each function answers one request through the gateway's handler."""
import json
import subprocess

from services.chats import LocalChatService as chats
from services.voices.PhoneVoiceService import phone_key
from services.files.CarFileService import log
from services.voices.PhoneVoiceService import voice_json, voice_words
from utils.clips.DictationClipUtility import CLIP_RATE, clip_pcm

CLIP_MAX = 600_000      # bytes in one dictated clip ...
CLIP_MAX_S = 15         # ... and its seconds, the voice server's own limit
DICTATE_WAIT_S = 25     # the desktop gives up on a call after 30


def post(handler, path, body):
    """What a device asks of the chats in a request's body."""
    key = str(body.get("key") or "")       # the private chats', never logged or kept
    try:
        if path == "/chat/list":
            return handler.send_json(chats.list_chats(key))
        if path == "/chat/vault":
            return handler.send_json({"ok": chats.make_vault(body)})
        if path == "/chat/open":
            return handler.send_json(chats.open_chat(str(body.get("id") or ""), key))
        if path == "/chat/delete":
            return handler.send_json(chats.delete(str(body.get("id") or ""), key))
        if path == "/chat/wake":
            return handler.send_json({"ok": True, "reply": chats.send({k: body.get(k) for k in ("model", "private")}, "wake")})
        if path == "/chat/file":
            found = chats.read_file(str(body.get("id") or ""), str(body.get("file") or ""), key)
            if found is None:
                return handler.send(404, b"no such file\n")
            return handler.send(200, found, "application/octet-stream")
        if path == "/chat/stop":
            chats.stop(str(body.get("reply") or ""))
            return handler.send_json({"ok": True})
        if path == "/chat/dictating":
            return handler.send_json(voice_json("/dictating", {"s": body.get("s")}, timeout=10, key=phone_key()))
        if path == "/chat/push":
            return handler.send_json(chats.push(body))
        if path == "/chat/finish":
            return handler.send_json({"ok": True}) if chats.finish(body) else handler.send(404, b"no such chat\n")
        if path == "/chat/import":
            return handler.send_json(chats.take(body))
        if not str(body.get("text") or "").strip():
            return handler.send(400, b"no text\n")
        if path == "/chat/begin":
            return handler.send_json(chats.begin(body))
        return handler.send_json({"ok": True, "reply": chats.send(body)})
    except chats.Busy:
        return handler.send(409, b"being answered\n")
    except chats.Locked:
        return handler.send(423, b"locked\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        log("%s failed: %s" % (path, type(e).__name__))
        return handler.send(502, b"sunday failed\n")


def dictate(handler, clip):
    """A dictated clip's words. Neither the sound nor the words are logged or kept."""
    if len(clip) > CLIP_MAX:
        return handler.send(413, b"too long\n")
    try:
        pcm = clip_pcm(clip)
    except ValueError:
        return handler.send(400, b"not 16 kHz mono 16-bit WAV\n")
    if len(pcm) > CLIP_MAX_S * CLIP_RATE * 2:
        return handler.send(413, b"too long\n")
    try:
        text = voice_words(pcm, timeout=DICTATE_WAIT_S, key=phone_key())
    except (OSError, ValueError) as e:
        log("/chat/dictate failed: %s" % type(e).__name__)
        return handler.send(502, b"sunday failed\n")
    handler.send_json({"text": text})


def listed(handler):
    """Every chat, for a device's list."""
    try:
        return handler.send_json(chats.list_chats())
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log("the chats not read: %s" % e)
        return handler.send(502, b"sunday failed\n")


def events(handler, reply, after):
    """One reply as server-sent events, each numbered so a phone can come back for the rest."""
    try:
        after = max(0, int(after or 0))
    except ValueError:
        after = 0
    lines = chats.follow(reply, after)
    if lines is None:
        return handler.send(404, b"no such reply\n")
    handler.start_events()
    try:
        for item in lines:
            chunk = ": ping\n\n" if item is None else "id: %d\ndata: %s\n\n" % (item[0], json.dumps(item[1]))
            handler.wfile.write(chunk.encode())
            handler.wfile.flush()
    except OSError:
        pass
