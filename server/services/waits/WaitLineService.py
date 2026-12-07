#!/usr/bin/env python3
"""What Sunday says while something takes longer: one short line in its own voice, fitted to the
moment (how the owner sounded, where they are, the hour, how long it has been, what is really
slow), never a claim, and never the same opening twice in a row.

The phone's wait line is written by the quick model from that context (wait_line_prompt.md); a
house wait line is the true fact from the running tool (FastAnswerService.waiting_line) with a
lead-in that fits. Anything the model writes is checked here before it can be said, and a line
that fails, or doesn't come in time, falls back to a short built-in one chosen the same way.

wait_lines.json, in the voice server's data folder, is {"recent": [...], "banned": [...]}: the
last RECENT lines said (try counts its line as said too), so no opening repeats, and openings
the owner told Sunday to stop saying, at most BANNED of them, a new one pushing out the oldest.

    WaitLineService.py try "<question>" [--fact "Checking your Mac."] [--device phone] [--seconds 15]
"""
import argparse
import asyncio
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from utils.files.FileUtility import prompt_text, read_json, write_json

RECENT = 30
BANNED = 40
MAX_WORDS = 10
# How fast a wait line is said. The phone never reports when it has finished playing one, so both
# the wait that holds a late answer back until the line is over (VoiceServer.wait_line_left) and the
# audit that checks it was held (SpeechAuditService._stale_waits) work the time out from the words,
# and must work it out the same way: this is the one place it is worked out.
WORDS_PER_S = 2.6

PROMPT = prompt_text("wait_line_prompt.md")

# A wait line may never sound like a result, a promise of timing, a question or another worker.
CLAIM = re.compile(r"\b(?:done|finished|ready|all set|sorted|got it|here (?:it is|you go)|found|fixed|sent|"
                   r"open(?:ed)? now|it'?s (?:open|up|live|in)|almost|nearly|any (?:second|moment) now)\b", re.I)
OTHERS = re.compile(r"\b(?:agents?|helpers?|chats?|sessions?|desk|relay\w*|they'?re|it'?s (?:working|on it|handling))\b",
                    re.I)
PHONE = re.compile(r"\b(?:phone|iphone|ping|notif\w*|push)\b", re.I)
STOP_SAYING = re.compile(r"\b(?:stop|quit|don'?t keep|no more|enough (?:with|of)) (?:saying|telling me|with)\b"
                         r"|\bso annoying\b|\bstop saying that\b", re.I)

FRUSTRATED = re.compile(r"\b(?:again|still|seriously|come on|why (?:is|isn'?t|won'?t|can'?t)|hurry|already|ugh|"
                        r"damn|dammit|hell|wtf|what the|for real|just do)\b", re.I)
PLAYFUL = re.compile(r"\b(?:lol|haha+|lmao|buddy|my friend|pal|please and thank you)\b|!{2,}", re.I)
POLITE = re.compile(r"\b(?:please|could you|would you|when you get a (?:sec|chance)|thanks|thank you)\b", re.I)

# The fallback lines, by how the owner sounded. None of them claims anything or names a channel.
SAYS = {
    "plain": ["Still on it.", "Give me a minute on this one.", "This one's taking a minute.",
              "Still working through it.", "Bear with me, I'm still going.", "Taking a little longer than I'd like.",
              "Still at it.", "Hang tight, I'm still on it."],
    "short": ["Still on it.", "One minute.", "Still going.", "Working on it."],
    "frustrated": ["Still on it.", "I'm on it.", "Working on it now.", "Still going, hang on."],
    "playful": ["Hold that thought.", "Bear with me, this one's chewy.", "Patience, I'm on it.",
                "Still wrestling with it.", "Give me a sec, I'm on it."],
    "polite": ["Still on it, one moment.", "Give me just a minute.", "Still working on that for you.",
               "Bear with me a moment."],
}
PHONE_TAILS = ["I'll send it to your phone.", "It'll land on your phone.", "Watch your phone for it."]
# How this line should start, one picked per line, so the model's habit ("Let me...") isn't every line.
# Each is (the hint, the first word it leads to), and a hint whose word began a recent line is skipped.
# The first two need a true "What I'm doing"; without one they'd only invite a made-up reason.
SHAPES = [("Start with the real reason it's slow.", ""), ("Start with what you're doing, as a verb ending in ing.", ""),
          ("Start with the word Still.", "still"), ("Start with a two-word aside, like Hang on or One sec.", "hang"),
          ("Make it a dry remark about the wait itself.", ""), ("Start with This one.", "this"),
          ("Start with I'm.", "i'm")]
