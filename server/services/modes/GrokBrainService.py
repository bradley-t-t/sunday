"""Grok as the talk brain: xAI's speech-to-speech model over its realtime WebSocket, and the ephemeral token
that opens it (TalkModeService.py grok-token)."""

import asyncio
import base64
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from constants.servers.ServerConstants import WITH_CREDENTIAL
from services.modes.TalkBrainService import (
    BRAIN_RATE, FIRST_SOUND, IN_RATE, NEXT_SOUND, OUT_RATE, TOOLS, Unavailable, _Brain, _Up)

GROK_URL = "wss://api.x.ai/v1/realtime"
GROK_MODEL = "grok-voice-latest"
GROK_VOICE = "eve"
GROK_REASONING = "none"      # Claude does the thinking; this one talks


class _GrokTurn:
    """Where one turn with Grok has got to."""

    def __init__(self):
        self.item, self.played = None, 0    # the message being spoken, and how much of it was handed over
        self.answering, self.first = False, True

    def stretch(self, gain: float):
        """A new stretch of speech: no tool calls yet, and nothing said."""
        self.calls, self.up, self.began = [], _Up(gain=gain), False


class Grok(_Brain):
    """xAI's speech-to-speech model over its realtime WebSocket, push-to-talk."""

    name = label = "grok"

    def __init__(self, token_cmd: list, log, gain: float = 1.0):
        super().__init__(log, gain)
        self.token_cmd = token_cmd
        self.token = ""
        self.token_until = 0.0

    async def _token(self) -> str:
        if self.token and time.time() < self.token_until - 120:
            return self.token
        proc = await asyncio.create_subprocess_exec(*self.token_cmd, stdout=subprocess.PIPE,
                                                    stderr=subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), 60)
        except asyncio.TimeoutError:
            proc.kill()
            raise Unavailable("the xAI token took over a minute") from None
        if proc.returncode != 0:
            # 400 characters: xAI puts the reason ("credits") past the first 160.
            raise Unavailable("no xAI token: " + (err.decode(errors="replace").strip().splitlines() or ["?"])[-1][:400])
        got = json.loads(out)
        self.token, self.token_until = got["value"], float(got["expires_at"])
        return self.token

    def _account_check(self):
        self.token = ""
        return self._token()

    async def connect(self):
        async with self.linking:
            if self.is_open():
                return
            import websockets
            token = await self._token()
            try:
                self.ws = await websockets.connect(f"{GROK_URL}?model={GROK_MODEL}",
                                                   additional_headers={"Authorization": f"Bearer {token}"},
                                                   max_size=None, open_timeout=10, ping_interval=20)
            except Exception as e:
                self.token = ""         # a refused token is not tried again
                raise Unavailable(f"couldn't connect: {type(e).__name__}: {e}"[:200]) from None
            self._listen()
            await self._send({"type": "session.update", "session": {
                "voice": GROK_VOICE,
                "turn_detection": {"type": None},
                "reasoning": {"effort": GROK_REASONING},
                "tools": [{"type": "function", **t} for t in TOOLS],
                "audio": {"input": {"format": {"type": "audio/pcm", "rate": IN_RATE}},
                          "output": {"format": {"type": "audio/pcm", "rate": BRAIN_RATE}}},
            }})
            self.log.info("grok: connected (%s, voice %s)", GROK_MODEL, GROK_VOICE)

    async def _event(self, ws, msg):
        return None if isinstance(msg, bytes) else json.loads(msg)

    async def _send(self, event: dict):
        await self.ws.send(json.dumps(event))

    async def check(self) -> str:
        """Whether it can be had now: "" or why not. Used on a switch to it."""
        try:
            async with asyncio.timeout(20):
                await self.connect()
            self.recheck, self.failed_until = False, 0.0
            return ""
        except (Unavailable, TimeoutError) as e:
            self._fail(str(e) or "no answer in 20 s", 30)
            return self.why

    async def note(self, text: str):
        """Something it should know (a job's end said in Sunday's own voice), with no answer asked for."""
        if not self.is_open():
            return
        try:
            await self._send({"type": "conversation.item.create", "item": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": f"(Said meanwhile, not by him: {text})"}]}})
        except Exception:
            self.log.info("%s: a note was not sent", self.label, exc_info=True)

    async def turn(self, *, audio: bytes | None, text: str, instructions: str, run_tool, wait_played):
        """Yields ("start",), ("audio", pcm48), ("text", delta), ("tool", name, args), ("end",) per stretch,
        running tools through run_tool. Unavailable before the first yield means nothing was answered."""
        async with self.lock:
            await self._ready(15)
            await self._ask(audio, text, instructions)
            t = _GrokTurn()
            try:
                while True:
                    t.stretch(self.gain)
                    while True:
                        ev = await self._next_event(t)
                        kind = ev.get("type", "")
                        if kind == "error":
                            self._error(t, ev)
                            continue
                        if kind == "response.done":
                            break
                        for piece in self._pieces(t, kind, ev):
                            yield piece
                    if t.began:
                        for piece in t.up.end():
                            yield piece
                    if not t.calls:
                        return
                    t.first = False
                    for c in t.calls:
                        try:
                            c["_args"] = json.loads(c.get("arguments") or "{}")
                        except ValueError:
                            c["_args"] = {}
                        yield ("tool", c.get("name", ""), c["_args"])
                    await self._answer_calls(t.calls, run_tool, wait_played)
                    t.item = None
            except BaseException:
                # Cut off (the speaker talked over it, or asked something newer): what it was saying stops
                # there, and the record of it ends where the speaker did.
                if self.is_open():
                    asyncio.get_running_loop().create_task(self._cut(t.item, t.played))
                raise
            finally:
                self.last_used = time.time()

    async def _ask(self, audio: bytes | None, text: str, instructions: str):
        """Sends what the speaker said, as audio when there is any, and asks for one answer."""
        await self._send({"type": "session.update", "session": {"instructions": instructions}})
        if audio:
            for i in range(0, len(audio), IN_RATE * 2):
                await self._send({"type": "input_audio_buffer.append",
                                  "audio": base64.b64encode(audio[i:i + IN_RATE * 2]).decode()})
            await self._send({"type": "input_audio_buffer.commit"})
        else:
            await self._send({"type": "conversation.item.create", "item": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
        await self._send({"type": "response.create"})

    async def _next_event(self, t) -> dict:
        """The next event of turn `t`, or the error that nothing came or the link closed."""
        try:
            ev = await asyncio.wait_for(self.events.get(), FIRST_SOUND if t.first else NEXT_SOUND)
        except asyncio.TimeoutError:
            if t.first:
                self._fail(f"nothing back in {FIRST_SOUND:g} s", 20)
                raise Unavailable(self.why) from None
            raise RuntimeError(f"grok: no answer in {NEXT_SOUND:g} s after a tool") from None
        if ev.get("type", "") == "_closed":
            if t.first:
                raise Unavailable("the link closed before an answer")
            raise RuntimeError("grok: the link closed mid-answer")
        return ev

    def _error(self, t, ev):
        """An error event: raised before an answer began, only logged after."""
        err = (ev.get("error") or {}).get("message") or json.dumps(ev)[:200]
        if t.first and not t.answering:
            self._fail(f"refused: {err}"[:200], 30)
            raise Unavailable(self.why)
        self.log.warning("grok: error mid-answer: %s", err[:200])

    def _pieces(self, t, kind: str, ev):
        """What one event adds to the answer, marked on `t` as each piece is taken: turn() can be
        cut off between two pieces, and t.played has to count only what was handed over."""
        if kind == "response.created":
            t.answering = True
        elif kind == "response.output_item.added":
            it = ev.get("item") or {}
            if it.get("type") == "message":
                t.item, t.played = it.get("id"), 0
        elif kind in ("response.output_audio.delta", "response.audio.delta"):
            yield from self._audio_pieces(t, ev)
        elif kind in ("response.output_audio_transcript.delta", "response.audio_transcript.delta"):
            yield from self._text_pieces(t, ev)
        elif kind == "response.function_call_arguments.done":
            t.calls.append(ev)

    def _audio_pieces(self, t, ev):
        pcm = t.up(base64.b64decode(ev.get("delta") or ""))
        if pcm:
            if not t.began:
                t.began, t.first = True, False
                yield ("start",)
            t.played += len(pcm)
            yield ("audio", pcm)

    def _text_pieces(self, t, ev):
        if ev.get("delta"):
            if not t.began:
                t.began, t.first = True, False
                yield ("start",)
            yield ("text", ev["delta"])

    async def _answer_calls(self, calls: list, run_tool, wait_played):
        """Runs its tool calls, sends back what they gave and asks it to go on."""
        outs = await asyncio.gather(*(run_tool(c.get("name", ""), c["_args"]) for c in calls))
        for c, out in zip(calls, outs):
            await self._send({"type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": c.get("call_id"), "output": str(out)}})
        # Its next words wait for the last ones to finish playing (xAI's advice), or
        # the two would talk over each other.
        await wait_played()
        await self._send({"type": "response.create"})

    async def _cut(self, item, played: int):
        with contextlib.suppress(Exception):
            await self._send({"type": "response.cancel"})
            if item:
                await self._send({"type": "conversation.item.truncate", "item_id": item, "content_index": 0,
                                  "audio_end_ms": int(played / (OUT_RATE * 2) * 1000)})


def grok_token() -> int:
    key = os.environ.get("XAI_API_KEY", "").strip()
    if not key and WITH_CREDENTIAL.exists() and not os.environ.get("TALK_TOKEN_VAULT_TRIED"):
        # The vault puts the key into a child's environment and nowhere else.
        env = dict(os.environ, TALK_TOKEN_VAULT_TRIED="1")
        return subprocess.run([str(WITH_CREDENTIAL), "xai-api-key=XAI_API_KEY", "--", sys.executable,
                               str(Path(__file__).resolve().with_name("TalkModeService.py")), "grok-token"], env=env, timeout=90).returncode
    if not key:
        print("no xAI key (XAI_API_KEY or the vault's xai-api-key)", file=sys.stderr)
        return 2
    req = urllib.request.Request("https://api.x.ai/v1/realtime/client_secrets", method="POST",
                                 data=json.dumps({"expires_after": {"seconds": 3600}}).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            got = json.loads(r.read())
    except urllib.error.HTTPError as e:
        print(f"xAI refused the token: http {e.code} {e.read()[:600].decode(errors='replace')}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"xAI couldn't be reached: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"value": got["value"], "expires_at": got["expires_at"]}))
    return 0
