"""The iPhone's question, answered in time, late, or not at all.

On 2026-11-03 the phone played "Sorry, I couldn't get you an answer just now." whenever an answer
took over PHONE_ANSWER_S, and the answer was dropped with it; the popups never showed a phone
question at all. Here the answer comes back at once, after the phone has stopped waiting, and
not at all. Each time the popups must show the question and what the phone said, and a late
answer must go on to the phone as a late answer. A shortcut set off by accident, hearing nothing,
must end in silence. Run from the voice-assistant directory:

    VOICE_DATA=/tmp/phone-test venv/bin/python selftest_phone.py
"""
import sys, asyncio, io, json, pathlib, wave
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voice_server as V


class Viewer:
    def __init__(self):
        self.events = []

    async def send(self, m):
        self.events.append(json.loads(m))


def answers(delay, said="It's three o'clock.", fail=False):
    async def ask_text(heard, thread=None, qid=None, chat=False):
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
    V.tell_late = tell_late
    V.free_thread = lambda: None
    V.PHONE_ANSWER_S = 0.3

    async def phone_topic(heard):
        return "the time"
    V.phone_topic = phone_topic

    async def ask(delay, **kw):
        v = Viewer()
        V.viewers.clear()
        V.viewers.add(v)
        V.ask_text = answers(delay, **kw)
        said = await V.phone_answer("What time is it?")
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
    check("while the phone waits: the question is live for the popups' sync", len(V.phone_live), 1)
    said, shown, _ = await task
    check("an answer after the phone stopped waiting: the phone hears it's coming, naming what he asked",
          (V.phone_waiting(said), "the time" in said), (True, True))
    check("an answer after the phone stopped waiting: what the popups show", shown,
          [("heard", "What time is it?"), ("reply", said), ("done", None)])
    check("an answer after the phone stopped waiting: nothing said late yet", late, [])
    check("an answer after the phone stopped waiting: still being worked on", "What time is it?" in V.inflight, True)
    await asyncio.sleep(0.6)
    check("once it is in: passed on to the phone as a late answer", late, [("What time is it?", "It's three o'clock.")])
    check("once it is in: no longer being worked on", "What time is it?" in V.inflight, False)
    check("once it is in: nothing left for the popups' sync", V.phone_live, set())

    late.clear()
    said, shown, _ = await ask(0.05, fail=True)
    check("a failed answer: what the phone plays", said, "")
    check("a failed answer: what the popups show", shown,
          [("heard", "What time is it?"), ("reply", V.PHONE_NO_ANSWER), ("done", None)])

    said, shown, _ = await ask(0.5, fail=True)
    await asyncio.sleep(0.4)
    check("a late answer that failed: the phone heard it was coming", V.phone_waiting(said), True)
    check("a late answer that failed, with no job to find it: the phone hears it's over", late,
          [("What time is it?", V.PHONE_GAVE_UP)])
    check("a late answer that failed: no longer being worked on", "What time is it?" in V.inflight, False)

    # Set off by accident, the shortcut hears nothing and plays a moment of silence, no line.
    with wave.open(io.BytesIO(await V.phone_voice(""))) as w:
        frames = w.readframes(w.getnframes())
        check("nothing heard: the phone plays silence", (set(frames) <= {0}, w.getnframes() / w.getframerate()),
              (True, 0.1))

    # The streaming shortcut's pieces come at 24 kHz, half the download, the same length of sound.
    with wave.open(io.BytesIO(await V.phone_voice("", 24000))) as w:
        check("a 24 kHz piece: its rate", w.getframerate(), 24000)
    check("a rate nobody asked for is 48 kHz", (V.phone_rate({"rate": ["11025"]}), V.phone_rate({"rate": ["24000"]}),
                                                V.phone_rate({})), (V.OUT_RATE, 24000, V.OUT_RATE))

    V.viewers.clear()
    print("FAILURES:", fails)
    return fails


sys.exit(asyncio.run(main()))
