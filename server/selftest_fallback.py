"""Sunday while Claude's usage is used up, and the truck with no model at all.

On 2026-11-10 every question to Sunday (the phone, the cubes, the Mac) was "Sorry, I couldn't get
you an answer just now." because the session's turn ended with "You've hit your weekly limit"
and nothing answered in Claude's place. Here: a turn refused for the limit is answered by Grok
Bot through claude-fallback.py (a fake one) and skips the gate, a truck command never reaches a
session, and "what did you find" plays the phone's late answer. Run from the voice-assistant
directory:

    VOICE_DATA=/tmp/fallback-test venv/bin/python selftest_fallback.py
"""
import sys, asyncio, os, pathlib, stat, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voice_server as V


# Two days from now, so the reset is always ahead of the clock (a fixed date stops being ahead).
RESETS = V.time.strftime("%b %-d, 6pm", V.time.localtime(V.time.time() + 2 * 86400))


class Limited:
    """A session whose every turn is refused for the usage limit."""
    asked = 0

    def system_prompt(self):
        return "Be Sunday."

    async def ask(self, text, owner=None):
        Limited.asked += 1
        raise RuntimeError(f"You've hit your weekly limit · resets {RESETS} (America/Chicago)")
        yield  # an async generator, like Claude.ask


async def main():
    fails = 0

    def check(what, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {what}: {got!r} (wanted {want!r})")

    d = pathlib.Path(tempfile.mkdtemp())
    fake = d / "claude-fallback.py"
    fake.write_text("#!/bin/sh\ncat > %s/prompt\nenv > %s/env\nprintf '**Today** is Tuesday.\\nROUTINE-STATUS: ok\\n'\n" % (d, d))
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    V.CLAUDE_FALLBACK = str(fake)
    os.environ["XAI_API_KEY"] = "never-this"

    # A question only a model answers: "What day is it?" is the clock's now (instant.py).
    V.note_turn("q1", source="phone", heard="What's going on today?")
    said = await V.brain(Limited(), "What's going on today?", "q1", [], {})
    check("a turn refused for the limit is Grok Bot's answer", said, "Today is Tuesday.")
    env = (d / "env").read_text()
    check("handed over as a forced limit, never with an xAI key",
          ("CLAUDE_FALLBACK_FORCE_LIMIT=" in env, "XAI_API_KEY" in env), (True, False))
    check("the prompt goes whole to Grok Bot", (d / "prompt").read_text().startswith("What's going on today?"), True)
    answer, _ = await V.gated(said, None, "What's going on today?", [], "q1", None)
    check("Grok Bot's answer is not judged by Claude's gate", answer, said)
    check("the refusal's reset is remembered", V.claude_limited["until"] > V.time.time() + 3600, True)
    Limited.asked = 0
    V.note_turn("q3", source="phone", heard="And tomorrow?")
    said = await V.brain(Limited(), "And tomorrow?", "q3", [], {})
    check("until then a question goes straight to Grok Bot", (said, Limited.asked), ("Today is Tuesday.", 0))
    V.claude_limited["until"] = 0.0
    base = V.time.mktime((2026, 11, 10, 19, 0, 0, 0, 0, -1))
    check("reset with a date", V.limit_reset("hit your weekly limit · resets Nov 12, 6pm (America/Chicago)", base),
          V.time.mktime((2026, 11, 12, 18, 0, 0, 0, 0, -1)))
    check("reset with 'at'", V.limit_reset("hit your weekly limit · resets Nov 12 at 6pm", base),
          V.time.mktime((2026, 11, 12, 18, 0, 0, 0, 0, -1)))
    check("reset with only a time", V.limit_reset("hit your limit · resets 3am", base),
          V.time.mktime((2026, 11, 11, 3, 0, 0, 0, 0, -1)))
    check("no reset named", V.limit_reset("hit your weekly limit", base), None)
    V.note_limit("You've hit your weekly limit")
    check("no reset named: five minutes", 290 < V.claude_limited["until"] - V.time.time() <= 300, True)
    V.claude_limited["until"] = 0.0

    async def truck(action):
        return "The truck is locked." if action == "status" else "?"
    V.run_truck = truck
    Limited.asked = 0
    V.note_turn("q2", source="voice", heard="Sunday, is the truck locked?")
    said = await V.brain(Limited(), "Sunday, is the truck locked?", "q2", [], {})
    check("a truck question is the truck's answer", said, "The truck is locked.")
    check("and never reaches a session", Limited.asked, 0)

    loop = asyncio.get_running_loop()
    work = loop.create_future()
    V.phone_recall.update(work=work, said="")
    check("what did you find, while it's coming", await V.phone_answer("What did you find?"), "Not yet, I'm still on it.")
    work.set_result({"said": "x"})
    V.phone_recall["said"] = "It's sunny."
    check("what did you find, once it's in", await V.phone_answer("Sunday, what did you find"), "It's sunny.")
    print("FAILURES:", fails)
    return fails


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
