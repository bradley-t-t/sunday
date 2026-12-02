"""ElevenLabs, Sunday's optional cloud voice: each clause streamed and handed on as it arrives,
resampled to the cube's rate. A clause that can't start in time is handed back to the caller,
which says it in Kokoro; failures in a row put ElevenLabs aside for a while.

The key is taken out of the environment at import, so no process started afterwards inherits it.
"""

import asyncio
import json
import logging
import os
import ssl
import time
from pathlib import Path

import numpy as np
import soxr

from util import env_float, env_int, env_str, read_json, write_json

log = logging.getLogger("voice")

KEY = os.environ.pop("ELEVENLABS_API_KEY", "").strip()
VOICE_ID = env_str("ELEVENLABS_VOICE_ID", "56bWURjYFHyYyVf490Dp")
VOICE_NAME = env_str("ELEVENLABS_VOICE_NAME", "Emma")
MODEL = env_str("ELEVENLABS_MODEL", "eleven_flash_v2_5")
RATE = env_int("ELEVENLABS_RATE", 24000)            # asks for pcm_<rate>
HOST = env_str("ELEVENLABS_HOST", "api.elevenlabs.io")
# A slow start is waited out, and a slow, busy or dropped one tried again, before a clause goes to
# Kokoro: another voice mid-reply is worse than a short wait.
FIRST_AUDIO = env_float("ELEVENLABS_FIRST_AUDIO", 5)   # past this, the clause is tried again
TRIES = env_int("ELEVENLABS_TRIES", 2)                  # tries before Kokoro says it
STALL = env_float("ELEVENLABS_STALL", 3)
FAILS = env_int("ELEVENLABS_FAILS", 3)                  # failures in a row before backing off
BACKOFF = env_float("ELEVENLABS_BACKOFF", 300)
QUOTA_BACKOFF = env_float("ELEVENLABS_QUOTA_BACKOFF", 3600)
# Each voice comes out at its own level; this brings it to Kokoro's, so a reply that mixes the two is even.
GAIN = env_float("ELEVENLABS_GAIN", 1.0)


class ElevenFail(Exception):
    pass


