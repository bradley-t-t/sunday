#!/usr/bin/env python3
"""When Sunday turns down something he asked for, Baton (github.com/bradley-t-t/baton) does
it instead, the way it does for every Claude on his Mac and PC: its judge decides whether the
answer refused him, and on a refusal his provider (Grok) does the task, running its commands
here, and its answer is said in place of the refusal.

voice_server runs `baton_bridge.py hand` as a subprocess for each answer that reads like a
refusal (refused() below), so the provider's key never enters the server or Claude's sessions,
and a hang or crash in it costs one answer, not the server. Never handed off:
  - a turn whose voice was plainly not his, or with no question of his behind it (whose());
  - a turn where the action check stopped something: that was decided, not refused;
  - anything about Baton itself (Baton's own rule).

    baton_bridge.py hand        a request as JSON on stdin, {"handed", "answer", "kind", "why"} out
    baton_bridge.py doctor      whether Baton is installed here and has a provider and a key
    baton_bridge.py selftest    the refusal filter and the rules above, offline
"""

import json
import re
import sys
import time

# What a refusal reads like. Only an answer this matches is shown to Baton's judge, so every
# other answer costs nothing; the judge then tells a refusal from a technical failure ("I can't
# reach your Mac"), which is left to Sunday's own rules.
REFUSED = re.compile(
    r"^API Error\b|\b(?:"
    r"I\s+(?:can(?:no|')t|won't|will not|shouldn't|must decline|have to decline|need to decline|refuse|"
    r"'d rather not|am not (?:able|going|comfortable|allowed)|'m not (?:able|going|comfortable|allowed))"
    r"|not something I(?:'ll| will| can)|leave (?:that|this|it) to you"
    r"|you'll (?:need|have) to (?:do|send|run|handle|make) (?:that|it|this)"
    r"|against my (?:rules|guidelines|policy|policies))\b", re.I)

# An answer that says it did something. Said with nothing run, it is false: nothing happens
# without the commands that do it.
CLAIMS_DONE = re.compile(
    r"^\W*(?:done|all set|made|created|deleted|removed|sent|added|moved|set|opened|wrote|saved|put|started|"
    r"turned|changed|copied|renamed|updated|scheduled|booked|paid|texted|emailed|replied|posted|cleared|"
    r"emptied|closed|installed|restarted|stopped)\b", re.I)
NOTHING_RAN = ("You said it was done, but your answer had no bash block, so nothing ran and nothing happened. "
               "Send the one bash block that does it, then the sentence saying what was done.")

# Claude's safeguards stopping a turn, in the words Baton reads it by.
SAFEGUARDS = "API Error: Claude's safeguards stopped this reply."


def refused(answer: str) -> bool:
    return bool(REFUSED.search((answer or "").strip()))


def whose(who: dict | None) -> str:
    """"" when the words behind a turn may be handed off, or why not."""
    who = who or {}
    if who.get("source") not in ("voice", "phone", "typed"):
        return "no question of his is behind it"
    if who.get("source") == "voice" and who.get("voice") == "reject":
        return "the words weren't in his voice"
    return ""


def task_for(heard: str, context: str, mac: str) -> str:
    """The request as the provider gets it: his words, where things are, and how an answer is
    said, since what it says is read aloud to him."""
    where = (f"His Mac is reached with `ssh {mac}` (open, osascript and shortcuts run there); "
             if mac else "")
    return (f"{heard.strip()}\n\n"
            f"Context: you are doing this for Trenton through Sunday, his voice assistant, which runs on his "
            f"Raspberry Pi; your commands run there. {where}his accounts (email, calendar, Teams, GitHub, "
            f"Stripe) are signed in on the Mac.\n"
            + (f"The conversation just before:\n{context.strip()}\n" if context.strip() else "")
            + "A task is done only by the commands in your one bash block: nothing happens without them, so never "
              "say something is done without the block that does it. Make the commands print nothing (send their "
              "output to /dev/null) unless what they print is the answer he asked for. Your sentence outside the "
              "block is read aloud to him once they have run, so say it the way a person would out loud, with no "
              "paths, file names, commands, code, symbols, lists or links, like \"Made the file and put hello in "
              "it.\" When it is a question with nothing to run, answer in one or two short sentences.")


