#!/usr/bin/env python3
"""Sunday acts without asking him first, sending, paying and deleting included. This is what
stands in front of each of those as it runs, in place of a spoken yes:

  1. Whose words started it. A send, a payment or a deletion runs only on a question in his
     voice, from his phone, or typed at his computer. The voiceprint's verdict on the turn
     decides; a turn it called someone else's (the TV, Sunday's own voice coming back) acts
     on nothing.
  2. Whether it makes sense. An independent reviewer, a separate model that never sees how
     Sunday reasoned, gets his preferences, his words, the conversation just before and the
     exact action, and decides as he would: go, or stop with one plain reason. He wants it to
     act, so stopping what he asked for is a failure too.

It runs as a PreToolUse hook on Sunday's own sessions only (VoiceServer.py starts them with
--settings pointing here and SUNDAY_THREAD naming the session). VoiceServer writes the
question each session is answering to data/turns/<thread>.json the moment the turn starts,
and every decision goes to data/decisions.jsonl, which `why` reads back in plain words.

    ActionGateService.py hook                      the hook: the tool call on stdin, exit 2 to stop it
    ActionGateService.py why [n]                   the last n decisions and the reason for each
    ActionGateService.py check "<heard>" "<cmd>"   ask the reviewer about one action, live
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import traceback
from pathlib import Path


def fail_closed(kind, error, tb):
    """Any error while this runs as the hook, a module that won't import included, stops the
    command: exit 2. Any other status but 0 would let it run unchecked."""
    try:
        traceback.print_exception(kind, error, tb)
        sys.stderr.flush()
    finally:
        os._exit(2)


if __name__ == "__main__" and sys.argv[1:2] == ["hook"]:
    sys.excepthook = fail_closed      # before the imports below, so it covers them too

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from constants.servers.ServerConstants import SONNET, TURN_FRESH
from utils.files.FileUtility import prompt_text, read_json
from utils.environments.EnvironmentUtility import env_int, env_str

HERE = Path(__file__).resolve().parents[2]  # the top of server/
DATA = Path(os.environ.get("VOICE_DATA", HERE / "data"))
TURNS = DATA / "turns"
DECISIONS = DATA / "decisions.jsonl"
LEARNED = DATA / "preferences.md"          # what Sunday has learned the owner prefers, its own living file
RULES = Path.home() / ".claude" / "CLAUDE.md"
REVIEW_MODEL = env_str("SUNDAY_REVIEW_MODEL", SONNET)
REVIEW_TIMEOUT = env_int("SUNDAY_REVIEW_TIMEOUT", 75)
PREFS_MAX = 8000           # characters of the owner's preferences the reviewer reads

# What counts as acting in the world: what sends, pays, deletes or starts work, by the routes its
# prompt gives it for acting on the owner's behalf. Everything else it runs (lookups, reading, opening an
# app or a page on the owner's Mac, its own files) passes untouched and as fast as ever. A route counts
# only where it runs as a command, never where it is only written down: in an echo, in a file a
# heredoc writes, in a draft of what it will say.
_START = r"(?:^|[;&|(`\n]|\$\(|\b(?:then|do|else)\b|-c\s+['\"])\s*(?:\w+=\S*\s+)*(?:(?:sudo|nohup|exec)\s+|timeout\s+\S+\s+)*"
_CONSEQUENCE = r"(messages|mail|send|delete|keystroke|empty\s+the\s+trash|pay|post|reply|text)"
ACTIONS = [
    (_START + r"(?:\S*/)?RelayService\.py\s+new\b", "start work on his accounts or projects"),
    (_START + r"(?:\S*/)?RelayService\.py\s+send\b", "change the course of work already running"),
    # A spoken turn starts and steers work through JobService.py, so that is held to the same check.
    (_START + r"(?:(?:\S*/)?python3?\s+)?(?:\S*/)?JobService\.py\s+start\b", "start work on his accounts or projects"),
    (_START + r"(?:(?:\S*/)?python3?\s+)?(?:\S*/)?JobService\.py\s+change\b", "change the course of work already running"),
    (_START + r"ssh\b[^\n]*[\s'\";&|](rm|trash|rmdir)\s", "delete something on his Mac"),
    (_START + r"ssh\b[^\n]*\bosascript\b[^\n]*\b" + _CONSEQUENCE, "send or delete something on his Mac"),
    (_START + r"ssh\b[^\n]*\bshortcuts\s+run\b[^\n]*\b" + _CONSEQUENCE, "send or delete something on his Mac"),
    (_START + r"(?:\S*/)?with-credential\.py\b[^\n]*\b(curl|wget)\b[^\n]*(-X\s*(POST|PUT|PATCH|DELETE)\b|--data\b|\s-d\s|\s-F\s)",
     "change something through one of his accounts"),
    (_START + r"(?:\S*/)?gh\s+(pr\s+(create|merge|close|comment)|issue\s+(create|close|comment)|release\s+create|"
              r"repo\s+delete|api\b[^\n]*-X\s*(POST|PUT|PATCH|DELETE))\b", "change something on his GitHub"),
]
ACTIONS = [(re.compile(p, re.I), what) for p, what in ACTIONS]
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


def classify(command: str):
    """What the command does in the world, in a few words, or None for a command that only
    looks things up or works on Sunday's own files."""
    ran = _HEREDOC.sub("<<heredoc", command or "")
    for pattern, what in ACTIONS:
        if pattern.search(ran):
            return what
    return None


