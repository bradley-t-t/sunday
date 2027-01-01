"""An ElevenLabs agent as the talk brain, over its conversation WebSocket, and the agent's own setup."""

import asyncio
import base64
import contextlib
import hashlib
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from constants.servers.ServerConstants import HAIKU
from services.modes.TalkBrainService import (
    BRAIN_RATE, FIRST_SOUND, IN_RATE, NEXT_SOUND, TALK_IDLE, TOOLS, Unavailable, _Brain, _Up)
from utils.files.FileUtility import read_json, write_json

EL_API = "https://api.elevenlabs.io"
EL_LLM = HAIKU
EL_TTS_MODEL = "eleven_flash_v2"
EL_DONE_QUIET = 0.9          # after its words are in, this long with no audio is the end of its answer


class Eleven(_Brain):
    """An ElevenLabs agent over its conversation WebSocket, given the speaker's words as text."""

    name = "elevenlabs"
    label = "elevenlabs agent"
    hold = 300.0

    def __init__(self, key: str, data: Path, voice_id: str, log, gain: float = 1.0):
        super().__init__(log, gain)
        self.key = key
        self.file = data / "talk_elevenlabs.json"
        self.voice_id = voice_id
        self.rate = BRAIN_RATE

    def unavailable(self) -> str:
        return "no ElevenLabs key" if not self.key else super().unavailable()

    def _http(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(EL_API + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"xi-api-key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode(errors="replace")
            raise Unavailable(f"{method} {path.split('?')[0]}: http {e.code} {detail}"[:300]) from None
        except (OSError, ValueError) as e:
            raise Unavailable(f"{method} {path.split('?')[0]}: {e}"[:200]) from None

    def _agent(self) -> str:
        """The agent's id, made or brought up to date when the tools or the setup changed."""
        kept = read_json(self.file)
        tools = [{"type": "client", "name": t["name"], "description": t["description"],
                  "expects_response": True, "response_timeout_secs": 60, "parameters": t["parameters"]}
                 for t in TOOLS]
        config = {
            "agent": {"first_message": "", "language": "en",
                      "prompt": {"prompt": "You are a voice assistant. Your instructions arrive when the conversation starts.",
                                 "llm": EL_LLM}},
            "tts": {"voice_id": self.voice_id, "model_id": EL_TTS_MODEL, "agent_output_audio_format": f"pcm_{BRAIN_RATE}"},
            "asr": {"user_input_audio_format": f"pcm_{IN_RATE}"},
            "turn": {"turn_timeout": 30},
            "conversation": {"max_duration_seconds": int(TALK_IDLE * 10)},
        }
        sig = hashlib.sha1(json.dumps([tools, config], sort_keys=True).encode()).hexdigest()
        if kept.get("agent_id") and kept.get("sig") == sig:
            return kept["agent_id"]
        ids = dict(kept.get("tool_ids") or {})
        for t in tools:
            if ids.get(t["name"]) and kept.get("sig") == sig:
                continue
            if ids.get(t["name"]):
                self._http("PATCH", f"/v1/convai/tools/{ids[t['name']]}", {"tool_config": t})
            else:
                ids[t["name"]] = self._http("POST", "/v1/convai/tools", {"tool_config": t})["id"]
        config["agent"]["prompt"]["tool_ids"] = [ids[t["name"]] for t in tools]
        body = {"name": "Sunday", "conversation_config": config,
                "platform_settings": {"overrides": {"conversation_config_override": {
                    "agent": {"prompt": {"prompt": True}, "first_message": True}}}}}
        if kept.get("agent_id"):
            self._http("PATCH", f"/v1/convai/agents/{kept['agent_id']}", body)
            agent = kept["agent_id"]
        else:
            agent = self._http("POST", "/v1/convai/agents/create", body)["agent_id"]
        write_json(self.file, {"agent_id": agent, "tool_ids": ids, "sig": sig, "at": time.time()})
        self.log.info("elevenlabs agent: %s is ready", agent)
        return agent

    async def connect(self, prompt: str):
        if self.is_open():
            return
        import websockets
        if not self.key:
            raise Unavailable("no ElevenLabs key")
        agent = await asyncio.to_thread(self._agent)
        signed = (await asyncio.to_thread(self._http, "GET",
                                          f"/v1/convai/conversation/get-signed-url?agent_id={agent}"))["signed_url"]
        try:
            self.ws = await websockets.connect(signed, max_size=None, open_timeout=10, ping_interval=20)
            await self.ws.send(json.dumps({"type": "conversation_initiation_client_data",
                                           "conversation_config_override": {"agent": {"prompt": {"prompt": prompt},
                                                                                      "first_message": ""}}}))
            async with asyncio.timeout(10):
                while True:
                    meta = json.loads(await self.ws.recv())
                    if meta.get("type") == "conversation_initiation_metadata":
                        fmt = (meta.get("conversation_initiation_metadata_event") or {}).get("agent_output_audio_format", "")
                        if fmt.startswith("pcm_") and fmt[4:].isdigit():
                            self.rate = int(fmt[4:])
                        break
        except Exception as e:
            # Refused at the door (an unpaid plan gets "The AI agent you are trying to reach is
            # not available."): held off like any refusal.
            ws, self.ws = self.ws, None
            if ws is not None:
                with contextlib.suppress(Exception):
                    await ws.close()
            reason = getattr(getattr(e, "rcvd", None), "reason", "") or str(e)
            raise Unavailable(f"refused the conversation: {reason}"[:300]) from None
        self._listen()
        self.log.info("elevenlabs agent: connected (audio at %d Hz)", self.rate)

    async def _event(self, ws, msg):
        ev = json.loads(msg)
        if ev.get("type") == "ping":
            p = ev.get("ping_event") or {}
            await ws.send(json.dumps({"type": "pong", "event_id": p.get("event_id")}))
            return None
        return ev

    async def check(self) -> str:
        if not self.key:
            return "no ElevenLabs key"
        try:
            await asyncio.to_thread(self._agent)
            self.recheck, self.failed_until = False, 0.0
            return ""
        except Unavailable as e:
            self._fail(str(e), 60)
            return self.why

    async def note(self, text: str):
        if self.is_open():
            try:
                await self.ws.send(json.dumps({"type": "contextual_update", "text": f"Said meanwhile, not by him: {text}"}))
            except Exception:
                self.log.info("%s: a note was not sent", self.label, exc_info=True)

    async def turn(self, *, audio: bytes | None, text: str, instructions: str, run_tool, wait_played):
        """As Grok.turn, from the speaker's words as text."""
        async with self.lock:
            await self._ready(20, instructions)
            live = instructions.split("The live picture", 1)[-1]
            await self.ws.send(json.dumps({"type": "contextual_update", "text": "The live picture" + live}))
            await self.ws.send(json.dumps({"type": "user_message", "text": text}))
            up, began, first, worded, tools_out = _Up(self.rate, self.gain), False, True, False, 0
            while True:
                wait = FIRST_SOUND if first else (EL_DONE_QUIET if began and worded and not tools_out else NEXT_SOUND)
                try:
                    ev = await asyncio.wait_for(self.events.get(), wait)
                except asyncio.TimeoutError:
                    if first:
                        self._fail(f"nothing back in {FIRST_SOUND:g} s", 60)
                        raise Unavailable(self.why) from None
                    if began:
                        for piece in up.end():
                            yield piece
                    return
                kind = ev.get("type", "")
                if kind == "_closed":
                    if first:
                        raise Unavailable("the link closed before an answer")
                    break
                if kind == "audio":
                    pcm = up(base64.b64decode((ev.get("audio_event") or {}).get("audio_base_64") or ""))
                    if pcm:
                        if not began:
                            began, first = True, False
                            yield ("start",)
                        yield ("audio", pcm)
                elif kind == "agent_response":
                    words = (ev.get("agent_response_event") or {}).get("agent_response") or ""
                    if words:
                        if not began:
                            began, first = True, False
                            yield ("start",)
                        worded = True
                        yield ("text", words)
                elif kind == "client_tool_call":
                    call = ev.get("client_tool_call") or {}
                    first = False
                    if began:
                        for piece in up.end():
                            yield piece
                        began, worded, up = False, False, _Up(self.rate, self.gain)
                    yield ("tool", call.get("tool_name", ""), call.get("parameters") or {})
                    tools_out += 1
                    try:
                        out = await run_tool(call.get("tool_name", ""), call.get("parameters") or {})
                        err = False
                    except Exception as e:
                        self.log.exception("%s: tool %s failed", self.label, call.get("tool_name", ""))
                        out, err = f"failed: {e}"[:300], True
                    tools_out -= 1
                    if call.get("expects_response", True):
                        await wait_played()
                        await self.ws.send(json.dumps({"type": "client_tool_result", "tool_call_id": call.get("tool_call_id"),
                                                       "result": str(out), "is_error": err}))
                elif kind == "interruption":
                    break
            if began:
                for piece in up.end():
                    yield piece
