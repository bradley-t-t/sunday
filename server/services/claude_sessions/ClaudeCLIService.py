"""Running Claude Code (`claude -p`) for Sunday's parts.

- Spares: processes started ahead of time so a verdict or answer never waits on a cold start
  (one to three seconds on the Pi).
- stream_argv / bare_env: a stream-json session with no settings, MCP servers or tools.
- ask / ask_async: one prompt in, the model's text out.
- first_json: the first JSON object in what a model wrote.
"""

import asyncio
import json
import logging
import os
import subprocess
import tempfile
import time

from constants.servers.ServerConstants import HAIKU_DATED
from utils.environments.EnvironmentUtility import env_float, env_int, env_str

log = logging.getLogger("voice")

CLAUDE = "claude"
# No settings, MCP servers or tools: the model reads its case and nothing else.
BARE = ["--setting-sources", "", "--strict-mcp-config", "--tools", ""]


def bare_env(**extra) -> dict:
    return {**os.environ, "MAX_THINKING_TOKENS": "0", **extra}


def stream_argv(model: str, system_prompt: str, bare: bool = True) -> list:
    return [CLAUDE, "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json",
            "--include-partial-messages", "--verbose", *(BARE if bare else []), "--system-prompt", system_prompt]


def once_argv(model: str, system_prompt: str | None = None, bare: bool = True, extra=()) -> list:
    argv = [CLAUDE, "-p", "--model", model, *(BARE if bare else []), *extra]
    return argv + (["--system-prompt", system_prompt] if system_prompt else [])


def first_json(text: str) -> dict:
    """The first JSON object in text; ValueError when there is none."""
    start = (text or "").find("{")
    if start < 0:
        raise ValueError(f"no JSON in {(text or '')[:120]!r}")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(value, dict):
        raise ValueError(f"not an object: {text[:120]!r}")
    return value


def ask(prompt: str, model: str, system_prompt: str | None = None, timeout: float = 120, bare: bool = True,
        cwd: str | None = None, env: dict | None = None, extra=()) -> str:
    """The model's reply to prompt (sent on stdin). Raises on a failed or empty run."""
    r = subprocess.run(once_argv(model, system_prompt, bare, extra), input=prompt, capture_output=True, text=True,
                       timeout=timeout, cwd=cwd or tempfile.gettempdir(), env=env or bare_env())
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError((r.stderr or r.stdout or f"exit {r.returncode}").strip()[-300:])
    return r.stdout


async def ask_async(prompt: str, model: str, system_prompt: str | None = None, timeout: float = 120,
                    bare: bool = True, cwd: str | None = None, env: dict | None = None, extra=()) -> str:
    proc = await asyncio.create_subprocess_exec(
        *once_argv(model, system_prompt, bare, extra), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd=cwd or tempfile.gettempdir(),
        env=env or bare_env(), start_new_session=True)
    try:
        out, err = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout)
    finally:
        if proc.returncode is None:
            proc.kill()
    if proc.returncode != 0 or not out.strip():
        raise RuntimeError((err or out or b"").decode(errors="replace").strip()[-300:] or f"exit {proc.returncode}")
    return out.decode(errors="replace")


# Starting a spare costs a core a second or two, and doing it while another spare is answering
# slows that answer: a refill waits until none has been answering for REFILL_QUIET seconds, at
# most REFILL_WAIT.
REFILL_QUIET, REFILL_WAIT = 0.5, 1.5
_busy = {"running": 0, "ended": 0.0}


async def _quiet():
    began = time.monotonic()
    while time.monotonic() - began < REFILL_WAIT:
        if not _busy["running"] and time.monotonic() - _busy["ended"] >= REFILL_QUIET:
            return
        await asyncio.sleep(0.2)


def _refilled(task):
    """Logs why a refill failed; keep() or the next refill tries again."""
    if not task.cancelled() and task.exception() is not None:
        log.error("could not refill the spares", exc_info=task.exception())


