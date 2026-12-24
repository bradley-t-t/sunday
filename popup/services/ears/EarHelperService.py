"""The Mac's audio helper (EarAudioService.swift): its microphones read, and the speaker given sound, over its pipes."""
import json
import os
import struct
import subprocess
import sys
import threading
from pathlib import Path

from services.ears.EarLogService import log

HELPER = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).parent / "EarAudioService")


class Audio:
    def __init__(self, on_audio, on_event):
        self.proc = subprocess.Popen([HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.on_audio, self.on_event = on_audio, on_event
        self.wlock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        r = self.proc.stdout
        while True:
            head = r.read(5)
            if len(head) < 5:
                break
            n = struct.unpack("<I", head[1:])[0]
            body = b""
            while len(body) < n:
                chunk = r.read(n - len(body))
                if not chunk:
                    break
                body += chunk
            if head[0] == ord("A"):
                self.on_audio(body, False)
            elif head[0] == ord("R"):
                self.on_audio(body, True)
            elif head[0] == ord("E"):
                try:
                    self.on_event(json.loads(body))
                except ValueError:
                    pass
        log("audio helper ended, exiting for a restart")
        os._exit(1)

    def _send(self, kind: bytes, payload: bytes = b""):
        with self.wlock:
            try:
                self.proc.stdin.write(kind + struct.pack("<I", len(payload)) + payload)
            except OSError:
                pass

    def play(self, pcm: bytes):
        self._send(b"P", pcm)

    def finish(self):
        self._send(b"F")

    def stop(self):
        self._send(b"S")

    def volume(self, v: float):
        self._send(b"V", struct.pack("<f", v))
