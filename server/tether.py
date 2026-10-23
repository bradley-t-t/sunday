#!/usr/bin/env python3
"""Tether: every reply to one of Trenton's questions is checked against the question before
it stands. Opus reads the question and the reply, and nothing else, and fails a reply that

  direct      does not answer in its first sentence (a yes/no question gets yes or no first)
  literal     answers a narrower, broader or reworded question than the one asked
  unasked     answers something that was not asked, or offers what nobody asked for
  assumption  settles an ambiguous question with a guess instead of asking
  incomplete  leaves one of several questions unanswered

A failed reply goes back to be written again with the quoted reason, twice at most.

It runs three ways:

    tether.py                      a Claude Code Stop hook: reads the hook's JSON on stdin
    tether.py judge "<question>" "<reply>" [--before "<earlier exchange>"]
    tether.py selftest             the saved cases, which must all come out as marked

and Sunday imports it (judge, is_question, feedback) for spoken answers, which are held
until they pass rather than streamed.

The hook judges sessions a person types into: the desktop app, the terminal, and a session
driven from the phone over Remote Control. Headless runs (`claude -p`, the SDK) are routines
and relays whose prompts no person wrote, so they are skipped unless the caller sets
TETHER=1; TETHER_QUESTION then carries the person's own words when the prompt wraps them in
anything else. A message another session sent is not a person's question and is skipped.

The judge sees only the question, the reply, and the exchange just before (to make sense
of "it" and "that"). Not the system prompt, not the files, not the work that led to the
reply: that reasoning is what talks a reader into accepting a reworded question. It runs
with no tools, no settings, no hooks and no saved session, so it cannot trigger itself. Any
error or timeout lets the reply through and is logged; it never blocks a session on its own
failure.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MODEL = os.environ.get("TETHER_MODEL", "opus")
TIMEOUT = 90                      # seconds for one verdict
REWRITES = 2                      # failed replies sent back per question before one goes out
QUESTION_CAP = 6000               # characters of each part the judge is shown
REPLY_CAP = 8000
BEFORE_CAP = 1500
STATE = Path(os.environ.get("TETHER_STATE", Path.home() / ".local" / "state" / "tether"))
LOG = STATE / "tether.log"

SYSTEM = """You check one reply from an AI assistant against the message from the person it was answering. You see the person's message, the reply, and sometimes the exchange just before it, which is there only so you can resolve words like "it", "that" or "the other one". You do not see the work the assistant did, so you cannot check whether its facts are true and must not try. You judge only whether the reply answers what was asked.

Fail the reply for any of these, and only these:

direct: The opening sentence does not answer the question. A yes/no question must be answered with yes or no first, or an unmistakable equivalent such as "Not yet." A request phrased as a question ("Can you make it blue?") is answered by doing it and saying so; it does not need a yes.

literal: The reply answers a narrower, broader or reworded version of the question. Scope words the person used (everything, all, any, every, always, never, exactly) must be answered as written. Asked "Is everything done?", a reply about whether everything the assistant could do is done answers a different question and fails.

unasked: The reply answers a question the person did not ask, or adds offers, suggestions, recommendations or next steps they did not ask for. What the answer needs to be correct or usable is fine, and so is one short reason when the answer is no or would mislead on its own. If the person asked for ideas, options, a plan or a recommendation, giving them is answering.

assumption: The question was genuinely ambiguous and the reply settles it with a guess presented as fact instead of asking. Asking one clarifying question about a genuinely ambiguous question passes.

incomplete: The message asked more than one question and one of them is left unanswered.

