#!/usr/bin/env python3
"""What lets Sunday make its first useful sound quickly without dropping a check.

Three pieces, each kept out of voice_server.py so it can be tested on its own:

- Spares: model processes started ahead of time and used once each, the way the speech gate's
  judges are. A cold `claude -p` on the Pi spends one to three seconds starting before it
  reads a word; a spare has already done that.
- TetherJudge: Tether's verdict on a spoken reply, from a spare. Tether judged every reply in a
  fresh process, cold, and the answer waited on it: three to eight seconds a turn. It still
  judges every reply, with the same prompt, schema and model, but in parallel with the speech
  gate and without holding the voice: what it finds goes back to the session as a lesson.
- Responder: a quick voice that answers what needs no lookup (settled knowledge, the
  conversation, the live picture of now) in about a second, while the full agent starts on
  the same question beside it. It answers PASS for everything else, and code drops anything
  it says that promises work, so it can never stand in for the agent on a request.
- waiting_line: what Sunday says while a lookup runs, named from the command that is actually
  running ("Checking your calendar."), so it is true by construction and tells him something.
  An unrecognised command gets no line at all: silence beats "One sec."

    fast.py selftest       the waiting lines and the responder's filters, no model calls
    fast.py line "<tool>"  the waiting line for one tool entry ("Bash: <command>")
"""

import asyncio
import contextlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------- spares

# Starting a spare is a second or two of a core's time, and doing it while a question is being
# answered slows that answer: every refill waits until no spare has been answering for a moment
# (at most REFILL_WAIT), so a replacement does not start in the middle of the answer it replaces.
REFILL_QUIET, REFILL_WAIT = 0.5, 1.5
_busy = {"running": 0, "ended": 0.0}


async def _quiet():
    began = time.monotonic()
    while time.monotonic() - began < REFILL_WAIT:
        if not _busy["running"] and time.monotonic() - _busy["ended"] >= REFILL_QUIET:
            return
        await asyncio.sleep(0.2)


