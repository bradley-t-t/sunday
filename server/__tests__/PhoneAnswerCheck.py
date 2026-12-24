"""The phone part of VoiceServer.test.py: a phone question answered in time, late, or not at all."""

import asyncio
import io
import json
import time
import wave

from constants.voices.VoiceConfig import OUT_RATE
from services.claude_sessions import VoiceSessionService as voice_sessions
from services.devices.CubeRegistryService import viewers
from services.phones import PhoneAnswerService as phone_answers
from services.phones import PhoneVoiceService as phone_voices
from services.waits import WaitGivenService as wait_given


def phone_main():
    class Viewer:
        def __init__(self):
            self.events = []

        async def send(self, m):
            self.events.append(json.loads(m))


    def answers(delay, said="It's three o'clock.", fail=False):
        async def ask_text(heard, thread=None, qid=None):
            await asyncio.sleep(delay)
            if fail:
                raise RuntimeError("the session died")
            return {"heard": heard, "said": said}
        return ask_text


    async def main():
        fails = 0

        def check(what, got, want):
            nonlocal fails
            ok = got == want
            fails += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {what}: {got} (wanted {want})")

        late = []

        async def tell_late(about, answer, asked, **kw):
            late.append((about, answer))

        async def late_lands(limit=10.0):
            """Wait on the answer going out, not on a stretch of clock. phone_late runs behind
            ask_text's own delay; a tenth of a second past it is too thin a wait on a loaded Sunday."""
            t0 = time.monotonic()
            # A thinner wait misses it: the caller's check reads an empty list and the answer lands in
            # the next case's. A path that never sends still fails, on that check and on the limit.
            while not late and time.monotonic() - t0 < limit:
                await asyncio.sleep(0.01)
        phone_answers.tell_late = tell_late
        phone_answers.free_thread = lambda: None
        phone_answers.PHONE_ANSWER_S = 0.3

        wait_given.wait_lines.ask = None             # the built-in wait lines, no quick model
        phone_answers.WAIT_VOICED_S = 0.05              # no route makes the wait line's voice here

        async def ask(delay, **kw):
            v = Viewer()
            viewers.clear()
            viewers.add(v)
            phone_answers.ask_text = answers(delay, **kw)
            said = await phone_answers.phone_answer("What time is it?")
            await asyncio.sleep(0.05)
            shown = [(e["type"], e.get("text")) for e in v.events if e["type"] in ("heard", "reply", "done")]
            return said, shown, v

        said, shown, _ = await ask(0.05)
        check("an answer in time: what the phone plays", said, "It's three o'clock.")
        check("an answer in time: what the popups show", shown,
              [("heard", "What time is it?"), ("reply", "It's three o'clock."), ("done", None)])
        check("an answer in time: nothing said late", late, [])

        task = asyncio.ensure_future(ask(0.8))
        await asyncio.sleep(0.15)
        check("while the phone waits: the question is live for the popups' sync", len(phone_answers.phone_live), 1)
        said, shown, _ = await task
        check("an answer after the phone stopped waiting: the phone hears it's coming, without reading the question back",
              (said in [w["line"] for w in wait_given.waits_given.values()], "time" in said.lower()), (True, False))
        check("an answer after the phone stopped waiting: what the popups show", shown,
              [("heard", "What time is it?"), ("reply", said), ("done", None)])
        check("an answer after the phone stopped waiting: nothing said late yet", late, [])
        check("an answer after the phone stopped waiting: still being worked on", "What time is it?" in voice_sessions.inflight, True)
        await late_lands()
        check("once it is in: passed on to the phone as a late answer", late, [("What time is it?", "It's three o'clock.")])
        check("once it is in: no longer being worked on", "What time is it?" in voice_sessions.inflight, False)
        check("once it is in: nothing left for the popups' sync", phone_answers.phone_live, set())

        late.clear()
        said, shown, _ = await ask(0.05, fail=True)
        check("a failed answer: what the phone plays", said, "")
        check("a failed answer: what the popups show", shown,
              [("heard", "What time is it?"), ("reply", phone_voices.PHONE_NO_ANSWER), ("done", None)])

        said, shown, _ = await ask(0.5, fail=True)
        await late_lands()
        check("a late answer that failed: the phone heard it was coming",
              said in [w["line"] for w in wait_given.waits_given.values()], True)
        check("a late answer that failed, with no job to find it: the phone hears it's over", late,
              [("What time is it?", phone_answers.PHONE_GAVE_UP)])
        check("a late answer that failed: no longer being worked on", "What time is it?" in voice_sessions.inflight, False)

        # Set off by accident, the shortcut hears nothing and plays a moment of silence, no line.
        with wave.open(io.BytesIO(await phone_voices.phone_voice(""))) as w:
            frames = w.readframes(w.getnframes())
            check("nothing heard: the phone plays silence", (set(frames) <= {0}, w.getnframes() / w.getframerate()),
                  (True, 0.1))

        # The streaming shortcut's pieces come at 24 kHz, half the download, the same length of sound.
        with wave.open(io.BytesIO(await phone_voices.phone_voice("", 24000))) as w:
            check("a 24 kHz piece: its rate", w.getframerate(), 24000)
        check("a rate nobody asked for is 48 kHz", (phone_voices.phone_rate({"rate": ["11025"]}), phone_voices.phone_rate({"rate": ["24000"]}),
                                                    phone_voices.phone_rate({})), (OUT_RATE, 24000, OUT_RATE))

        viewers.clear()
        print("FAILURES:", fails)
        return fails

    return asyncio.run(main())