class Spares:
    """A pool of `claude -p` stream-json processes started ahead of time.

    Each is used `reuse` times at most (once by default, so every verdict is fresh). argv() and
    env() are called at each spawn, so a changed prompt reaches the next spare. A reusable spare
    is asked `warm` once when started: a process's first turn streams about twice as slowly."""

    def __init__(self, argv, env=bare_env, count: int = 1, max_age: float = 1200.0, cwd: str | None = None,
                 reuse: int = 1, warm: str = ""):
        self.argv, self.env = argv, env
        self.count, self.max_age, self.reuse = count, max_age, max(1, reuse)
        self.warm = warm if self.reuse > 1 else ""
        self.cwd = cwd or tempfile.gettempdir()
        self.spares: list = []       # (born, proc, uses)
        self.filling = None

    @classmethod
    def judge(cls, model: str, prompt, **kw) -> "Spares":
        """Spares for a bare model with a fixed or callable system prompt."""
        return cls(lambda: stream_argv(model, prompt() if callable(prompt) else prompt), **kw)

    async def _spawn(self, warm: bool = False):
        proc = await asyncio.create_subprocess_exec(
            *self.argv(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, cwd=self.cwd, limit=1 << 22,
            env=self.env() if self.env else None)
        if warm and self.warm:
            try:
                _send(proc, self.warm)
                await proc.stdin.drain()
                await asyncio.wait_for(_to_result(proc), 30)
            except BaseException:
                _kill(proc)
                raise
        return (time.monotonic(), proc, 0)

    async def fill(self):
        now = time.monotonic()
        for s in [s for s in self.spares if now - s[0] > self.max_age or s[1].returncode is not None]:
            self.spares.remove(s)
            _kill(s[1])
        while len(self.spares) < self.count:
            self.spares.append(await self._spawn(warm=True))

    def refill(self):
        if not self.filling or self.filling.done():
            async def later():
                await _quiet()
                await self.fill()
            self.filling = asyncio.get_running_loop().create_task(later())
            self.filling.add_done_callback(_refilled)

    async def keep(self, log=None):
        while True:
            try:
                await self.fill()
            except Exception as e:
                if log:
                    log.warning("could not start a spare: %s", e)
            await asyncio.sleep(60)

    def close(self):
        for s in self.spares:
            _kill(s[1])
        self.spares.clear()

    async def take(self):
        while self.spares:
            s = self.spares.pop(0)
            if s[1].returncode is None:
                self.refill()
                return s
        self.refill()
        return await self._spawn()

    def _give_back(self, spare, uses: int):
        born, proc, _ = spare
        if proc.returncode is None and uses < self.reuse and len(self.spares) < self.count \
                and time.monotonic() - born < self.max_age:
            self.spares.insert(0, (born, proc, uses))
        else:
            _kill(proc)

    async def ask(self, content: str, on_text=None) -> str:
        """The reply's text (what streamed up to an early stop)."""
        return (await self.run(content, on_text))["text"]

    async def run(self, content: str, on_text=None) -> dict:
        """One message through a spare: {"text", "result", "stopped"}. on_text(text_so_far) is
        called as text streams; returning True ends the run there with "stopped": True (a reusable
        process finishes its turn in the background and goes back; any other is killed)."""
        _busy["running"] += 1
        try:
            return await self._run(content, on_text)
        finally:
            _busy["running"] -= 1
            _busy["ended"] = time.monotonic()

    async def _run(self, content: str, on_text=None) -> dict:
        spare = await self.take()
        proc, uses = spare[1], spare[2] + 1
        keep = self.reuse > 1
        text, out = "", {"text": "", "result": None, "stopped": False}
        handed = False
        try:
            _send(proc, content)
            await proc.stdin.drain()
            if not keep:
                proc.stdin.close()
            while True:
                m = await _next(proc)
                if m.get("type") == "stream_event":
                    ev = m.get("event") or {}
                    if ev.get("type") == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                        text += ev["delta"]["text"]
                        if on_text is not None and on_text(text):
                            out.update(text=text, stopped=True)
                            if keep:
                                asyncio.ensure_future(self._finish(spare, uses))
                                handed = True
                            return out
                elif m.get("type") == "result":
                    if m.get("is_error"):
                        raise RuntimeError(str(m.get("result"))[:200])
                    out.update(text=text or (m.get("result") or ""), result=m)
                    if keep:
                        self._give_back(spare, uses)
                        handed = True
                    return out
        finally:
            if not handed:
                _kill(proc)

    async def _finish(self, spare, uses):
        try:
            await asyncio.wait_for(_to_result(spare[1]), 20)
            self._give_back(spare, uses)
        except BaseException:
            _kill(spare[1])


def judge_from_env(prefix: str, prompt, *, timeout: float, spares: int, spare_age: float = 1200,
                   model: str = HAIKU_DATED) -> tuple:
    """(judge, its timeout in seconds), from prefix + MODEL, TIMEOUT, SPARES and SPARE_AGE in the
    environment, else as given. Every setting is read before the judge is made."""
    model = env_str(prefix + "MODEL", model)
    timeout = env_float(prefix + "TIMEOUT", timeout)
    count = env_int(prefix + "SPARES", spares)
    max_age = env_float(prefix + "SPARE_AGE", spare_age)
    return Spares.judge(model, prompt, count=count, max_age=max_age), timeout


def _send(proc, content: str):
    msg = {"type": "user", "message": {"role": "user", "content": content}}
    proc.stdin.write((json.dumps(msg) + "\n").encode())


async def _next(proc) -> dict:
    line = await proc.stdout.readline()
    if not line:
        raise RuntimeError("the model exited without an answer")
    return json.loads(line)


async def _to_result(proc) -> dict:
    while True:
        m = await _next(proc)
        if m.get("type") == "result":
            return m


def _kill(proc):
    if proc.returncode is None:
        proc.kill()