class Spares:
    """Processes started ahead of time, so no verdict or answer waits on a cold start. Each is
    used `reuse` times at most (once by default, so every verdict is made fresh): starting one
    costs a core a second or two on the Pi, and a small model asked a few self-contained
    questions in a row answers each as well as a fresh one would. argv() and env() are called
    at each spawn, so a changed prompt is picked up by the next spare."""

    def __init__(self, argv, env=None, count: int = 1, max_age: float = 1200.0, cwd: str | None = None,
                 reuse: int = 1, warm: str = ""):
        self.argv, self.env = argv, env
        self.count, self.max_age, self.reuse = count, max_age, max(1, reuse)
        # A process's first turn streams its answer about twice as slowly as the turns after it
        # (a one-sentence answer: a second against six tenths on the Pi). A reusable spare is
        # asked `warm` once as it is kept, so the turn he waits on is never its first.
        self.warm = warm if self.reuse > 1 else ""
        self.cwd = cwd or tempfile.gettempdir()
        self.spares: list = []       # (born, proc, uses)
        self.filling = None

    async def _spawn(self, warm: bool = False):
        proc = await asyncio.create_subprocess_exec(
            *self.argv(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, cwd=self.cwd, limit=1 << 22,
            env=self.env() if self.env else None)
        if warm and self.warm:
            try:
                msg = {"type": "user", "message": {"role": "user", "content": self.warm}}
                proc.stdin.write((json.dumps(msg) + "\n").encode())
                await proc.stdin.drain()
                await asyncio.wait_for(self._to_result(proc), 30)
            except BaseException:
                if proc.returncode is None:
                    proc.kill()
                raise
        return (time.monotonic(), proc, 0)

    async def fill(self):
        now = time.monotonic()
        for s in [s for s in self.spares if now - s[0] > self.max_age or s[1].returncode is not None]:
            self.spares.remove(s)
            if s[1].returncode is None:
                s[1].kill()
        while len(self.spares) < self.count:
            self.spares.append(await self._spawn(warm=True))

    def refill(self):
        if not self.filling or self.filling.done():
            async def later():
                await _quiet()
                await self.fill()
            self.filling = asyncio.get_running_loop().create_task(later())

    async def keep(self, log=None):
        while True:
            try:
                await self.fill()
            except Exception as e:
                if log:
                    log.warning("could not start a spare: %s", e)
            await asyncio.sleep(60)

    async def take(self):
        while self.spares:
            s = self.spares.pop(0)
            if s[1].returncode is None:
                self.refill()
                return s
        self.refill()
        return await self._spawn()

    def _give_back(self, spare, uses: int):
        """A process that answered whole goes back for another question while it has uses left
        and the pool has room; otherwise it ends."""
        born, proc, _ = spare
        if proc.returncode is None and uses < self.reuse and len(self.spares) < self.count \
                and time.monotonic() - born < self.max_age:
            self.spares.insert(0, (born, proc, uses))
        elif proc.returncode is None:
            proc.kill()

    async def run(self, content: str, on_text=None) -> dict:
        """One message through a spare: {"text", "result"} where result is the final result
        line. on_text(text_so_far) is called as text streams; returning True from it ends the
        run there, with "stopped": True (a reusable process finishes its turn in the background
        first and goes back; any other is killed)."""
        _busy["running"] += 1
        try:
            return await self._run(content, on_text)
        finally:
            _busy["running"] -= 1
            _busy["ended"] = time.monotonic()

    @staticmethod
    async def _to_result(proc) -> dict:
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise RuntimeError("the model exited without an answer")
            m = json.loads(line)
            if m.get("type") == "result":
                return m

    async def _run(self, content: str, on_text=None) -> dict:
        spare = await self.take()
        proc, uses = spare[1], spare[2] + 1
        keep = self.reuse > 1
        text, out = "", {"text": "", "result": None, "stopped": False}
        handed = False
        try:
            msg = {"type": "user", "message": {"role": "user", "content": content}}
            proc.stdin.write((json.dumps(msg) + "\n").encode())
            await proc.stdin.drain()
            if not keep:
                proc.stdin.close()
            while True:
                line = await proc.stdout.readline()
                if not line:
                    raise RuntimeError("the model exited without an answer")
                m = json.loads(line)
                if m.get("type") == "stream_event":
                    ev = m.get("event") or {}
                    if ev.get("type") == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                        text += ev["delta"]["text"]
                        if on_text is not None and on_text(text):
                            out.update(text=text, stopped=True)
                            if keep:
                                async def finish():
                                    try:
                                        await asyncio.wait_for(self._to_result(proc), 20)
                                        self._give_back(spare, uses)
                                    except BaseException:
                                        if proc.returncode is None:
                                            proc.kill()
                                asyncio.ensure_future(finish())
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
            if not handed and proc.returncode is None:
                proc.kill()


# ---------------------------------------------------------------- Tether

class TetherJudge:
    """Tether's judge for spoken replies, the same command tether.judge runs, started ahead of
    time. Only the common case is kept spare (no manual rule change, not an automated event, not
    a request to ship); anything else starts its own process, as tether.judge does."""

    def __init__(self, tether, model: str | None = None, count: int = 1):
        self.tether = tether
        self.model = model or tether.MODEL
        self.common = Spares(lambda: self._argv(False), self._env, count=count)

    def _argv(self, ship: bool) -> list:
        t, manual = self.tether, self.tether.NO_MANUAL
        return [t.claude_bin(), "-p", "--model", self.model, "--system-prompt", t.system(manual, False, ship),
                "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--json-schema", json.dumps(t.schema(manual, False, ship))]

    def _env(self) -> dict:
        env = {**os.environ, "TETHER_JUDGE": "1"}
        if not env.get("CLAUDE_CODE_OAUTH_TOKEN"):
            token = env.get("TETHER_OAUTH_TOKEN") or self.tether.token_file()
            if token:
                env["CLAUDE_CODE_OAUTH_TOKEN"] = token
        return env

    def case(self, question: str, reply: str, before: str = "") -> str:
        t = self.tether
        case = (f"<message>\n{t.clip(question, t.QUESTION_CAP)}\n</message>\n\n"
                f"<reply>\n{t.clip(reply, t.REPLY_CAP)}\n</reply>")
        if before.strip():
            case = f"<before>\n{t.clip(before, t.BEFORE_CAP, 'tail')}\n</before>\n\n" + case
        return case

    async def judge(self, question: str, reply: str, before: str = "") -> dict:
        """{"pass", "failures", "ms"} and "error" when it could not judge (then pass), like tether.judge."""
        t0 = time.monotonic()
        try:
            ship = self.tether.ship_asked(self.tether.spoken(question))
            spares = self.common if not ship else Spares(lambda: self._argv(True), self._env, count=0)
            out = await asyncio.wait_for(spares.run(self.case(question, reply, before)), self.tether.TIMEOUT)
            res = out["result"] or {}
            verdict = res.get("structured_output")
            if not isinstance(verdict, dict):
                verdict = json.loads(re.search(r"\{.*\}", res.get("result") or out["text"] or "", re.S).group(0))
            failures = [f for f in verdict.get("failures") or [] if isinstance(f, dict)]
            return {"pass": bool(verdict.get("pass")) and not failures, "failures": failures,
                    "ms": int((time.monotonic() - t0) * 1000)}
        except Exception as e:
            return {"pass": True, "failures": [], "ms": int((time.monotonic() - t0) * 1000),
                    "error": f"{type(e).__name__}: {e}"[:300]}


def lesson(verdict: dict) -> str:
    """A failed Tether verdict, as a note the session reads with the next question, so a reply
    that was already said still changes how the next one is said."""
    lines = []
    for f in verdict.get("failures") or []:
        fix = " ".join(str(f.get("fix") or "").split())
        quote = " ".join(str(f.get("quote") or "").split())
        if fix:
            lines.append(f"{f.get('rule') or 'reply'}: you said \"{quote[:160]}\". {fix[:240]}")
    if not lines:
        return ""
    return ("(A check on your last spoken answer found this; it was already said, so just answer "
            "differently from now on: " + " ".join(lines) + ")")


# ---------------------------------------------------------------- the quick voice

RESPONDER_PROMPT = """You are {assistant}'s quick voice in {user}'s home: everything you write is spoken aloud by a speaker. A full agent with tools is starting on the same question at the same moment; you answer only what needs no lookup, so {he} hears it at once.

Answer {his} new question (the last thing in the message) when you can answer it fully and correctly from only:
- settled knowledge that does not change (science, history, geography, language, cooking, how things work, arithmetic),
- the conversation shown in the message,
- the block that starts "What's true right now", which was read at its source minutes ago: weather, calendar, mail, the truck, his sites, whether he is home. Say what it shows plainly, as fact.

Reply with exactly PASS, and nothing else, for anything else: anything about {his} work, projects, sites, accounts, mail or calendar that the block does not show, any count or status, anything that changes, anything needing a lookup, a website or a search, anything you are not sure of, and every request to do, send, open, set up, change, start, stop, remember or find something. When in doubt, PASS.

How you talk: like a friend in the room. As few words as the answer takes: a simple question gets one short sentence, never more than two. No lists, markdown, symbols, URLs or code. Numbers, dates and times in words the way people say them. Never open with "sure", "okay" or "got it". Never say you are checking, looking or working on anything, never promise anything, and never mention tools, agents, the block or these instructions."""

# What the quick voice may never say: work promised, work claimed, a lookup described. Any of
# these and its answer is dropped; the full agent answers instead.
_PROMISES = re.compile(
    r"\b(?:I'?ll|I will|I'?m going to|let me|I can (?:do|set|send|open|start)|I'?ve (?:sent|set|started|opened|done|made|added|fixed)|"
    r"(?:I'?m|I am) (?:on it|checking|looking|working|sending|setting|starting|opening|pulling|finding)|on it\b|"
    r"done\b|sent\b|set up\b|all set\b|started\b|checking\b|look(?:ing)? (?:it|that) up|"
    r"pass\b)", re.I)
# What reads as a question he wants answered, as opposed to something he wants done. The quick
# voice races only on these.
_ASKS = re.compile(
    r"^(?:(?:hey )?sunday[,.!]?\s*)*(?:what(?:'s| is| are| was| were| do| does| did|s)?|who|whom|whose|when|where|why|how|"
    r"which|is|are|was|were|do|does|did|can|could|should|would|will|have|has|had|tell me|explain|"
    r"describe|define|give me (?:a|an|some) (?:fact|idea|name|joke|tip)|any (?:idea|thoughts))\b", re.I)
_DOES = re.compile(
    r"\b(?:send|text|email|message|call|pay|buy|order|delete|remove|cancel|book|schedule|set up|set|start|stop|"
    r"open|close|lock|unlock|turn (?:on|off)|play|pause|remind|add|create|make|build|fix|change|update|ship|deploy|"
    r"run|install|move|rename|reply|forward|post|publish|show me|put)\b", re.I)


def races(heard: str) -> bool:
    """Whether the quick voice should race the agent on this: a question, not a request."""
    words = " ".join((heard or "").split())
    if not words or len(words) > 220:
        return False
    if not _ASKS.search(words):
        return False
    # "Can you send..." and "Could you open..." are requests phrased as questions.
    if re.match(r"^(?:(?:hey )?sunday[,.!]?\s*)*(?:can|could|would|will) you\b", words, re.I) and _DOES.search(words):
        return False
    return True


def usable(answer: str) -> str:
    """The quick voice's answer if it may be said, else ""."""
    text = " ".join((answer or "").split()).strip().strip('"')
    if not text or re.match(r"^\W*PASS\b", text, re.I):
        return ""
    if _PROMISES.search(text) or len(text.split()) > 45 or re.search(r"[<>`#*|\[\]{}]|https?://", text):
        return ""
    return text


class Responder:
    """The quick voice: a spare small model with no tools, its prompt rendered once per spare."""

    def __init__(self, model: str, prompt_fn, count: int = 2, reuse: int = 1):
        self.model, self.prompt_fn = model, prompt_fn
        # Its warm-up is a request, which it answers PASS: nothing it could repeat later.
        self.spares = Spares(self._argv, lambda: {**os.environ, "MAX_THINKING_TOKENS": "0"}, count=count, max_age=900,
                             reuse=reuse, warm="Turn the kitchen lights off.")

    def _argv(self) -> list:
        return ["claude", "-p", "--model", self.model,
                "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose",
                "--setting-sources", "", "--strict-mcp-config", "--tools", "",
                "--system-prompt", self.prompt_fn()]

    async def answer(self, message: str, timeout: float = 6.0) -> dict:
        """{"text": the answer or "", "ms", "why"}. PASS is seen on its first word and ends the run."""
        t0 = time.monotonic()

        def early(text):
            return text.lstrip()[:4].upper() == "PASS"
        try:
            out = await asyncio.wait_for(self.spares.run(message, early), timeout)
        except Exception as e:
            return {"text": "", "ms": int((time.monotonic() - t0) * 1000), "why": f"{type(e).__name__}: {e}"[:200]}
        raw = out["text"]
        text = usable(raw)
        return {"text": text, "ms": int((time.monotonic() - t0) * 1000),
                "why": "" if text else ("pass" if re.match(r"^\W*PASS\b", raw.strip(), re.I) else f"dropped: {raw[:120]!r}")}


# ---------------------------------------------------------------- the quick voice's own check

# The speech gate's judge reads a long prompt and takes about two seconds, longer than the
# quick voice itself. What can go wrong with an answer written with no tools is narrower: it
# states something that changes as if it knew it. The code prefilter still clears rules A to D
# and F; this short judge, on its own spare, answers rule E for the quick voice in under a
# second, and anything it doubts goes to the agent.
QUICK_CHECK_PROMPT = """You check one short answer a voice assistant is about to say aloud. It was written by a model with no tools that could look nothing up. Reply with exactly one word: OK or NO.

OK when everything it states is one of these:
- settled knowledge that does not change: geography, history, science, definitions, how things work, word meanings, spelling, units;
- the day or time given in the message, or arithmetic;
- what the person said, or what the conversation shown says;
- exactly what the "What's true right now" block in the message says (each part of it was read at its source minutes ago).

NO when it states anything else that can change: the person's accounts, mail, calendar, money, sites, devices, car or house beyond that block; weather beyond that block; news, prices, scores or anything recent; anything the assistant did or is doing outside the conversation shown. NO too when it guesses, promises to do something later, or asks the person to type or look at a screen."""


def quick_case(question: str, answer: str) -> str:
    return f"MESSAGE (the question as the quick voice got it):\n{question}\n\nANSWER IT WROTE:\n{answer}"


# The quick judge answers in about half a second; one that has not by then is asked again on
# the other spare, and the first word back is kept.
QUICK_HEDGE = float(os.environ.get("VOICE_QUICK_HEDGE", "0.7"))


async def hedged(make, after: float):
    """make() once, and once more when the first has not answered within `after` seconds; the
    first answer back is kept. A try that lost is left to finish, so a reusable process goes
    back to its pool (and is stopped after 20 s if it never does); when nothing answers, or
    this is cancelled, every try still running is stopped. A try that fails before `after` is
    not hedged: its failure is the caller's."""
    tasks = [asyncio.ensure_future(make())]
    won = False
    try:
        if after > 0:
            done, _ = await asyncio.wait(tasks, timeout=after)
            if not done:
                tasks.append(asyncio.ensure_future(make()))
        pending, err = set(tasks), None
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t.exception() is None:
                    won = True
                    return t.result()
                err = t.exception()
        raise err
    finally:
        loop = asyncio.get_running_loop()
        for t in tasks:
            if t.done():
                continue
            if won:
                t.add_done_callback(lambda f: f.cancelled() or f.exception())
                loop.call_later(20, t.cancel)
            else:
                t.cancel()


class QuickCheck:
    """The quick voice's rule-E judge (QUICK_CHECK_PROMPT): a spare small model with no tools.
    verdict() is {"ok": True|False|None, "ms", "why"}; None when it could not tell in time, and
    then the caller asks the full speech gate."""

    def __init__(self, model: str, count: int = 1, reuse: int = 1):
        self.model = model
        self.spares = Spares(self._argv, lambda: {**os.environ, "MAX_THINKING_TOKENS": "0"}, count=count, max_age=900,
                             reuse=reuse, warm=quick_case("What's two plus two?", "Four."))

    def _argv(self) -> list:
        return ["claude", "-p", "--model", self.model,
                "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose",
                "--setting-sources", "", "--strict-mcp-config", "--tools", "",
                "--system-prompt", QUICK_CHECK_PROMPT]

    async def verdict(self, question: str, answer: str, timeout: float = 2.5, hedge: float = QUICK_HEDGE) -> dict:
        t0 = time.monotonic()
        case = quick_case(question, answer)

        def early(text):
            return text.strip()[:2].upper() in ("OK", "NO")
        try:
            out = await asyncio.wait_for(hedged(lambda: self.spares.run(case, early), hedge), timeout)
        except Exception as e:
            return {"ok": None, "ms": int((time.monotonic() - t0) * 1000), "why": f"{type(e).__name__}: {e}"[:200]}
        word = out["text"].strip()[:2].upper()
        ok = True if word == "OK" else False if word == "NO" else None
        return {"ok": ok, "ms": int((time.monotonic() - t0) * 1000), "why": out["text"].strip()[:80]}


# ---------------------------------------------------------------- waiting lines

_DESK = [
    (r"calendar|meeting|schedule|appointment|event|busy|free (?:at|on|this|tomorrow)", "Checking your calendar."),
    (r"\bmail\b|e-?mails?|inbox|outlook|replied|wrote back", "Checking your mail."),
    (r"\bteams\b", "Checking Teams."),
    (r"stripe|payout|payments?|revenue|invoice|charged?|refund", "Checking Stripe."),
    (r"vercel|deploy", "Checking the deploys."),
    (r"github|pull request|\bprs?\b|commit|repo", "Checking GitHub."),
    (r"figma", "Checking Figma."),
    (r"sharepoint|onedrive", "Checking your files."),
]
_FACTS = {
    "previews": "Checking today's previews.", "texts": "Checking the outreach texts.",
    "waiting": "Checking who's due a preview.", "mailbox": "Checking the outreach mail.",
    "voice": "Checking my own fixes.",
}


def _domain(cmd: str) -> str:
    m = re.search(r"https?://(?:www\.)?([a-z0-9.-]+\.[a-z]{2,})", cmd, re.I)
    if not m:
        return ""
    host = m.group(1).lower()
    if host in ("localhost", "127.0.0.1") or host.endswith(".ts.net"):
        return ""
    return host


# "Start a job: ..." said in so many words: the job's waiting line is said from his words, at
# the moment a lookup's would be, rather than once the agent has got as far as starting it
# (two to four seconds on a busy Pi). The agent still starts it, through the action check.
_ASKS_JOB = re.compile(r"^(?:(?:hey )?sunday[,.!]?\s*)*(?:please\s+|can you\s+|could you\s+)?"
                       r"(?:start|run|kick off|spin up)\s+(?:a|the|another)\s+(?:background\s+)?job\b", re.I)


def asks_job(heard: str) -> bool:
    return bool(_ASKS_JOB.match(" ".join((heard or "").split())))


def waiting_line(entry: str) -> str | None:
    """The line to say while this tool runs, or None when nothing true and useful can be said.
    entry is how voice_server lists a tool: "<tool name>: <what it was asked>"."""
    name, _, what = (entry or "").partition(": ")
    what = " ".join(what.split())
    low = what.lower()
    if name == "WebSearch":
        return "Searching the web."
    if name == "WebFetch":
        return f"Reading {d}." if (d := _domain(what)) else "Reading the page."
    if name != "Bash":
        return None
    if re.search(r"\bjobs\.py\s+start\b", low):
        return "Getting that started."      # the action check on starting work takes a few seconds
    if re.search(r"\bjobs\.py\s+change\b", low):
        return "Changing that now."
    if re.search(r"\bjobs\.py\b|\blive\.py\b|\baction_gate\.py why\b|^date\b|^echo\b|^cat /tmp", low):
        return None          # instant, or the answer itself is what it says
    if "relay.py ask" in low:
        q = low.split("relay.py ask", 1)[1]
        for pat, line in _DESK:
            if re.search(pat, q):
                return line
        return "Checking on that work." if re.search(r"\bwork\b|\bfix\b|\bstatus\b|\bdone\b|\blive\b|shipped", q) \
            else "Checking your accounts."
    if m := re.search(r"facts\.py\s+(\w+)", low):
        return _FACTS.get(m.group(1))
    if "truck.py" in low:
        return "Checking the truck." if "status" in low else None
    if "transcripts.py" in low:
        return "Looking back through what we said."
    if re.search(r"\bcurl\b|\bwget\b", low) and (d := _domain(what)):
        return f"Checking {d}."
    # ssh with options in front of the host ("ssh -o ConnectTimeout=8 trenton-mac ...") too.
    if re.search(r"\bssh\b(?:\s+-\w+(?:\s+[^\s-]\S*)?)*\s+(?:trenton-mac|[\w.-]*mac)\b", low):
        if re.search(r"osascript.*volume|output volume", low):
            return "Checking your Mac's volume."
        return "Checking your Mac."
    if re.search(r"\bssh\b(?:\s+-\w+(?:\s+[^\s-]\S*)?)*\s+trentons-desktop\b", low):
        return "Checking your PC."
    if re.search(r"\b(?:systemctl|journalctl|df|free|uptime|vcgencmd)\b", low):
        return "Checking the Pi."
    if re.search(r"\bgh\s+(?:issue|pr|run|api)\b", low):
        return "Checking GitHub."
    return None


# ---------------------------------------------------------------- selftest

LINE_CASES = [
    ('Bash: ~/voice-assistant/relay.py ask desk "What is on his calendar tomorrow?"', "Checking your calendar."),
    ('Bash: ~/voice-assistant/relay.py ask desk "Any new emails from Alex?"', "Checking your mail."),
    ('Bash: ~/voice-assistant/relay.py ask desk "Is the phone number fix live?"', "Checking on that work."),
    ('Bash: ~/voice-assistant/relay.py ask desk "What did Stripe pay out this week?"', "Checking Stripe."),
    ("Bash: ~/voice-assistant/facts.py previews", "Checking today's previews."),
    ("Bash: cd ~/voice-assistant && python3 facts.py voice 2>&1 | head -20", "Checking my own fixes."),
    ("Bash: ~/sunday-car/truck.py status", "Checking the truck."),
    ("Bash: ~/sunday-car/truck.py lock", None),
    ("Bash: curl -sL https://taylorurl.com | head", "Checking taylorurl.com."),
    ("Bash: curl -s localhost:8794/health", None),
    ("Bash: ssh trenton-mac 'osascript -e \"output volume of (get volume settings)\"'", "Checking your Mac's volume."),
    ("Bash: ssh trenton-mac 'ls ~/Development'", "Checking your Mac."),
    ("Bash: ssh -o ConnectTimeout=8 trenton-mac \"osascript -e 'output volume of (get volume settings)'\"",
     "Checking your Mac's volume."),
    ("Bash: ssh -o ConnectTimeout=8 trenton-mac \"pgrep -lx Spotify\"", "Checking your Mac."),
    ("Bash: ssh -i ~/.ssh/sunday_win trentons-desktop dir", "Checking your PC."),
    ("Bash: df -h /", "Checking the Pi."),
    ("Bash: systemctl --user status error-monitor.timer", "Checking the Pi."),
    ("Bash: date '+%A %I:%M %p'", None),
    ("Bash: python3 ~/voice-assistant/jobs.py start --where mac --folder ~/x \"do it\"", "Getting that started."),
    ("Bash: ~/voice-assistant/jobs.py change latest \"make it blue\"", "Changing that now."),
    ("Bash: ~/voice-assistant/jobs.py list", None),
    ("Bash: ~/voice-assistant/transcripts.py search overlay", "Looking back through what we said."),
    ("WebSearch: Avatar Toph joins episode", "Searching the web."),
    ("WebFetch: https://en.wikipedia.org/wiki/Octopus", "Reading en.wikipedia.org."),
    ("Bash: ls /tmp", None),
    ("Read: /home/sunday/notes.txt", None),
]

RACE_CASES = [
    ("What's the capital of Australia?", True), ("Sunday, why is the sky blue?", True),
    ("How do I boil an egg?", True), ("Tell me a fun fact about octopuses.", True),
    ("Can you send Alex a text?", False), ("Could you open Safari?", False),
    ("Open the Hillside proposal on my MacBook", False), ("Hide the game overlay by default.", False),
    ("Set a reminder to call James Scott next week on Monday", False), ("What's up?", True),
    ("Is the truck locked?", True), ("Can you explain how a heat pump works?", True),
]

USABLE_CASES = [
    ("Canberra.", "Canberra."), ("PASS", ""), (" pass", ""), ("I'll check that for you.", ""),
    ("Let me look that up.", ""), ("It's seventy-two and sunny right now.", "It's seventy-two and sunny right now."),
    ("Done, I've sent it.", ""), ("Here's a list: **one**", ""), ("Mars has two moons, Phobos and Deimos.",
                                                                     "Mars has two moons, Phobos and Deimos."),
]


async def _hedge_cases() -> tuple:
    """hedged() with stand-in tries: (failures, cases)."""
    bad = 0
    finished = []

    def tries(*plan):
        it = iter(plan)

        def make():
            delay, value = next(it)

            async def one():
                await asyncio.sleep(delay)
                if isinstance(value, Exception):
                    raise value
                finished.append(value)
                return value
            return one()
        return make

    async def case(name, plan, after, want, within):
        nonlocal bad
        t0 = time.monotonic()
        try:
            got = await asyncio.wait_for(hedged(tries(*plan), after), 2)
        except Exception as e:
            got = type(e).__name__
        took = time.monotonic() - t0
        if got != want or took > within:
            bad += 1
            print(f"FAIL hedged {name}: {got!r} in {took:.2f} s, wanted {want!r} within {within} s")

    await case("a fast first try is kept, with no second", [(0.05, "first"), (0.0, "second")], 0.3, "first", 0.2)
    await case("a slow first try is beaten by the second", [(1.5, "slow"), (0.05, "second")], 0.2, "second", 0.5)
    await case("a second try that fails waits for the first", [(0.4, "first"), (0.0, RuntimeError("x"))], 0.1,
               "first", 0.6)
    await case("both failing is a failure", [(0.3, RuntimeError("a")), (0.0, RuntimeError("b"))], 0.1,
               "RuntimeError", 0.5)
    await case("a first try failing fast is not hedged", [(0.0, ValueError("v")), (0.0, "never")], 0.3,
               "ValueError", 0.2)
    await asyncio.sleep(1.6)       # the slow try that lost was left to finish
    if "slow" not in finished:
        bad += 1
        print("FAIL hedged: a try that lost was stopped instead of left to finish")
    return bad, 6


def selftest() -> int:
    bad = 0
    for entry, want in LINE_CASES:
        got = waiting_line(entry)
        if got != want:
            bad += 1
            print(f"FAIL line {entry!r}: {got!r} != {want!r}")
    for heard, want in RACE_CASES:
        if races(heard) != want:
            bad += 1
            print(f"FAIL races {heard!r}: {races(heard)} != {want}")
    for text, want in USABLE_CASES:
        if usable(text) != want:
            bad += 1
            print(f"FAIL usable {text!r}: {usable(text)!r} != {want!r}")
    for heard, want in (("Start a job: in the folder /tmp/x, create a file.", True),
                        ("Sunday, start a background job to tidy the logs", True),
                        ("Can you start a job that checks the deploys?", True),
                        ("How's the job going?", False), ("Stop that job.", False),
                        ("Start the timer for ten minutes", False)):
        if asks_job(heard) != want:
            bad += 1
            print(f"FAIL asks_job {heard!r}: {asks_job(heard)} != {want}")
    hedge_bad, hedge_total = asyncio.run(_hedge_cases())
    bad += hedge_bad
    total = len(LINE_CASES) + len(RACE_CASES) + len(USABLE_CASES) + hedge_total + 6
    print(f"fast.py selftest: {total - bad}/{total} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    if len(sys.argv) > 2 and sys.argv[1] == "line":
        print(waiting_line(sys.argv[2]))
        sys.exit(0)
    print(__doc__)
