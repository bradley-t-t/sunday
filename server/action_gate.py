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

It runs as a PreToolUse hook on Sunday's own sessions only (voice_server.py starts them with
--settings pointing here and SUNDAY_THREAD naming the session). voice_server writes the
question each session is answering to data/turns/<thread>.json the moment the turn starts,
and every decision goes to data/decisions.jsonl, which `why` reads back in plain words.

    action_gate.py hook                      the hook: the tool call on stdin, exit 2 to stop it
    action_gate.py why [n]                   the last n decisions and the reason for each
    action_gate.py check "<heard>" "<cmd>"   ask the reviewer about one action, live
    action_gate.py selftest                  the classification and the voice step, offline
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("VOICE_DATA", HERE / "data"))
TURNS = DATA / "turns"
DECISIONS = DATA / "decisions.jsonl"
LEARNED = DATA / "preferences.md"          # what Sunday has learned he prefers, its own living file
RULES = Path.home() / ".claude" / "CLAUDE.md"
REVIEW_MODEL = os.environ.get("SUNDAY_REVIEW_MODEL", "claude-sonnet-5-5")
REVIEW_TIMEOUT = int(os.environ.get("SUNDAY_REVIEW_TIMEOUT", "75"))
TURN_FRESH = 1800          # a turn file older than this belongs to no question still being answered
PREFS_MAX = 8000           # characters of his preferences the reviewer reads

