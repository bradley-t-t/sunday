#!/usr/bin/env python3
"""The tests of voice_server.py, one part per run. Exits 0 only when every check in the part passes.

    voice_server.test.py replay [--offline] [--live]   the conversation in fixtures/conversation-replay.json
    voice_server.test.py mac-wake                      real Mac wakes: only a wake that heard its name is answered
    voice_server.test.py one-answer                    one question, one answer between a cube and a Mac ear
    voice_server.test.py phone                         the iPhone's question, answered in time, late or not at all

replay runs on plain python3 with no speech libraries; mac-wake, one-answer and phone load
voice_server and run from the server directory with a data folder of their own, e.g.

    VOICE_DATA=/tmp/mac-wake-test venv/bin/python __tests__/voice_server.test.py mac-wake

Part replay: everything that went wrong in the conversation is checked against the code that keeps
it from happening again, and deploy-server.sh copies nothing while it fails. The times below
(1:14, 1:15, ...) name the fixture's exchanges.

    replay            the code checks, then the speech gate's judge on each case, three times
    replay --offline  the code checks alone: no judge, no network
    replay --live     on the host, after a deploy: the desk is found, the probes read the
                      database, and the 1:14 question asked of the running server comes
                      back with the number the database holds
"""

import asyncio
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import wave
from pathlib import Path

TESTS = Path(__file__).resolve().parent
HERE = TESTS.parent      # the server top

USAGE = """usage: voice_server.test.py replay [--offline] [--live]
       voice_server.test.py mac-wake
       voice_server.test.py one-answer
       voice_server.test.py phone"""


def _paths():
    """The server top for its modules, and this folder for macWakeTestHelpers."""
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(TESTS))


# ---------------------------------------------------------------- replay

history = mtoa_config = nonspeech = spoken = VOICE_PORT_DEFAULT = DAY = None
failures = []


def _replay_load():
    global history, mtoa_config, nonspeech, spoken, VOICE_PORT_DEFAULT, DAY
    _paths()
    from services.conversations import HistoryService as history
    from constants.profiles import mtoaConfig as mtoa_config
    from services.utterances import NonspeechService as nonspeech
    from utils.spoken_forms import SpokenFormUtility as spoken
    from utils.common.commonHelpers import VOICE_PORT_DEFAULT
    DAY = json.loads((TESTS / "fixtures" / "conversation-replay.json").read_text())