def read_turn(thread: str) -> dict | None:
    if not thread:
        return None
    turn = read_json(TURNS / f"{thread}.json")
    return turn if turn and time.time() - float(turn.get("at") or 0) <= TURN_FRESH else None


def voice_step(turn: dict | None) -> tuple:
    """(ok, how the owner asked, why not) for the words behind an action."""
    source = (turn or {}).get("source")
    if source == "phone":
        return True, "from his phone", ""
    if source == "typed":
        return True, "typed at his computer", ""
    if source != "voice":
        return False, "", "no question of his is behind it"
    voice, score = turn.get("voice"), turn.get("score")
    if voice == "reject":
        heard = f" (it scored {score:.2f})" if isinstance(score, (int, float)) else ""
        return False, "", f"those words weren't in his voice{heard}"
    if voice == "pass":
        return True, "in his voice", ""
    return True, f"voice not certain: {turn.get('why') or voice}", ""


def preferences() -> str:
    """The owner's preferences as written: rules for every Claude on this machine, what Sunday has
    learned the owner prefers, and Sunday's long-term notes about the owner."""
    parts = []
    for title, path in (("His rules", RULES), ("What Sunday has learned he prefers", LEARNED)):
        try:
            text = path.read_text().strip()
        except OSError:
            continue
        if text:
            parts.append(f"{title}:\n{text}")
    try:
        db = sqlite3.connect(f"file:{DATA / 'memory.sqlite3'}?mode=ro", uri=True)
        row = db.execute("select text from notes where id = 1").fetchone()
        if row and row[0].strip():
            parts.append("Sunday's notes about him:\n" + row[0].strip())
    except sqlite3.Error:
        pass
    return "\n\n".join(parts)[:PREFS_MAX] or "(none written down)"