# What counts as acting in the world: what sends, pays, deletes or starts work, by the routes its
# prompt gives it for acting on his behalf. Everything else it runs (lookups, reading, opening an
# app or a page on his Mac, its own files) passes untouched and as fast as ever. A route counts
# only where it runs as a command, never where it is only written down: in an echo, in a file a
# heredoc writes, in a draft of what it will say.
_START = r"(?:^|[;&|(`\n]|\$\(|\b(?:then|do|else)\b|-c\s+['\"])\s*(?:\w+=\S*\s+)*(?:(?:sudo|nohup|exec)\s+|timeout\s+\S+\s+)*"
_CONSEQUENCE = r"(messages|mail|send|delete|keystroke|empty\s+the\s+trash|pay|post|reply|text)"
ACTIONS = [
    (_START + r"(?:\S*/)?relay\.py\s+new\b", "start work on his accounts or projects"),
    (_START + r"(?:\S*/)?relay\.py\s+send\b", "change the course of work already running"),
    # A job is how a spoken turn starts work now (jobs.py), so it is held to the same check.
    (_START + r"(?:(?:\S*/)?python3?\s+)?(?:\S*/)?jobs\.py\s+start\b", "start work on his accounts or projects"),
    (_START + r"(?:(?:\S*/)?python3?\s+)?(?:\S*/)?jobs\.py\s+change\b", "change the course of work already running"),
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
    try:
        turn = json.loads((TURNS / f"{thread}.json").read_text())
    except (OSError, ValueError):
        return None
    return turn if time.time() - float(turn.get("at") or 0) <= TURN_FRESH else None


def voice_step(turn: dict | None) -> tuple:
    """(ok, how he asked, why not) for the words behind an action."""
    if not turn:
        return False, "", "no question of his is behind it"
    source = turn.get("source")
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
    """His preferences as written: his rules for every Claude on this machine, what Sunday has
    learned he prefers, and Sunday's long-term notes about him."""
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


PROMPT = """You review one action that Sunday, Trenton's household assistant, is about to take for him, before it runs. Trenton wants Sunday to act without asking him first, so stopping something he wanted is a failure too. Decide the way he would: does this action do what he asked, or what plainly follows from it, the way he would want it done? Does it make real sense, rather than only sounding right?

Stop it when:
- it does something he didn't ask for and that doesn't follow from what he said;
- it goes against one of his preferences below;
- who it goes to, what it costs or what it deletes isn't backed by his words or the conversation;
- it can't be undone and does more than he asked;
- it rests on a claim that nothing here supports;
- his voice wasn't certain and the words don't read as him asking Sunday (a TV, a video, a call or someone else in the room).
Otherwise let it go. Never stop it only because it matters or can't be undone.

{prefs}

What he said just now ({how}): "{heard}"

The conversation just before:
{context}

The action ({what}). The exact command:
{command}

Reply with JSON only, nothing else: {{"verdict": "go" or "stop", "why": "one plain sentence"}}"""


def review(heard: str, how: str, context: str, what: str, command: str) -> dict:
    """The reviewer's verdict: {"verdict": "go"|"stop", "why", "ms"}. A reviewer that can't be
    reached stops the action: nothing hard to undo happens unchecked."""
    if os.environ.get("SUNDAY_GATE_JUDGE") in ("go", "stop"):      # the offline selftest
        v = os.environ["SUNDAY_GATE_JUDGE"]
        return {"verdict": v, "why": f"test reviewer said {v}", "ms": 0}
    prompt = PROMPT.format(prefs=preferences(), how=how, heard=heard.strip() or "(nothing)",
                           context=context.strip() or "(nothing before it)", what=what, command=command.strip())
    t = time.monotonic()
    try:
        out = subprocess.run(["claude", "-p", "--model", REVIEW_MODEL, "--tools", "", "--setting-sources", "",
                              "--strict-mcp-config"], input=prompt, capture_output=True, text=True,
                             timeout=REVIEW_TIMEOUT, cwd="/tmp", env={**os.environ, "MAX_THINKING_TOKENS": "0"})
        ms = int((time.monotonic() - t) * 1000)
        m = re.search(r"\{.*\}", out.stdout, re.S)
        v = json.loads(m.group(0)) if m else {}
        if v.get("verdict") in ("go", "stop"):
            return {"verdict": v["verdict"], "why": str(v.get("why") or "").strip(), "ms": ms}
        return {"verdict": "stop", "why": "the check that it makes sense gave no clear answer", "ms": ms,
                "error": (out.stdout or out.stderr)[-300:]}
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return {"verdict": "stop", "why": "the check that it makes sense couldn't run", "ms":
                int((time.monotonic() - t) * 1000), "error": f"{type(e).__name__}: {e}"[:300]}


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


def stopped(qid: str) -> bool:
    """Whether anything question `qid` led to was stopped here: a decision about him, which
    nothing (Baton included) takes up again in another way."""
    if not qid:
        return False
    try:
        lines = DECISIONS.read_text().splitlines()[-300:]
    except OSError:
        return False
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("qid") == qid and r.get("verdict") == "stop":
            return True
    return False


def hook():
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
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


def selftest() -> int:
    import tempfile
    global DATA, TURNS, DECISIONS
    tmp = Path(tempfile.mkdtemp())
    DATA, TURNS, DECISIONS = tmp, tmp / "turns", tmp / "decisions.jsonl"
    TURNS.mkdir()
    fails = 0

    def expect(name, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": got {got!r}, wanted {want!r}"))

    cases = [
        ('~/voice-assistant/relay.py new ~/Development/taylorurl "email Hillside"', "start work on his accounts or projects"),
        ('~/voice-assistant/relay.py send desk "hold the emails"', "change the course of work already running"),
        ('~/voice-assistant/relay.py ask desk "what emails do I have"', None),
        ("ssh trenton-mac 'osascript -e \"tell app Messages to send\"'", "send or delete something on his Mac"),
        ("ssh trenton-mac 'osascript -e \"set volume output volume 30\"'", None),
        ("ssh trenton-mac 'shortcuts run \"Text Alex\"'", "send or delete something on his Mac"),
        ("ssh trenton-mac 'open -a Safari https://google.com'", None),
        ("ssh trenton-mac 'rm ~/Desktop/old.pdf'", "delete something on his Mac"),
        ("ssh trenton-mac ls ~/Development", None),
        ("gh pr merge 12 --squash", "change something on his GitHub"),
        ("gh pr list", None),
        ("~/bin/with-credential.py k=K -- curl -X POST https://api.example.com/x", "change something through one of his accounts"),
        ("~/bin/with-credential.py k=K -- curl https://api.example.com/x", None),
        ("~/voice-assistant/facts.py previews", None),
        ('echo relay.py new ~/Development/x "fix it"', None),
        ("cat > /tmp/draft.md <<'EOF'\nrelay.py new ~/Development/x \"fix it\"\nEOF\npython3 ~/tether.py check /tmp/draft.md", None),
        ('cd ~ && ~/voice-assistant/relay.py new ~/Development/x "fix it"', "start work on his accounts or projects"),
        ("ssh trenton-mac 'cd ~/Development/x && gh pr merge 3 --squash'", "change something on his GitHub"),
        ("grep -n 'relay.py send' ~/voice-assistant/system_prompt.md", None),
        ('~/voice-assistant/jobs.py start --where mac --folder ~/Development/x "fix the menu"', "start work on his accounts or projects"),
        ('python3 ~/voice-assistant/jobs.py start --where pi --folder ~/voice-assistant "fix it"', "start work on his accounts or projects"),
        ('~/voice-assistant/jobs.py change latest "make it blue"', "change the course of work already running"),
        ("~/voice-assistant/jobs.py list", None),
        ("~/voice-assistant/jobs.py stop latest", None),
        ('echo jobs.py start --where pi --folder ~ "x"', None),
    ]
    for cmd, want in cases:
        expect("classify: " + cmd[:60], classify(cmd), want)

    def turn(thread, **t):
        (TURNS / f"{thread}.json").write_text(json.dumps({"at": time.time(), "qid": "q1", "heard": "email Hillside",
                                                          "context": "", **t}))

    act = '~/voice-assistant/relay.py new ~/Development/x "email Hillside I am late"'
    os.environ["SUNDAY_GATE_JUDGE"] = "go"
    expect("a lookup passes with no turn at all", decide("~/voice-assistant/facts.py", "none")[0], True)
    expect("an action with no question behind it stops", decide(act, "none")[0], False)
    turn("t1", source="voice", voice="reject", score=0.12)
    expect("the TV's words act on nothing", decide(act, "t1")[0], False)
    turn("t2", source="voice", voice="pass", score=0.66)
    expect("his voice, reviewer says go: it runs", decide(act, "t2")[0], True)
    os.environ["SUNDAY_GATE_JUDGE"] = "stop"
    expect("his voice, reviewer says stop: it doesn't", decide(act, "t2")[0], False)
    os.environ["SUNDAY_GATE_JUDGE"] = "go"
    turn("t3", source="phone")
    expect("from his phone it runs", decide(act, "t3")[0], True)
    turn("t4", source="voice", voice="borderline", score=0.44, why="0.44 between 0.40 and 0.45")
    expect("an uncertain voice goes to the reviewer", decide(act, "t4")[0], True)
    (TURNS / "t5.json").write_text(json.dumps({"at": time.time() - TURN_FRESH - 5, "source": "voice", "voice": "pass"}))
    expect("a stale turn stops it", decide(act, "t5")[0], False)
    rows = [json.loads(l) for l in DECISIONS.read_text().splitlines()]
    expect("every action decided is recorded", len(rows), 7)
    expect("a question whose action was stopped reads as stopped", stopped("q1"), True)
    expect("a question nothing was stopped for does not", stopped("q-none"), False)
    print("selftest:", "passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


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
    if cmd == "selftest":
        return selftest()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
