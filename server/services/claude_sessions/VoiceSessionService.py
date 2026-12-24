"""The long-lived Claude Code sessions that answer, and the questions they are on."""

import asyncio
import contextlib
import itertools
import json
import os
import time
from pathlib import Path

from constants.profiles import OwnerConfig as owner_config
from constants.voices.VoiceConfig import DATA, HERE, log, MODEL, PORT, SESSION_IDLE, spawn, THREADS, VOICE_THINKING
from services.actions.TurnFileService import gate_settings, write_turn
from utils.conversations import HistoryUtility as history
from services.speakers.WhoseVoiceService import stamped, turns_since
from services.memories.VoiceNotesService import fold_notes, notes

_thread_names = itertools.count()
DEVICES = Path.home() / "sunday-devices"
INTERRUPT_WAIT = 5.0     # seconds an interrupted turn has to send its result


def device_tools() -> list:
    """The house's TVs and computers as MCP tools (devices/DeviceMCPServer.py), once deployed."""
    server = DEVICES / "DeviceMCPServer.py"
    python = DEVICES / "venv" / "bin" / "python"
    if not server.exists() or not python.exists():
        return []
    return ["--mcp-config", json.dumps({"mcpServers": {"devices": {"command": str(python), "args": [str(server)]}}})]


class Claude:
    """One long-lived Claude Code process in stream-json mode, with tools and the action gate.
    Kept alive so the first token comes quickly; its own session is the short-term memory."""

    folds = True     # this session's turns feed the long-term notes

    def __init__(self):
        self.proc = None
        self.lock = asyncio.Lock()
        self.last_used = 0.0
        self.owner = None
        self.unread = 0    # messages written whose result line has not been read
        self.read_by = 0.0    # when an interrupted turn's result is given up on, by the event loop's clock
        self.name = f"t{next(_thread_names)}"   # SUNDAY_THREAD: which turn file is this session's

    def system_prompt(self) -> str:
        prompt = owner_config.render((HERE / "constants" / "prompts" / "system_prompt.txt").read_text())
        if HERE != Path.home() / "voice-assistant":
            # A copy running from somewhere else (a test beside the live one) uses its own tools.
            prompt = prompt.replace("~/voice-assistant/", f"{HERE}/")
        remembered = notes.text()
        if remembered:
            prompt += ("\n\nWhat you remember from earlier conversations. History only: it says who and what "
                       "matters to him, never what is true now; check any fact at its source before you say "
                       f"it:\n{remembered}")
        return prompt

    async def start(self):
        self.proc = await asyncio.create_subprocess_exec(
            "claude", "-p",
            "--input-format", "stream-json", "--output-format", "stream-json",
            "--include-partial-messages", "--verbose",
            "--model", MODEL, "--setting-sources", "",
            "--permission-mode", "bypassPermissions",
            "--settings", gate_settings(),
            *device_tools(),
            "--append-system-prompt", self.system_prompt(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            cwd=Path.home(), limit=1 << 24,
            env={**os.environ, "SUNDAY_THREAD": self.name, "VOICE_DATA": str(DATA), "VOICE_PORT": str(PORT),
                 "MAX_THINKING_TOKENS": VOICE_THINKING},
        )
        self.unread = 0
        self.last_used = time.monotonic()
        log.info("claude session started")

    async def ensure(self):
        if not self.proc or self.proc.returncode is not None:
            await self.start()

    async def keep_warm(self):
        """Retire an idle session in the background and start the next one at once,
        so a question never waits on a cold start or on the memory fold."""
        while True:
            await asyncio.sleep(60)
            if self.lock.locked():
                continue
            idle = time.monotonic() - self.last_used
            dead = not self.proc or self.proc.returncode is not None
            if dead or idle > SESSION_IDLE:
                async with self.lock:
                    old, self.proc = self.proc, None
                    if old and old.returncode is None:
                        old.stdin.close()
                        try:
                            await asyncio.wait_for(old.wait(), 10)
                        except asyncio.TimeoutError:
                            old.kill()
                    if self.folds:
                        await fold_notes()
                    await self.start()

    async def ask(self, text: str, owner: str | None = None):
        """Yields ("text"|"tool"|"tool_use"|"tool_result"|"block_end"|"message_end", value). Abandoning it
        interrupts the rest safely; `owner` is the question whose work its tools report."""
        async with self.lock:
            await self._read_unread()
            await self.ensure()
            self.owner = owner
            write_turn(self.name, owner)
            msg = {"type": "user", "message": {"role": "user", "content": stamped(text)}}
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.unread += 1
            try:
                await self.proc.stdin.drain()
                while True:
                    line = await self.proc.stdout.readline()
                    if not line:
                        raise RuntimeError("claude session ended")
                    m = json.loads(line)
                    if m.get("type") == "stream_event":
                        ev = m["event"]
                        if ev.get("type") == "content_block_delta" and ev["delta"].get("type") == "text_delta":
                            yield "text", ev["delta"]["text"]
                        elif ev.get("type") == "content_block_stop":
                            yield "block_end", None
                        elif ev.get("type") == "content_block_start" and ev["content_block"].get("type") == "tool_use":
                            yield "tool", ev["content_block"].get("name", "")
                        elif ev.get("type") == "message_delta" and ev.get("delta", {}).get("stop_reason"):
                            yield "message_end", ev["delta"]["stop_reason"]
                    elif m.get("type") == "assistant":
                        # The whole message once written: what each tool was actually asked to do.
                        for block in (m.get("message") or {}).get("content") or []:
                            if isinstance(block, dict) and block.get("type") == "tool_use":
                                yield "tool_use", block
                    elif m.get("type") == "user":
                        for block in (m.get("message") or {}).get("content") or []:
                            if isinstance(block, dict) and block.get("type") == "tool_result":
                                yield "tool_result", block
                    elif m.get("type") == "result":
                        self.unread -= 1
                        if m.get("is_error"):
                            raise RuntimeError(str(m.get("result"))[:300])
                        return
            finally:
                self.owner = None
                self.last_used = time.monotonic()
                if self.unread and self.proc and self.proc.returncode is None:
                    self._interrupt()
                    spawn(self.drain())

    def _interrupt(self):
        req = {"type": "control_request", "request_id": f"int-{time.time_ns()}",
               "request": {"subtype": "interrupt"}}
        self.proc.stdin.write((json.dumps(req) + "\n").encode())
        self.read_by = asyncio.get_running_loop().time() + INTERRUPT_WAIT

    async def _read_unread(self):
        """Read past the result of a turn given up on. The caller holds the lock. When the result does not
        come by `read_by`, or the output ends, the process is killed and ensure() starts another."""
        if not self.unread or not self.proc or self.proc.returncode is not None:
            return
        try:
            async with asyncio.timeout_at(self.read_by):
                while self.unread and (line := await self.proc.stdout.readline()):
                    if json.loads(line).get("type") == "result":
                        self.unread -= 1
        except (TimeoutError, ValueError) as e:
            log.warning("an interrupted turn did not end cleanly (%s)", type(e).__name__)
        if self.unread:
            log.warning("claude session replaced: its interrupted turn sent no result")
            # Dropped, not waited for: wait() can last as long as a child that still holds the pipes.
            old, self.proc = self.proc, None
            with contextlib.suppress(ProcessLookupError):
                old.kill()

    async def drain(self):
        """Wait for the result of an interrupted turn."""
        async with self.lock:
            await self._read_unread()


# A small pool, so a new question never waits behind a lookup that is still running.
pool = [Claude() for _ in range(THREADS)]
for extra in pool[1:]:
    extra.folds = False
inflight: dict = {}      # question -> when it was asked, while a thread is still on it


def free_thread() -> Claude:
    return next((c for c in pool if not c.lock.locked()), pool[0])


def shared_context(heard: str) -> str:
    """The new question, after what the other threads have heard and said, so each one
    follows the whole conversation (history.context)."""
    return history.context(turns_since(history.WITHIN)[-24:], heard, list(inflight))