def check(name: str, ok: bool, detail: str = ""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"\n      {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def homes(text: str) -> str:
    return (text.replace("{desk_home}", mtoa_config.get("desk.home", "").rstrip("/"))
                .replace("{host_home}", mtoa_config.get("host.home", "").rstrip("/")))


def _offline_spoken():
    """The spoken form, and the names that open a follow-up."""
    # The spoken form, the cut to a yes or no (1:16 and 1:27 among its cases) and machine text (1:17).
    out = subprocess.run([sys.executable, str(HERE / "utils" / "spoken_forms" / "__tests__" / "SpokenFormUtility.test.py")], capture_output=True, text=True)
    check("SpokenFormUtility.test.py: the yes-or-no cut, machine text and the spoken form", out.returncode == 0,
          out.stdout.strip()[-600:])

    # 1:15: a follow-up that opens with its name, as the recognizer wrote it, is never put to the judge.
    for case in DAY["followups"]:
        got = nonspeech.opens_with_name(case["heard"])
        check(f"opens with its name = {case['named']}: {case['heard'][:60]}", got == case["named"])


def _offline_history():
    """What the conversation carries into the next question."""
    # 1:16 and 1:24: what was set aside and what was said on its own are in front of the next question.
    h = DAY["history"]
    base = time.time() - 200
    rows = [(base + at, role, text) for at, role, text in h["rows"]]
    ctx = history.context(rows, h["heard"])
    for want in h["context_has"]:
        check(f"the conversation carries: {want.splitlines()[0][:70]}", want in ctx, ctx)
    check("\"what did you say?\" finds the last thing said, a line said on its own",
          history.last_said(rows) == h["last_said"], history.last_said(rows))

    # A phone thread he comes back to 44 minutes on: "Read what I said" reaches Sunday with what
    # he said, and when.
    now = time.time()
    rows = [(now - 2700, "user", "You need to build a system better aimed at tracking my truck status."),
            (now - 2690, "assistant", "I couldn't get a current reading of the truck. [on the iPhone]"),
            (now - 30, "user", "I didn't ask for a current reading"),
            (now - 25, "assistant", "You're right. What did you want? [on the iPhone]")]
    ctx = history.context([r for r in rows if r[0] > now - history.WITHIN], "Read what I said..", now=now)
    check("a thread picked up 44 minutes on still carries what he said in it",
          "tracking my truck status" in ctx and "He said (at " in ctx and "I didn't ask" in ctx, ctx)


def _offline_relay(relay):
    """The folder as the Mac names it, and a failure said in words."""
    for case in DAY["folders"]:
        given, want = homes(case["given"]), homes(case["mac"])
        check(f"relay maps {case['given']} to the Mac's folder", relay.on_mac(given) == want, relay.on_mac(given))
    for case in DAY["failures"]:
        got = relay.failure(case["stderr"], "test")
        check(f"a failure is said in words: {case['stderr'][:50]}", got == case["said"] and not spoken.machine(got),
              got)


def _offline_desk(tmp):
    """The desk chat and a transcript line."""
    # 1:14: the desk is found by its id after its chat was renamed, and a transcript line says
    # when it was written and that it is a record.
    from services.transcripts import TranscriptService as transcripts
    t = DAY["transcript"]
    db = Path(tmp) / "transcripts.sqlite3"
    transcripts.DB = db
    c = transcripts.db()
    # The desk chat as the index held it that day: renamed from "Sunday Desk" to "Sunday".
    desk = mtoa_config.get("desk.session", "") or t["session"]
    c.execute("insert into sessions values (?, 'mac', ?, ?, ?, ?, 0, 1)",
              (desk, t["title"], homes("{desk_home}/Development/sunday-voice"), t["ts"], t["ts"]))
    c.execute("insert into messages (session, ts, role, text) values (?, ?, 'assistant', ?)",
              (desk, t["ts"], t["text"]))
    c.commit()
    row = transcripts.desk_row(c)
    check("the desk is found by its id though its chat is titled \"Sunday\"",
          bool(mtoa_config.get("desk.session", "")) and bool(row) and row[0] == desk,
          f"desk.session={mtoa_config.get('desk.session', '')!r}, found {row!r}")
    out = subprocess.run([sys.executable, str(HERE / "services" / "transcripts" / "TranscriptService.py"), "search", t["query"]],
                         capture_output=True, text=True, env={**os.environ, "TRANSCRIPTS_DB": str(db)})
    check("a transcript hit says when it was written, by whom, and that it is no source",
          t["shows"] in out.stdout and transcripts.RECORD in out.stdout, out.stdout[-400:] + out.stderr[-300:])


def _offline_gate():
    """The speech gate's code rules: machine text (F) and a fact with nothing behind it goes to the judge (E)."""
    from services.speech_gates import SpeechGateService as speech_gate
    for case in DAY["gate"]:
        if case["expect"] == "F":
            v = asyncio.run(speech_gate.check(case["said"], case["question"], case["tools"], [],
                                              case.get("kind", "reply")))
            check(f"refused as machine text: {case['said'][:60]}", v["rule"] == "F" and v["by"] == "code", str(v))
    check("a fact with no source is never cleared without the judge",
          "E" in speech_gate.prefilter("None so far today. Google is still refusing the outreach mailbox.",
                                       rules=speech_gate.rules_for("reply")))
    check("an acknowledgement alone is cleared without the judge",
          speech_gate.prefilter("I'm on it, and I'll tell you when it's done.",
                                rules=speech_gate.rules_for("reply")) == [])
    check("a lookup that printed its failure is marked failed though it exited 0",
          speech_gate.failed("no indexed chat starts with desk"))
    check("the gate reads a verdict whose JSON broke on a quote in its reason",
          speech_gate._parse('{"verdict": "broken", "rule": "A", "why": "it says "fixing that" without trying"}')
          ["rule"] == "A")
    check("the fallback claims nothing", not re.search(r"\b(?:tried|accounts|working on)\b",
                                                         speech_gate.fallback_line(), re.I))


def _offline_fillers():
    """What covers the wait."""
    from services.speech_gates import SpeechGateService as speech_gate
    # 4:22 PM: what covers the wait is a fixed line that claims nothing, never a status written
    # from his question before anything was checked.
    check("the line said while it looks is a fixed one that claims nothing",
          all(speech_gate.filler_line() in speech_gate.FILLERS for _ in range(6))
          and not any(re.search(r"\b(?:still|done|working|finished|ready|yes|no)\b", f, re.I)
                      for f in speech_gate.FILLERS))
    check("\"I'm still working on that\" goes to the judge as a status, never cleared as an acknowledgement",
          "E" in speech_gate.prefilter("I'm still working on that.", rules=speech_gate.rules_for("reply")))


def offline():
    _offline_spoken()
    _offline_history()

    # 1:17: the folder as the Mac names it, and a failure said in words.
    import importlib.util
    spec = importlib.util.spec_from_file_location("relay", str(HERE / "services" / "relays" / "RelayService.py"))
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    with tempfile.TemporaryDirectory() as tmp:
        relay.LOG = Path(tmp) / "relay.log"
        _offline_relay(relay)
        _offline_desk(tmp)

    _offline_gate()
    _offline_fillers()


def judged(reps: int):
    out = subprocess.run([sys.executable, str(HERE / "services" / "speech_gates" / "__tests__" / "SpeechGateService.test.py"), "--reps", str(reps)],
                         capture_output=True, text=True, timeout=1800)
    lines = [ln for ln in out.stdout.splitlines() if ln.startswith(("PASS", "FAIL"))]
    check(f"the speech gate's judge on every case, {reps} runs each ({len(lines)} cases)", out.returncode == 0,
          "\n      ".join(ln for ln in out.stdout.splitlines() if ln.startswith("FAIL") or ln.startswith("      "))[-3000:])


def live():
    out = subprocess.run([sys.executable, str(HERE / "services" / "relays" / "RelayService.py"), "doctor"], capture_output=True, text=True)
    check("the desk is found on the host", out.returncode == 0, (out.stdout + out.stderr).strip())
    probe = subprocess.run([sys.executable, str(HERE / "services" / "facts" / "FactService.py"), "previews"], capture_output=True, text=True,
                           timeout=120)
    m = re.match(r"(\d+) preview letters went out by email today", probe.stdout)
    check("FactService.py reads today's previews from the database", bool(m), (probe.stdout + probe.stderr)[-400:])
    if not m:
        return
    q = urllib.parse.urlencode({"text": DAY["conversation"][0]["he"]})
    try:
        got = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{os.environ.get('VOICE_PORT', VOICE_PORT_DEFAULT)}/ask?{q}", timeout=100).read())
    except OSError as e:
        got = {"error": str(e)}
    said = got.get("said", "")
    n = int(m.group(1))
    number_said = re.search(rf"\b{n}\b", said) or spoken.words(n).lower() in said.lower() \
        or (n == 0 and re.search(r"\b(?:none|no|zero)\b", said, re.I))
    check(f"the 1:14 question comes back with the database's number ({n})", bool(number_said), json.dumps(got)[:900])
    # The live picture of now is put in front of every question as a lookup of its own; the first
    # tool the session itself ran comes after it.
    ran = [t for t in got.get("tools") or [] if "LivePictureService.py now" not in t]
    check("and its first tool is a live probe, not a transcript search",
          bool(ran) and "TranscriptService.py" not in ran[0], json.dumps(got.get("tools"))[:600])


def replay_main(argv):
    _replay_load()
    offline()
    if "--offline" not in argv:
        judged(3)
    if "--live" in argv:
        live()
    print(f"\n{'all pass' if not failures else str(len(failures)) + ' failed: ' + '; '.join(failures)}")
    return 1 if failures else 0



# ---------------------------------------------------------------- mac-wake

def mac_wake_main():
    _paths()
    import voice_server as V
    import macWakeTestHelpers as fakes

    # (clip, the wake word's probability and level as the Mac reported them, answered?)
    CASES = [
        ("sit-good-girl.wav", 0.681, -21.6, False),          # the dog told to sit
        ("huh-nice-booty.wav", 0.72, -18.8, False),
        ("huh-no-i-didnt.wav", 0.723, -13.9, False),
        ("hello.wav", 0.625, -17.0, False),
        ("sunday-what-time.wav", 0.69, -16.4, True),         # its name in the wake word
        ("sunday-square-root.wav", 0.605, -15.8, True),
        ("yeah-sunday-what-time.wav", 0.641, -33.4, True),   # the wake word read as "Yeah."
    ]

    answered: list = []


    class Answered(Exception):
        pass


    def stop_at_answer(spk):
        """Reached only once a turn is to be answered: stop it there, before any model is asked."""
        answered.append(True)
        raise Answered


    def quiet_answered(loop, context):
        """A turn stopped at its answer is the outcome being tested, not an error."""
        if not isinstance(context.get("exception"), Answered):
            loop.default_exception_handler(context)


    async def said_to_sunday(heard, idle=False):
        return True


    V.followed_up = stop_at_answer
    V.directed = said_to_sunday


    async def replay(name: str, prob: float, level: float) -> tuple:
        """(answered, chimed): whether the turn got as far as an answer, and whether the Mac was
        told to chime."""
        answered.clear()
        ws, run = await fakes.replay(fakes.FakeMac, name, prob, level, poll=0.2)
        ws.inbox.put_nowait(None)
        await run
        V.cubes.discard(ws.session)
        return bool(answered), "speech" in ws.sent


    async def main():
        asyncio.get_running_loop().set_exception_handler(quiet_answered)
        fails = 0
        for name, prob, level, want in CASES:
            got, chimed = await replay(name, prob, level)
            ok = got == want and chimed == want
            fails += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {name}: {'answered' if got else 'not answered'}, "
                  f"{'chimed' if chimed else 'no chime'} (wanted {'both' if want else 'neither'})")
        print("FAILURES:", fails)
        return fails

    return asyncio.run(main())