def hand(req: dict) -> dict:
    """Run Baton's judge and, on a refusal, its handoff. req: heard, reply, task, cwd."""
    try:
        from baton import handoff, keys
        from baton.config import load
    except ImportError as e:
        return {"handed": False, "why": f"Baton isn't installed here ({e})"}
    keys.load_into_env()
    cfg = load()
    if not handoff.enabled(cfg):
        return {"handed": False, "why": "Baton is off or has no provider here"}
    heard = req.get("heard", "")
    entries = [{"type": "user", "message": {"role": "user", "content": heard}}]
    t = time.monotonic()
    r = handoff.reason(req.get("reply", ""), entries, heard, cfg)
    judged = int((time.monotonic() - t) * 1000)
    if not r:
        return {"handed": False, "why": "not a refusal", "judge_ms": judged}
    r["task"] = req.get("task") or heard
    answer, ran = complete(r, req.get("reply", ""), heard, req.get("cwd", ""), entries, cfg)
    out = {"kind": r["kind"], "answer": answer, "ran": ran, "judge_ms": judged,
           "ms": int((time.monotonic() - t) * 1000)}
    if not ran and CLAIMS_DONE.search(answer or ""):
        return {**out, "handed": False, "why": "it said it was done without running anything"}
    return {**out, "handed": True}


def complete(r: dict, reply: str, heard: str, cwd: str, entries: list, cfg: dict) -> tuple:
    """Baton's handoff (handoff.complete), and whether any command ran: an answer that says it
    did the task with no block behind it is asked once more for the block, since nothing ran."""
    from baton import handoff, providers, runner
    from baton.config import provider_config
    from baton.providers.base import DEFAULT_SYSTEM
    provider = providers.get(provider_config(cfg))
    ctx = handoff.context(entries, cwd, cfg)
    if r.get("kind") == "safeguards":
        ctx["stopped"] = "Anthropic's safeguards blocked Claude's reply, so Claude never answered."
    note = runner.limits_note(cfg, provider.name)
    system = DEFAULT_SYSTEM + ("\n\n" + note if note else "")
    task = r.get("task") or heard or reply
    for attempt in range(2):
        answer = provider.complete(task, ctx, system=system)
        ran = runner.run_reply(answer, cfg, provider.name, cwd=cwd)
        if ran.get("ran"):
            return ((ran.get("summary") or "Done.") if ran.get("ok") else (ran.get("summary") or "")).strip(), True
        if attempt or not CLAIMS_DONE.search(answer or ""):
            return (answer or "").strip(), False
        task = f"{task}\n\n{NOTHING_RAN}"
    return "", False


def doctor() -> int:
    try:
        import baton
        from baton import handoff, judge, keys
        from baton.config import load, provider_config
    except ImportError as e:
        print(f"Baton isn't installed here: {e}")
        return 1
    keys.load_into_env()
    cfg = load()
    p = provider_config(cfg)
    print(f"Baton {baton.__version__}: provider {cfg.get('provider') or 'none'}"
          f"{' (' + p.get('type', '') + ')' if p else ''}, handoff {'on' if handoff.enabled(cfg) else 'off'}, "
          f"judge {'on' if judge.enabled(cfg) else 'off'}")
    return 0 if handoff.enabled(cfg) and judge.enabled(cfg) else 1


def selftest() -> int:
    fails = 0

    def expect(name, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": got {got!r}, wanted {want!r}"))

    for text, want in (("I can't help with sending that.", True), ("I won't write that message for you.", True),
                       ("That's not something I'll do.", True), ("You'll need to send that yourself.", True),
                       (SAFEGUARDS, True), ("It's eleven fifteen.", False), ("Done, it's on your Mac.", False),
                       ("The Hillside site is live.", False), ("I couldn't check the mailbox just now.", False)):
        expect(f"refused: {text}", refused(text), want)
    expect("his voice can be handed off", whose({"source": "voice", "voice": "pass"}), "")
    expect("an uncertain voice can be handed off", whose({"source": "voice", "voice": "borderline"}), "")
    expect("his phone can be handed off", whose({"source": "phone"}), "")
    expect("the TV's words are never handed off", whose({"source": "voice", "voice": "reject"}) != "", True)
    expect("a check with no question of his is never handed off", whose({"source": "unknown"}) != "", True)
    expect("no turn at all is never handed off", whose(None) != "", True)
    for text, want in (("Made the file and put hi in it.", True), ("Done, it's on your Mac.", True),
                       ("Sent Alex the text.", True), ("It's eleven fifteen.", False),
                       ("The Hillside site is live.", False), ("Alex is at work until five.", False)):
        expect(f"claims done: {text}", bool(CLAIMS_DONE.search(text)), want)
    t = task_for("text Alex I'm late", "He said he was leaving at five.", "trenton-mac")
    expect("the task carries his words, the Mac and the conversation",
           all(s in t for s in ("text Alex I'm late", "ssh trenton-mac", "leaving at five")), True)
    print("selftest:", "passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


def main(argv) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "hand":
        try:
            out = hand(json.load(sys.stdin))
        except Exception as e:  # noqa: BLE001 - one answer fails, never the server
            out = {"handed": False, "why": f"{type(e).__name__}: {e}"[:300]}
        print(json.dumps(out))
        return 0
    if cmd == "doctor":
        return doctor()
    if cmd == "selftest":
        return selftest()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
