#!/usr/bin/env python3
"""The conversation in fixtures/oct-15.json as a test: everything that went wrong in it is
checked against the code that keeps it from happening again. It exits 0 only when every check
passes, and deploy-server.sh copies nothing while it doesn't. The times below (1:14, 1:15, ...)
name the fixture's exchanges.

    selftest_replay.py            the code checks, then the speech gate's judge on each case, three times
    selftest_replay.py --offline  the code checks alone: no judge, no network
    selftest_replay.py --live     on the host, after a deploy: the desk is found, the probes read the
                                  database, and the 1:14 question asked of the running server comes
                                  back with the number the database holds
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import history       # noqa: E402
import mtoa_config   # noqa: E402
import nonspeech     # noqa: E402
import spoken        # noqa: E402
from util import VOICE_PORT_DEFAULT  # noqa: E402

DAY = json.loads((HERE / "fixtures" / "oct-15.json").read_text())
failures = []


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
    out = subprocess.run([sys.executable, str(HERE / "spoken.py"), "check"], capture_output=True, text=True)
    check("spoken.py check: the yes-or-no cut, machine text and the spoken form", out.returncode == 0,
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
    import transcripts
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
    out = subprocess.run([sys.executable, str(HERE / "transcripts.py"), "search", t["query"]],
                         capture_output=True, text=True, env={**os.environ, "TRANSCRIPTS_DB": str(db)})
    check("a transcript hit says when it was written, by whom, and that it is no source",
          t["shows"] in out.stdout and transcripts.RECORD in out.stdout, out.stdout[-400:] + out.stderr[-300:])


def _offline_gate():
    """The speech gate's code rules."""
    # The speech gate's code rules: machine text (F) and a fact with nothing behind it goes to the judge (E).
    import speech_gate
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
    import speech_gate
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
    spec = importlib.util.spec_from_file_location("relay", str(HERE / "relay.py"))
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    with tempfile.TemporaryDirectory() as tmp:
        relay.LOG = Path(tmp) / "relay.log"
        _offline_relay(relay)
        _offline_desk(tmp)

    _offline_gate()
    _offline_fillers()


def judged(reps: int):
    out = subprocess.run([sys.executable, str(HERE / "speech_gate.py"), "replay", "--reps", str(reps)],
                         capture_output=True, text=True, timeout=1800)
    lines = [ln for ln in out.stdout.splitlines() if ln.startswith(("PASS", "FAIL"))]
    check(f"the speech gate's judge on every case, {reps} runs each ({len(lines)} cases)", out.returncode == 0,
          "\n      ".join(ln for ln in out.stdout.splitlines() if ln.startswith("FAIL") or ln.startswith("      "))[-3000:])


def live():
    out = subprocess.run([sys.executable, str(HERE / "relay.py"), "doctor"], capture_output=True, text=True)
    check("the desk is found on the host", out.returncode == 0, (out.stdout + out.stderr).strip())
    probe = subprocess.run([sys.executable, str(HERE / "facts.py"), "previews"], capture_output=True, text=True,
                           timeout=120)
    m = re.match(r"(\d+) preview letters went out by email today", probe.stdout)
    check("facts.py reads today's previews from the database", bool(m), (probe.stdout + probe.stderr)[-400:])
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
    ran = [t for t in got.get("tools") or [] if "live.py now" not in t]
    check("and its first tool is a live probe, not a transcript search",
          bool(ran) and "transcripts.py" not in ran[0], json.dumps(got.get("tools"))[:600])


def main(argv):
    offline()
    if "--offline" not in argv:
        judged(3)
    if "--live" in argv:
        live()
    print(f"\n{'all pass' if not failures else str(len(failures)) + ' failed: ' + '; '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