def review(heard: str, how: str, context: str, what: str, command: str) -> dict:
    """The reviewer's verdict: {"verdict": "go"|"stop", "why", "ms"}. A reviewer that can't be
    reached stops the action: nothing hard to undo happens unchecked."""
    if os.environ.get("SUNDAY_GATE_JUDGE") in ("go", "stop"):      # the offline test (__tests__/ActionGateService.test.py)
        v = os.environ["SUNDAY_GATE_JUDGE"]
        return {"verdict": v, "why": f"test reviewer said {v}", "ms": 0}
    # Imported here: the hook runs before every Bash call, and most never reach the reviewer.
    from services.claude_sessions.ClaudeCLIService import ask, first_json
    prompt = prompt_text("action_gate_prompt.md").format(
        prefs=preferences(), how=how, heard=heard.strip() or "(nothing)",
        context=context.strip() or "(nothing before it)", what=what, command=command.strip())
    t = time.monotonic()
    try:
        out = ask(prompt, REVIEW_MODEL, timeout=REVIEW_TIMEOUT)
    except (subprocess.SubprocessError, OSError, RuntimeError) as e:
        return {"verdict": "stop", "why": "the check that it makes sense couldn't run", "ms":
                int((time.monotonic() - t) * 1000), "error": f"{type(e).__name__}: {e}"[:300]}
    ms = int((time.monotonic() - t) * 1000)
    try:
        v = first_json(out)
    except ValueError:
        v = {}
    if v.get("verdict") in ("go", "stop"):
        return {"verdict": v["verdict"], "why": str(v.get("why") or "").strip(), "ms": ms}
    return {"verdict": "stop", "why": "the check that it makes sense gave no clear answer", "ms": ms,
            "error": out[-300:]}


def record(**fields):
    DATA.mkdir(parents=True, exist_ok=True)
    with DECISIONS.open("a") as f:
        f.write(json.dumps({"at": time.time(), **fields}) + "\n")


def decide(command: str, thread: str) -> tuple:
    """(allowed, reason) for one command from one of Sunday's sessions."""
    what = classify(command)
    if not what:
        return True, ""
    turn = read_turn(thread)
    ok, how, why_not = voice_step(turn)
    base = {"thread": thread, "qid": (turn or {}).get("qid"), "heard": (turn or {}).get("heard", ""),
            "what": what, "command": command[:600]}
    if not ok:
        record(**base, verdict="stop", by="voice", why=why_not)
        return False, why_not
    v = review(turn.get("heard", ""), how, turn.get("context", ""), what, command)
    record(**base, how=how, verdict=v["verdict"], by="reviewer", why=v["why"], ms=v["ms"],
           **({"error": v["error"]} if v.get("error") else {}))
    return v["verdict"] == "go", v["why"]


def hook():
    """Exit status for the tool call on stdin: 0 to let it run, 2 to stop it. An error stops it."""
    try:
        return judge_call()
    except BaseException:      # fail closed, a SystemExit or an interrupt included
        traceback.print_exc()
        print("Stopped before it ran: the check on it failed. It did not happen. Don't do it another way; "
              "tell him in a sentence what stopped and why.", file=sys.stderr)
        return 2


def judge_call() -> int:
    """The normal path of hook(). Raises on input it can't read and on any other error."""
    call = json.load(sys.stdin)
    if call.get("tool_name") != "Bash":
        return 0
    command = (call.get("tool_input") or {}).get("command") or ""
    allowed, why = decide(command, os.environ.get("SUNDAY_THREAD", ""))
    if allowed:
        return 0
    print(f"Stopped before it ran: {why}. It did not happen. Don't do it another way; tell him in a "
          f"sentence what stopped and why.", file=sys.stderr)
    return 2


def why(n: int = 5):
    try:
        rows = [json.loads(l) for l in DECISIONS.read_text().splitlines() if l.strip()]
    except OSError:
        rows = []
    if not rows:
        print("Nothing has been sent, paid or deleted yet.")
        return
    for r in rows[-n:]:
        when = time.strftime("%A %-I:%M %p", time.localtime(r["at"]))
        did = "went ahead" if r["verdict"] == "go" else "stopped"
        print(f"{when}: {did} to {r['what']}, after he said \"{r.get('heard', '')[:120]}\". {r['why']}")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "hook":
        return hook()
    if cmd == "why":
        why(int(argv[2]) if len(argv) > 2 else 5)
        return 0
    if cmd == "check" and len(argv) > 3:
        what = classify(argv[3]) or "run a command"
        print(json.dumps(review(argv[2], "in his voice", "", what, argv[3])))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