# ---------------------------------------------------------------- one-answer

def one_answer_main():
    _paths()
    import voice_server as V

    class FakeWS:
        state = V.State.OPEN

        def __init__(self):
            self.msgs = []

        async def send(self, m):
            if isinstance(m, str):
                self.msgs.append(json.loads(m).get("type"))


    def mk(name, ear=False, hw_muted=False):
        s = V.CubeSession(FakeWS())
        s.device, s.ear, s.hw_muted = name, ear, hw_muted
        V.cubes.add(s)
        return s


    def listening(s, ago, named=False, words=False, followup=False):
        """A listen opened `ago` seconds back, as open_mic leaves it, without a detector."""
        s.vad, s.listen_started = object(), time.monotonic() - ago
        s.named, s.words_ok, s.followup, s.barge = named, words, followup, None


    def fresh():
        V.cubes.clear()
        V.arb.cube_woke_at, V.arb.ear_cleared_at, V.arb.ear_dev = -1e9, -1e9, None
        cube, mac = mk("test-cube"), mk("test-mac", ear=True)

        async def went_ahead(word=True, sure=True):
            mac.vad = object()        # what on_wake would open, without the models
        mac.on_wake = went_ahead
        return cube, mac


    async def mac_wake(cube_setup) -> str:
        """What a Mac wake is told while the cube is as cube_setup leaves it: go or standdown."""
        cube, mac = fresh()
        cube_setup(cube)
        await mac.ear_wake(True)
        return next((m for m in mac.ws.msgs if m in ("go", "standdown")), "nothing")


    async def cube_wake(mac_setup) -> tuple:
        """(the cube yields, the Mac is told to stand down) for a cube wake, with the Mac as
        mac_setup leaves it."""
        cube, mac = fresh()
        mac_setup(mac)
        yields = await cube.cube_yields()
        return yields, "standdown" in mac.ws.msgs


    def mac_went_ahead(ago, words=False, followup=False, still_open=True):
        def setup(mac):
            V.arb.ear_dev, V.arb.ear_cleared_at = mac, time.monotonic() - ago
            if still_open:
                listening(mac, ago, named=True, words=words, followup=followup)
        return setup


    async def main():
        fails = 0

        def check(what, got, want):
            nonlocal fails
            ok = got == want
            fails += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {what}: {got} (wanted {want})")

        # The Mac's wake, with the cube as it is.
        check("Mac wake, cube not listening", await mac_wake(lambda c: None), "go")
        check("Mac wake 4.4 s after the cube heard its name and is still waiting for his words",
              await mac_wake(lambda c: listening(c, 4.4, named=True)), "standdown")
        check("Mac wake while the cube takes down words it has cleared, 20 s in",
              await mac_wake(lambda c: listening(c, 20.0, words=True)), "standdown")
        check("Mac wake while a cube's follow-up window holds his words",
              await mac_wake(lambda c: listening(c, 3.0, words=True, followup=True)), "standdown")
        check("Mac wake while a cube woken by a sound listens, no name and no words",
              await mac_wake(lambda c: listening(c, 3.0)), "go")
        check(f"Mac wake {V.EAR_CUBE_LISTENING + 1:.0f} s after the cube heard its name and nothing since",
              await mac_wake(lambda c: listening(c, V.EAR_CUBE_LISTENING + 1, named=True)), "go")

        def muted_listening(c):
            listening(c, 3.0, named=True)
            c.hw_muted = True
        check("Mac wake while a muted cube listens", await mac_wake(muted_listening), "go")

        # The cube's wake, with the Mac as it is: (cube yields, Mac told to stand down).
        check("cube wake, the Mac not listening", await cube_wake(lambda m: None), (False, False))
        check("cube wake 0.5 s after the Mac went ahead, no words there yet",
              await cube_wake(mac_went_ahead(0.5)), (False, True))
        check("cube wake 4 s after the Mac went ahead, still no words there",
              await cube_wake(mac_went_ahead(4.0)), (False, True))
        check("cube wake 4 s after the Mac went ahead, taking down his words",
              await cube_wake(mac_went_ahead(4.0, words=True)), (True, False))
        check("cube wake 4 s after the Mac went ahead, its listen over",
              await cube_wake(mac_went_ahead(4.0, still_open=False)), (False, False))

        V.cubes.clear()
        print("FAILURES:", fails)
        return fails

    return asyncio.run(main())


# ---------------------------------------------------------------- phone

def phone_main():
    _paths()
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

    return asyncio.run(main())


PARTS = {"replay": lambda argv: replay_main(argv),
         "mac-wake": lambda argv: mac_wake_main(),
         "one-answer": lambda argv: one_answer_main(),
         "phone": lambda argv: phone_main()}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in PARTS:
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    sys.exit(PARTS[sys.argv[1]](sys.argv[2:]))
