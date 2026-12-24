"""A minimal websocket client for the cube, whose Python has no websocket library."""
import asyncio
import base64
import json
import os
import struct
import time

import numpy as np


class WebSocket:
    def __init__(self, reader, writer):
        self.r, self.w = reader, writer
        self.last_rx = time.monotonic()   # anything at all from the brain, pings included

    @classmethod
    async def connect(cls, url: str):
        assert url.startswith("ws://")
        hostport, _, path = url[5:].partition("/")
        host, _, port = hostport.partition(":")
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port or 80)), 10)
        key = base64.b64encode(os.urandom(16)).decode()
        writer.write(
            f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        await writer.drain()
        status = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        if b" 101 " not in status.split(b"\r\n", 1)[0]:
            raise ConnectionError(status[:80])
        return cls(reader, writer)

    async def _send(self, opcode: int, payload: bytes):
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        body = (np.frombuffer(payload, np.uint8) ^ np.resize(np.frombuffer(mask, np.uint8), n)).tobytes() if n else b""
        self.w.write(head + mask + body)
        await self.w.drain()

    async def send_json(self, **msg):
        await self._send(0x1, json.dumps(msg).encode())

    async def send_bytes(self, data: bytes):
        await self._send(0x2, data)

    async def recv(self):
        """Return str or bytes for a data message; answers pings itself."""
        buf, kind = b"", None
        while True:
            b1, b2 = await self.r.readexactly(2)
            fin, op, n = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.r.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.r.readexactly(8))[0]
            payload = await self.r.readexactly(n)
            self.last_rx = time.monotonic()
            if op == 0x9:
                await self._send(0xA, payload)
                continue
            if op == 0x8:
                raise ConnectionError("closed by server")
            if op in (0x1, 0x2):
                kind = op
            buf += payload
            if fin:
                return buf.decode() if kind == 0x1 else buf

    def close(self):
        self.w.close()

    def abort(self):
        self.w.transport.abort()