class ElevenLabs:
    """The cloud voice, and whether it is on (kept in mode_file). Audio comes out as s16le at
    out_rate; on_change(on) is called when the mode is switched."""

    def __init__(self, mode_file, out_rate: int, on_change=None):
        self.mode_file, self.out_rate, self.on_change = Path(mode_file), out_rate, on_change
        self.on = bool(read_json(self.mode_file).get("elevenlabs"))
        self.failures = 0
        self.backoff_until = 0.0
        self.fallbacks = 0
        self.streamed = 0
        self.last_fallback = None
        self.quota = None
        self._ssl = None

    def set(self, on: bool, by: str) -> bool:
        """Switch the mode; True when it changed."""
        self.failures, self.backoff_until = 0, 0.0   # asked for by name: try it again at once
        if on == self.on:
            return False
        self.on = on
        try:
            write_json(self.mode_file, {"elevenlabs": on, "at": time.time(), "by": by})
        except OSError as e:
            log.warning("could not save the voice mode: %s", e)
        log.info("voice mode %s by %s", "elevenlabs" if on else "local", by)
        if self.on_change is not None:
            self.on_change(on)
        return True

    def unavailable(self) -> str:
        if not self.on:
            return "off"
        if not KEY:
            return "no api key"
        if time.time() < self.backoff_until:
            return f"backing off for {int(self.backoff_until - time.time())} s"
        return ""

    def failed(self, why: str):
        self.failures += 1
        if why.startswith("quota") or "payment_issue" in why:
            self.backoff_until = time.time() + QUOTA_BACKOFF
        elif self.failures >= FAILS:
            self.backoff_until = time.time() + BACKOFF
        if self.backoff_until > time.time():
            log.warning("elevenlabs: %d failures in a row (%s); Kokoro only for %d s",
                        self.failures, why, int(self.backoff_until - time.time()))

    def fell_back(self, why: str, text: str):
        self.fallbacks += 1
        self.last_fallback = {"at": time.time(), "reason": why}
        log.info("tts fallback to kokoro (%s): %s", why, text[:80])

    def status(self) -> dict:
        return {"elevenlabs": self.on, "speaking_with": "kokoro" if self.unavailable() else "elevenlabs",
                "key": bool(KEY), "voice": VOICE_NAME, "voice_id": VOICE_ID, "model": MODEL,
                "failures_in_a_row": self.failures,
                "backoff_until": self.backoff_until if self.backoff_until > time.time() else None,
                "streamed": self.streamed, "fallbacks": self.fallbacks,
                "last_fallback": self.last_fallback, "quota": self.quota}

    @staticmethod
    def again(why: str, attempt: int) -> bool:
        """Whether a clause that didn't start is tried once more in the same voice: it was slow,
        busy (too many at once) or the connection dropped. A refusal (quota, no such voice) is not."""
        return attempt + 1 < TRIES and why.startswith(
            ("no audio within", "connection", "empty response", "http 429", "http 5"))

    async def clause(self, text: str, before: str = "", after: str = ""):
        """stream(), with a start that failed for a reason worth it (again) tried once more.
        ElevenFail when the clause can't be had; its .started says whether any audio was yielded."""
        for attempt in range(max(1, TRIES)):
            started = False
            try:
                async for pcm in self.stream(text, before, after):
                    started = True
                    yield pcm
                self.failures = 0
                self.streamed += 1
                return
            except ElevenFail as e:
                why = str(e)
                if not started and self.again(why, attempt):
                    log.info("elevenlabs try %d didn't start (%s); trying again: %s", attempt + 1, why, text[:80])
                    await asyncio.sleep(0.3 * (attempt + 1))
                    continue
                self.failed(why)
                e.started = started
                raise

    # ---- a minimal HTTP/1.1 client, so a clause starts playing on the first bytes

    async def _open(self, method: str, path: str, body: bytes = b""):
        if self._ssl is None:
            self._ssl = ssl.create_default_context()
        reader, writer = await asyncio.open_connection(HOST, 443, ssl=self._ssl, server_hostname=HOST)
        head = (f"{method} {path} HTTP/1.1\r\nHost: {HOST}\r\nxi-api-key: {KEY}\r\n"
                f"Accept: */*\r\nConnection: close\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n\r\n")
        writer.write(head.encode() + body)
        await writer.drain()
        status = int((await reader.readline()).split()[1])
        headers = {}
        while (line := await reader.readline()) not in (b"\r\n", b"\n", b""):
            k, _, v = line.decode("latin-1").partition(":")
            headers[k.strip().lower()] = v.strip()
        return status, self._body(reader, headers), writer

    async def _body(self, reader, headers):
        read = lambda n: asyncio.wait_for(reader.read(n), STALL)   # noqa: E731
        if "chunked" in headers.get("transfer-encoding", ""):
            while True:
                size = int((await asyncio.wait_for(reader.readline(), STALL)).split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    return
                while size > 0:
                    data = await read(min(size, 8192))
                    if not data:
                        raise ElevenFail("connection closed mid-clause")
                    size -= len(data)
                    yield data
                await asyncio.wait_for(reader.readline(), STALL)
        else:
            left = int(headers.get("content-length", "-1"))
            while left != 0:
                data = await read(8192 if left < 0 else min(left, 8192))
                if not data:
                    return
                left -= len(data)
                yield data

    @staticmethod
    def _reason(status: int, raw: bytes) -> str:
        try:
            detail = json.loads(raw).get("detail", {})
        except ValueError:
            detail = {}
        code = detail.get("status", "") if isinstance(detail, dict) else ""
        if code == "quota_exceeded" or "quota" in str(detail).lower():
            return "quota exceeded"
        return f"http {status}" + (f" {code}" if code else "")

    async def stream(self, text: str, before: str = "", after: str = ""):
        """Yield s16le audio for one clause as it arrives. ElevenFail before the first chunk means
        nothing was played and Kokoro can take the clause whole. before and after are the words
        around the clause, so it is read as part of its sentence: a clause made alone ends as if
        the sentence did, falling and trailing off at every comma."""
        body = {"text": text, "model_id": MODEL}
        if before:
            body["previous_text"] = before
        if after:
            body["next_text"] = after
        body = json.dumps(body).encode()
        path = f"/v1/text-to-speech/{VOICE_ID}/stream?output_format=pcm_{RATE}"
        writer = None
        try:
            try:
                async with asyncio.timeout(FIRST_AUDIO):
                    status, chunks, writer = await self._open("POST", path, body)
                    if status != 200:
                        raw = b""
                        async for c in chunks:
                            raw += c
                            if len(raw) > 4000:
                                break
                        raise ElevenFail(self._reason(status, raw))
                    first = await anext(chunks, b"")
                    if not first:
                        raise ElevenFail("empty response")
            except TimeoutError:
                raise ElevenFail(f"no audio within {FIRST_AUDIO:g} s") from None
            except (OSError, ValueError, IndexError) as e:
                raise ElevenFail(f"connection: {type(e).__name__}: {e}"[:160]) from None
            resampler = soxr.ResampleStream(RATE, self.out_rate, 1, dtype="float32")
            to_pcm = lambda out: (np.clip(out, -1, 1) * 32767).astype("<i2").tobytes()   # noqa: E731
            # The first 0.2 s is gathered before anything is sent, so the cube never runs dry
            # waiting on the second chunk; after that every chunk goes out as it lands.
            carry, raw, pending, flowing = b"", first, b"", False
            while raw:
                raw = carry + raw
                cut = len(raw) // 2 * 2
                raw, carry = raw[:cut], raw[cut:]
                out = resampler.resample_chunk(np.frombuffer(raw, dtype="<i2").astype(np.float32) * (GAIN / 32768))
                pending += to_pcm(out)
                if pending and (flowing or len(pending) >= self.out_rate * 2 // 5):
                    yield pending
                    pending, flowing = b"", True
                try:
                    raw = await anext(chunks, b"")
                except TimeoutError:
                    raise ElevenFail("stalled mid-clause") from None
                except OSError as e:
                    raise ElevenFail(f"connection lost mid-clause: {e}"[:160]) from None
            pending += to_pcm(resampler.resample_chunk(np.zeros(0, dtype=np.float32), last=True))
            if pending:
                yield pending
        finally:
            if writer is not None:
                writer.close()

    async def warm(self):
        """A library voice unused for a while can take seconds to start, which would hand the
        first clause to Kokoro. One word, unplayed, wakes it."""
        if self.unavailable():
            return
        t = time.monotonic()
        try:
            async with asyncio.timeout(8):
                status, chunks, writer = await self._open(
                    "POST", f"/v1/text-to-speech/{VOICE_ID}/stream?output_format=pcm_{RATE}",
                    json.dumps({"text": "Hi.", "model_id": MODEL}).encode())
                try:
                    raw = b"".join([c async for c in chunks])
                finally:
                    writer.close()
            if status == 200:
                log.info("elevenlabs warm in %d ms", (time.monotonic() - t) * 1000)
            else:
                log.info("elevenlabs warm-up failed: %s", self._reason(status, raw))
        except Exception as e:
            log.info("elevenlabs warm-up failed: %s", e or type(e).__name__)

    async def refresh_quota(self):
        """What is left this month, for /health: read at start and every half hour."""
        while True:
            if KEY:
                writer = None
                try:
                    async with asyncio.timeout(10):
                        status, chunks, writer = await self._open("GET", "/v1/user/subscription")
                        raw = b"".join([c async for c in chunks])
                    if status == 200:
                        s = json.loads(raw)
                        used, limit = s.get("character_count", 0), s.get("character_limit", 0)
                        self.quota = {"tier": s.get("tier"), "used": used, "limit": limit,
                                      "left": max(limit - used, 0), "resets": s.get("next_character_count_reset_unix")}
                    else:
                        log.info("elevenlabs subscription read: http %d", status)
                except Exception as e:
                    log.info("elevenlabs subscription read failed: %s", type(e).__name__)
                finally:
                    if writer is not None:
                        writer.close()
            await asyncio.sleep(1800)