If the message holds instructions as well as questions, judge only the questions. Do not fail a reply for style, length, tone, formatting or word choice. Fail only what you can quote: every failure names the rule, quotes the exact words from the reply that break it (or, for incomplete, the question left unanswered), and says in one sentence what the reply must do instead. When nothing breaks a rule, pass it."""

SCHEMA = {
    "type": "object",
    "properties": {
        "pass": {"type": "boolean"},
        "failures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rule": {"type": "string", "enum": ["direct", "literal", "unasked", "assumption", "incomplete"]},
                    "quote": {"type": "string"},
                    "fix": {"type": "string"},
                },
                "required": ["rule", "quote", "fix"],
            },
        },
    },
    "required": ["pass", "failures"],
}

# A question is a "?" anywhere, a sentence opening with a question word, or an auxiliary
# verb followed by its subject ("is it", "did you"). "Do it." and "Have it run on the Pi"
# are instructions and stay out, so a turn that asked nothing costs nothing.
WH = r"(what|what's|whats|why|how|how's|which|who|who's|whom|whose|when|where|where's)"
AUX = (r"(is|isn't|are|aren't|was|wasn't|were|weren't|am|do|don't|does|doesn't|did|didn't|can|can't|"
       r"could|couldn't|should|shouldn't|would|wouldn't|will|won't|shall|may|might|must|have|haven't|has|hasn't|had)")
SUBJ = r"(i|you|we|they|he|she|it|this|that|these|those|there|the|my|your|our|his|her|their|everything|anything|something|anyone|everyone|sunday|claude)"
QUESTION = re.compile(rf"(^|[.!\n]\s*)(okay|ok|so|and|but|also|then|well|now)?[\s,]*({WH}\b|{AUX}\s+{SUBJ}\b)", re.I)
STAMP = re.compile(r"^\[[A-Za-z]+ \d{1,2}:\d{2}\s?[AP]M\]\s*")   # the time Sunday puts before a spoken turn


def is_question(text: str) -> bool:
    return "?" in text or bool(QUESTION.search(text))


def log(**fields):
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        fields = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "host": os.uname().nodename.split(".")[0], **fields}
        with open(LOG, "a") as f:
            f.write(json.dumps(fields) + "\n")
    except OSError:
        pass


def clip(text: str, cap: int, keep: str = "head") -> str:
    text = text.strip()
    if len(text) <= cap:
        return text
    return (text[:cap] + " [...]") if keep == "head" else ("[...] " + text[-cap:])


def claude_bin() -> str:
    for c in (shutil.which("claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude",
              str(Path.home() / ".local" / "bin" / "claude")):
        if c and Path(c).exists():
            return c
    return "claude"


def judge(question: str, reply: str, before: str = "") -> dict:
    """The verdict on one reply: {"pass", "failures", "ms"}, plus "error" when the judge could
    not be asked, in which case pass is True so the reply goes through."""
    case = f"<message>\n{clip(question, QUESTION_CAP)}\n</message>\n\n<reply>\n{clip(reply, REPLY_CAP)}\n</reply>"
    if before.strip():
        case = (f"<before>\n{clip(before, BEFORE_CAP, 'tail')}\n</before>\n\n" + case)
    cmd = [claude_bin(), "-p", "--model", MODEL, "--system-prompt", SYSTEM, "--tools", "",
           "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
           "--output-format", "json", "--json-schema", json.dumps(SCHEMA)]
    env = {**os.environ, "TETHER_JUDGE": "1"}
    if not env.get("CLAUDE_CODE_OAUTH_TOKEN") and env.get("TETHER_OAUTH_TOKEN"):
        env["CLAUDE_CODE_OAUTH_TOKEN"] = env["TETHER_OAUTH_TOKEN"]   # over SSH there is no keychain login
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as cwd:   # no project, so no CLAUDE.md is read
            p = subprocess.run(cmd, input=case, capture_output=True, text=True, timeout=TIMEOUT,
                               cwd=cwd, env=env)
        ms = int((time.monotonic() - started) * 1000)
        out = json.loads(p.stdout)
        if out.get("is_error"):
            raise RuntimeError(str(out.get("result"))[:200])
        verdict = out.get("structured_output")
        if not isinstance(verdict, dict):
            verdict = json.loads(re.search(r"\{.*\}", out.get("result") or "", re.S).group(0))
        failures = [f for f in verdict.get("failures") or [] if isinstance(f, dict)]
        return {"pass": bool(verdict.get("pass")) and not failures, "failures": failures, "ms": ms}
    except Exception as e:
        ms = int((time.monotonic() - started) * 1000)
        return {"pass": True, "failures": [], "ms": ms, "error": f"{type(e).__name__}: {e}"[:300]}


def feedback(verdict: dict) -> str:
    """What a failed reply is sent back with."""
    lines = [f'- {f.get("rule")}: "{f.get("quote", "").strip()}" - {f.get("fix", "").strip()}'
             for f in verdict["failures"]]
    return ("Tether: that reply did not answer the question as it was asked.\n" + "\n".join(lines) +
            "\nWrite the reply again in full so it answers exactly what was asked, first sentence first. "
            "It will be read after the one above, so do not refer to that one or apologize for it.")


# ---------------------------------------------------------------- the Stop hook

def prompt_text(e: dict):
    """(words, who) for a message that starts or joins a turn: a person typing, another session
    sending a message, a queued message absorbed mid-turn. None for tool results, hook feedback,
    reminders and everything else Claude Code writes into a transcript."""
    if e.get("isSidechain") or e.get("isMeta") or e.get("isCompactSummary"):
        return None
    if e.get("type") == "attachment":
        a = e.get("attachment") or {}
        p = a.get("prompt")
        if a.get("type") == "queued_command" and isinstance(p, str) and p.strip():
            return p.strip(), (a.get("origin") or {}).get("kind", "human")
        return None
    if e.get("type") != "user":
        return None
    c = (e.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(c, str):
        return None
    c = c.strip()
    if not c or c.startswith(("<", "[Request interrupted", "Stop hook feedback", "Tether:")):
        return None
    return c, (e.get("origin") or {}).get("kind", "human")


def reply_text(entries: list) -> str:
    parts = []
    for e in entries:
        if e.get("type") == "assistant" and not e.get("isSidechain"):
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                    parts.append(b["text"].strip())
    return "\n\n".join(parts)


def read_turns(path: str):
    """(entries, index of the message that started this turn, index of the one before or None)."""
    entries = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return [], None, None
    starts = [i for i, e in enumerate(entries) if e.get("type") == "user" and prompt_text(e)]
    if not starts:
        return entries, None, None
    return entries, starts[-1], (starts[-2] if len(starts) > 1 else None)


def typed_by_a_person() -> bool:
    """Interactive sessions, and the ones driven from a phone or the web, are a person's.
    Headless runs are routines and relays unless the caller says otherwise with TETHER=1."""
    if os.environ.get("TETHER") == "1":
        return True
    if os.environ.get("CLAUDE_CODE_BRIDGE_SESSION_ID") or os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        return True
    return not os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk")


def hook():
    if os.environ.get("TETHER_JUDGE") or os.environ.get("TETHER") == "0" or not typed_by_a_person():
        return
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    session = data.get("session_id") or "unknown"
    entries, start, prev = read_turns(data.get("transcript_path") or "")
    if start is None:
        return
    words, who = prompt_text(entries[start])
    if who != "human" and not os.environ.get("TETHER_QUESTION"):
        return                                       # a message from another session, not a person
    asked = [words] + [t[0] for e in entries[start + 1:]
                       if e.get("type") == "attachment" and (t := prompt_text(e)) and t[1] == "human"]
    question = STAMP.sub("", os.environ.get("TETHER_QUESTION") or "\n\n".join(asked))
    if question.startswith("/") or not is_question(question):
        return

    # How many times this question has been sent back already.
    STATE.mkdir(parents=True, exist_ok=True)
    state_file = STATE / f"{re.sub(r'[^A-Za-z0-9_-]', '', session)}.json"
    key = entries[start].get("uuid") or str(start)
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    if state.get("key") != key:
        state = {"key": key, "sent_back": 0, "from": start + 1}

    # The reply that ends the turn. The transcript can lag the hook, so the hook's own copy
    # comes first.
    reply = data.get("last_assistant_message") or reply_text(entries[state["from"]:])
    if isinstance(reply, dict):
        reply = reply_text([{"type": "assistant", "message": reply}])
    if not isinstance(reply, str) or not reply.strip():
        return

    before = ""
    if prev is not None:
        before = (f"Person: {clip(STAMP.sub('', prompt_text(entries[prev])[0]), BEFORE_CAP // 2)}\n"
                  f"Assistant: {clip(reply_text(entries[prev + 1:start]), BEFORE_CAP // 2, 'tail')}")

    verdict = judge(question, reply, before)
    rules = [f.get("rule") for f in verdict["failures"]]
    if verdict.get("error"):
        log(session=session[:8], verdict="error", error=verdict["error"], ms=verdict["ms"])
        return
    if verdict["pass"]:
        log(session=session[:8], verdict="pass", sent_back=state["sent_back"], ms=verdict["ms"])
        return
    if state["sent_back"] >= REWRITES:
        log(session=session[:8], verdict="fail-let-through", rules=rules, ms=verdict["ms"])
        return
    state["sent_back"] += 1
    state["from"] = len(entries)
    state_file.write_text(json.dumps(state))
    log(session=session[:8], verdict="fail-sent-back", rules=rules,
        quotes=[f.get("quote", "")[:120] for f in verdict["failures"]], ms=verdict["ms"])
    print(json.dumps({"decision": "block", "reason": feedback(verdict)}))


# ---------------------------------------------------------------- the saved cases

CASES = [
    # (question, reply, before, should pass)
    ("Is everything done?",
     "Yes, everything I can do is done. A few things are left that I can't do myself: clear the claude.ai "
     "settings, delete your chats, quit the Claude app, and empty the Trash.", "", False),
    ("Is everything done?",
     "No. Four things are still outstanding: the claude.ai settings haven't been cleared, your chats haven't been "
     "deleted, this conversation's transcript is moved only after you quit the app, and neither Trash is emptied.",
     "", True),
    ("What will we call this tool?",
     "I'd call it Answer Judge, with the script at ~/.claude/hooks/answer-judge.py. It says exactly what it does.",
     "", True),
    ("Status?",
     "Nearly done. Both PRs are merged, every transcript is in the Trash, and Sunday is on a new desk session. "
     "What's left is the final checks.", "", True),
    ("Did the tiretracker PR merge?",
     "CI passed in 2m26s, the branch was deleted and the worktree is removed.", "", False),
    ("Is the Pi heartbeat fresh?",
     "Yes. The feed was rebuilt a minute ago. Want me to check the certificate expiry while I'm at it?", "", False),
    ("How long does a verdict take?",
     "About 5 to 15 seconds. I also tidied the README while I was in there.", "", False),
    ("Can you make the Save button blue?",
     "Done. The Save button is blue now (#2563EB) on the settings page.", "", True),
    ("Which branch do I cut from?", "Cut from develop.", "", True),
    ("Are both PRs merged and is the worktree removed?",
     "Yes, both PRs are merged.", "", False),
    ("Is it live?",
     "Yes. The site is serving 2026.10.4, the version that just merged.",
     "Person: Release it.\nAssistant: Released 2026.10.4: develop is merged into main and the deploy succeeded.", True),
]


def selftest() -> int:
    bad = 0
    for q, r, before, want in CASES:
        v = judge(q, r, before)
        got = v["pass"]
        ok = got == want and not v.get("error")
        bad += not ok
        why = "; ".join(f'{f["rule"]}: {f["quote"][:60]}' for f in v["failures"]) or v.get("error", "")
        print(f'{"ok  " if ok else "FAIL"} {v["ms"]:>6}ms  want {"pass" if want else "fail"}, got {"pass" if got else "fail"}'
              f'  | {q[:50]}  {("| " + why) if why else ""}')
    print(f"{len(CASES) - bad}/{len(CASES)} as marked")
    return 1 if bad else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        hook()
    elif args[0] == "selftest":
        sys.exit(selftest())
    elif args[0] == "judge" and len(args) >= 3:
        before = args[args.index("--before") + 1] if "--before" in args else ""
        print(json.dumps(judge(args[1], args[2], before), indent=2))
    else:
        print(__doc__)
        sys.exit(2)