# What goes in front of a true fact in the house ("Checking your Mac."), by how the owner sounded.
LEADS = {
    "plain": ["", "", "One sec. ", "Hang on. ", "Give me a sec. "],
    "short": ["", ""],
    "frustrated": ["", "", "On it. "],
    "playful": ["", "Hold on. ", "Bear with me. ", "One sec. "],
    "polite": ["", "One moment. ", "Just a sec. "],
}


def words(text: str) -> list:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def speaking_s(line: str) -> float:
    """About how long `line` is heard for, from the moment it starts playing."""
    return len(words(line)) / WORDS_PER_S


def opening(text: str, n: int = 2) -> str:
    return " ".join(words(text)[:n])


def tone(heard: str) -> str:
    """How the owner sounded: frustrated, playful, polite, short or plain."""
    if FRUSTRATED.search(heard or ""):
        return "frustrated"
    if PLAYFUL.search(heard or ""):
        return "playful"
    if POLITE.search(heard or ""):
        return "polite"
    return "short" if len(words(heard)) <= 4 else "plain"


def part_of_day(at: float | None = None) -> str:
    h = time.localtime(at or time.time()).tm_hour
    return ("late at night" if h < 5 or h >= 23 else "early morning" if h < 8 else "morning" if h < 12
            else "afternoon" if h < 17 else "evening")


CONTENT_SKIP = set("""the a an and or but my me i you your to of on in at for with from up down open please
sunday hey can could would will is are was it this that what whats how when where which who about just get""".split())


def content_words(text: str) -> set:
    return {w for w in words(text) if len(w) >= 3 and w not in CONTENT_SKIP}


