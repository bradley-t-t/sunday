"""What the job list's tests share: a fake Claude, a fake Mac, a scratch folder and the count of what failed."""

import asyncio
import json
import sys
import time
from pathlib import Path

FAKE_CLAUDE = r'''
import json, queue, re, sys, threading, time
q = queue.Queue()
def reader():
    for line in sys.stdin:
        q.put(line)
    q.put(None)
threading.Thread(target=reader, daemon=True).start()
def out(**m):
    print(json.dumps(m), flush=True)
out(type="system", subtype="init", session_id="fake-session")
while True:
    line = q.get()
    if line is None:
        break
    if not line.startswith("{"):
        continue                        # a token preamble
    m = json.loads(line)
    if m.get("type") != "user":
        continue
    text = m["message"]["content"]
    out(type="user", isReplay=True, message=m["message"])
    if "CRASH" in text:
        print("Error: not logged in", file=sys.stderr, flush=True)
        sys.exit(3)
    secs = 0.05 if "was cut off partway" in text else float((re.search(r"SLEEP=([\d.]+)", text) or [0, "0.05"])[1])
    out(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash",
        "input": {"command": "sleep", "description": "Working on it"}}]})
    end, extra, interrupted = time.time() + secs, [], False
    while time.time() < end:
        try:
            l = q.get(timeout=max(0.01, end - time.time()))
        except queue.Empty:
            break
        if l is None:
            sys.exit(0)
        mm = json.loads(l)
        if mm.get("type") == "control_request":
            interrupted = True
            break
        if mm.get("type") == "user":
            extra.append(mm)
    for mm in extra:                    # taken in at the tool boundary, as Claude Code does
        out(type="user", isReplay=True, message=mm["message"])
    if interrupted:
        out(type="result", subtype="error_during_execution", is_error=True, result="")
        continue
    if "LIMIT" in text:
        out(type="result", subtype="success", is_error=True, result="Claude AI usage limit reached")
        continue
    got = " ".join(mm["message"]["content"].split("]", 1)[-1].split("\n")[0].strip() for mm in extra)
    out(type="assistant", message={"content": [{"type": "text", "text": "Done."}]})
    out(type="result", subtype="success", is_error=False, session_id="fake-session",
        result="I finished the job." + (f" With the change: {got}" if got else ""))
'''

FAKE_MAC_START = r'''
import json, sys, time
spec = json.loads(sys.argv[1])
task = spec["task"]
def emit(**e):
    print(json.dumps(e), flush=True)
if "NOFOLDER" in task:
    emit(event="folder", ok=False, folder=spec["folder"], why="no_folder", detail="there is no folder " + spec["folder"] + " on the Mac")
    sys.exit(0)
time.sleep(0.1)
emit(event="folder", ok=True, folder="/Users/owner/" + spec["folder"].lstrip("~/"))
if "HEADLESS" in task:
    emit(event="not_live", folder=spec["folder"], ssh="mac", prompt=task + " (headless brief)")
else:
    emit(event="desk")
'''


class _Check:
    """What the selftest's sections share: a scratch folder, the fakes the jobs run, what was
    reported, and the count of what failed."""

    def __init__(self, jobs):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="jobs-selftest-"))
        self.jobs = jobs        # the module under test
        self.fails = 0
        fake = tmp / "fake_claude.py"
        fake.write_text(FAKE_CLAUDE)
        fake_mac = tmp / "fake_mac_start.py"
        fake_mac.write_text(FAKE_MAC_START)
        relay_log = tmp / "relay_calls.jsonl"
        fake_send = tmp / "fake_send.py"
        # Written under `with`, so the line is on disk when the fake exits rather than whenever
        # the interpreter gets round to flushing it.
        fake_send.write_text(f"import json, sys\nwith open({str(relay_log)!r}, 'a') as f:\n"
                             f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n")
        work = tmp / "work"
        work.mkdir()
        commands = {"pi": lambda rec: [sys.executable, str(fake)],
                    "mac_start": lambda rec: [sys.executable, str(fake_mac), json.dumps({"task": rec["task"],
                                                                                         "folder": rec["folder"]})],
                    "mac_session": lambda rec, ev: [sys.executable, str(fake)],
                    "relay_send": lambda rec, msg: [sys.executable, str(fake_send), "send", msg],
                    "mac_tell": lambda rec, msg: [sys.executable, str(fake_send), "tell", msg],
                    "judge": lambda prompt: [sys.executable, "-c", "print('{\"done\": true, \"missing\": \"\"}')"]}
        self.tmp, self.work, self.relay_log, self.commands = tmp, work, relay_log, commands
        self.reports = []

    def expect(self, name, got, want):
        ok = got == want
        self.fails += not ok
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f": got {got!r}, wanted {want!r}"))

    def expect_true(self, name, cond, detail=""):
        self.fails += not cond
        print(("ok    " if cond else "FAIL  ") + name + ("" if cond else f": {detail}"))

    async def report(self, items):
        self.reports.append(items)

    @staticmethod
    async def until(cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            await asyncio.sleep(0.02)
        return False


def selftest(jobs, run_checks) -> int:
    """The sections `run_checks` runs, on the jobs module given, offline."""
    import shutil
    check = _Check(jobs)
    try:
        asyncio.run(run_checks(check))
    finally:
        shutil.rmtree(check.tmp, ignore_errors=True)
    print("selftest:", "passed" if not check.fails else f"{check.fails} failed")
    return 1 if check.fails else 0