class WaitLines:
    """The wait lines said lately and the openings the owner banned, kept in `data`/wait_lines.json."""

    def __init__(self, data: Path, ask=None):
        self.path = Path(data) / "wait_lines.json"
        self.ask = ask              # async (prompt, system) -> str: the quick model
        state = read_json(self.path)
        self.recent = [str(x) for x in state.get("recent", []) if x][-RECENT:]
        self.banned = [str(x) for x in state.get("banned", []) if x][-BANNED:]

    def save(self):
        try:
            write_json(self.path, {"recent": self.recent[-RECENT:], "banned": self.banned[-BANNED:]})
        except OSError:
            pass

    def said(self, line: str):
        """Count `line` as said, so its opening isn't used again soon."""
        if line:
            self.recent = (self.recent + [line])[-RECENT:]
            self.save()

    def ban_from(self, heard: str) -> str:
        """The owner said to stop saying it: the latest wait line's opening is banned. Returns what
        was banned, or "" when `heard` isn't that or there was no line to ban."""
        if not STOP_SAYING.search(heard or "") or not self.recent:
            return ""
        what = opening(self.recent[-1], 3)
        if not what or what in self.banned:
            return ""
        self.banned = (self.banned + [what])[-BANNED:]
        self.save()
        return what

    def refusal(self, line: str, heard: str = "", phone_ok: bool = False) -> str:
        """Why `line` can't be said as a wait line, or "" when it can."""
        n = len(words(line))
        if not n:
            return "empty"
        if n > MAX_WORDS + 2 or len(line) > 90:
            return "too long"
        if "?" in line:
            return "asks a question"
        if re.search(r"[\"*#`_\[\]{}<>/\\|@~]|https?:", line):
            return "has symbols"
        if CLAIM.search(line):
            return "sounds like a result or a timing promise"
        if OTHERS.search(line):
            return "puts the work on someone else"
        if not phone_ok and PHONE.search(line):
            return "names the phone"
        if len(content_words(line) & content_words(heard)) > 1:
            return "reads the request back"
        if any(opening(x) == opening(line) for x in self.recent[-8:]) or \
                any(opening(x, 1) == opening(line, 1) for x in self.recent[-3:]):
            return "starts like a recent line"
        low = " ".join(words(line))
        if any(low.startswith(b) or f" {b}" in low for b in self.banned):
            return "uses a banned phrase"
        return ""

    def fallback(self, heard: str = "", phone_ok: bool = False) -> str:
        """A built-in line that fits how the owner sounded and starts unlike the recent ones."""
        mood = tone(heard)
        pool = [x for x in SAYS[mood] + SAYS["plain"] * (mood != "frustrated") if not self.refusal(x, heard, True)]
        line = random.choice(pool or SAYS[mood])
        if phone_ok and mood not in ("short", "frustrated") and random.random() < 0.5:
            line = f"{line} {random.choice(PHONE_TAILS)}"
        return line

    def vary(self, fact: str, heard: str = "") -> str:
        """A house wait line: the true `fact` with a lead-in that fits, unlike the last one."""
        if not fact:
            return fact
        last = opening(self.recent[-1]) if self.recent else ""
        lead = random.choice([x for x in LEADS[tone(heard)] if not x or opening(x) != last] or [""])
        return lead + fact

    def context(self, heard: str, fact: str, seconds: float, device: str, phone_ok: bool) -> str:
        where = {"phone": "on the iPhone", "mac": "at the Mac", "pc": "at the PC"}.get(device, "in the house")
        lines = [f"Asked: {heard}", f"Where they are: {where}", f"Waiting so far: about {int(seconds)} seconds",
                 f"Time: {time.strftime('%A', time.localtime())} {part_of_day()}", f"Their tone: {tone(heard)}",
                 f"Answer goes to: {'the phone' if phone_ok else 'here, out loud'}"]
        if fact:
            lines.append(f"What I'm doing: {fact}")
        used = {opening(x, 1) for x in self.recent[-3:]}
        shapes = [h for h, w in SHAPES[0 if fact else 2:] if not w or w not in used]
        lines.append("Shape: " + random.choice(shapes))
        if self.recent:
            lines.append("Said lately: " + " | ".join(self.recent[-6:]))
        if self.banned:
            lines.append("Never say: " + " | ".join(self.banned[-12:]))
        return "\n".join(lines)

    async def write(self, heard: str, fact: str = "", seconds: float = 15, device: str = "", phone_ok: bool = False,
                    timeout: float = 8) -> tuple:
        """(line, how): a line written for this moment ("written"), or a built-in one ("fallback: why")."""
        why = "no quick model"
        if self.ask is not None:
            try:
                out = await asyncio.wait_for(self.ask(self.context(heard, fact, seconds, device, phone_ok), PROMPT),
                                             timeout)
                line = " ".join((out or "").strip().strip('"').split())
                if not (why := self.refusal(line, heard, phone_ok)):
                    return line[:1].upper() + line[1:], "written"
            except asyncio.CancelledError:
                raise
            except Exception as e:
                why = f"{type(e).__name__}: {e}"[:120]
        return self.fallback(heard, phone_ok), f"fallback: {why}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["try"])
    ap.add_argument("question")
    ap.add_argument("--fact", default="")
    ap.add_argument("--device", default="phone")
    ap.add_argument("--seconds", type=float, default=15)
    a = ap.parse_args()
    from constants.voices.VoiceConfig import DATA, QUICK_MODEL
    from services.claude_sessions import ClaudeCLIService as claude_cli
    lines = WaitLines(DATA, lambda p, s: claude_cli.ask_async(p, QUICK_MODEL, s, timeout=20, cwd=str(DATA)))
    if a.fact:
        print(lines.vary(a.fact, a.question))
        return
    line, how = asyncio.run(lines.write(a.question, seconds=a.seconds, device=a.device, phone_ok=a.device == "phone"))
    lines.said(line)
    print(f"{line}    ({how})")


if __name__ == "__main__":
    main()
