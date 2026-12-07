#!/usr/bin/env python3
"""JobService.py's job list offline, with a fake Claude and a fake Mac.
Run by path: python3 services/jobs/__tests__/JobService.test.py"""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/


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


def _hook_cases() -> list:
    """The hook's decisions, each as its row below says."""
    def bash(c, cwd="/home/sunday"):
        return {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": cwd}

    return [
        # (call, thread, allowed, a word the reason must hold)
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "t0", True, ""),
        (bash("curl -s https://taylorurl.com | head"), "t0", True, ""),
        (bash('~/voice-assistant/services/relays/RelayService.py ask desk "what emails do I have"'), "t0", True, ""),
        (bash('~/voice-assistant/services/relays/RelayService.py send desk "hold the emails"'), "t0", True, ""),
        (bash("~/voice-assistant/services/pictures/LivePictureService.py weather"), "t0", True, ""),
        (bash("git status && git log --oneline -5"), "t0", True, ""),
        (bash("git diff HEAD~1 -- server/"), "t0", True, ""),
        (bash("gh pr list --state open"), "t0", True, ""),
        (bash("grep -n 'git push' ~/voice-assistant/constants/prompts/system_prompt.md"), "t0", True, ""),
        (bash("echo 'run git commit later' > /tmp/note.txt"), "t0", True, ""),
        (bash("cat > /tmp/draft.md <<'EOF'\ngit push origin main\nrm -rf ~/x\nEOF"), "t0", True, ""),
        (bash("ls ~/Development 2>/dev/null; true"), "t0", True, ""),
        (bash("python3 -c 'print(1)' 2>&1"), "t0", True, ""),
        (bash("rm -f /tmp/old.txt && mv /tmp/a /tmp/b"), "t0", True, ""),
        (bash("sed -i 's/a/b/' /tmp/x.txt"), "t0", True, ""),
        (bash("ssh trenton-mac 'cd ~/Development/x && git log -3'"), "t0", True, ""),
        (bash("ssh trenton-mac ls ~/Development"), "t0", True, ""),
        (bash('~/voice-assistant/services/jobs/JobService.py start --where mac --folder ~/Development/x "fix the menu"'), "t0", True, ""),
        ({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, "t0", True, ""),
        ({"tool_name": "Edit", "tool_input": {"file_path": "/home/sunday/x.py"}}, "t0", False, "editing a file"),
        ({"tool_name": "Write", "tool_input": {"file_path": "/tmp/x"}}, "t0", False, "JobService.py start"),
        ({"tool_name": "MultiEdit", "tool_input": {}}, "", False, "editing a file"),
        ({"tool_name": "NotebookEdit", "tool_input": {}}, "t0", False, "editing a file"),
        (bash("cd ~/Development/x && git commit -am 'fix'"), "t0", False, "git commit"),
        (bash("git push origin develop"), "t0", False, "git push"),
        (bash("git -C ~/x merge feature"), "t0", False, "git merge"),
        (bash("git rebase main"), "t0", False, "git rebase"),
        (bash("git checkout -b fix/menu"), "t0", False, "a new git branch"),
        (bash("gh pr create --fill"), "t0", False, "gh pr create"),
        (bash("gh pr merge 12 --squash"), "t0", False, "gh pr merge"),
        (bash("npm install left-pad"), "t0", False, "npm install"),
        (bash("pip install requests"), "t0", False, "pip install"),
        (bash("python3 -m pip install requests"), "t0", False, "pip install"),
        (bash("./deploy/deploy-server.sh"), "t0", False, "deploy"),
        (bash("bash deploy/deploy-cube.sh cube1"), "t0", False, "deploy"),
        (bash("vercel --prod"), "t0", False, "deploy"),
        (bash("sudo systemctl restart voice-assistant"), "t0", False, "restarting a service"),
        (bash('~/voice-assistant/services/relays/RelayService.py new ~/Development/x "fix the menu"'), "t0", False, "--where mac"),
        (bash('cd ~ && python3 RelayService.py new ~/x "y"'), "t0", False, "--where mac"),
        (bash("sed -i 's/a/b/' ~/voice-assistant/constants/prompts/system_prompt.md"), "t0", False, "an in-place edit"),
        (bash("echo hi > notes.txt"), "t0", False, "writing a file"),
        (bash("echo hi >> ~/.bashrc"), "t0", False, "writing a file"),
        (bash("cat > ~/draft.md <<'EOF'\nhello\nEOF"), "t0", False, "writing a file"),
        (bash("echo x | tee ~/x.txt"), "t0", False, "writing a file"),
        (bash("rm -rf ~/Development/old"), "t0", False, "deleting files"),
        (bash("mv ~/a.txt /tmp/a.txt"), "t0", False, "moving files"),
        (bash("ssh trenton-mac 'cd ~/Development/x && git push'"), "t0", False, "git push over ssh"),
        (bash("ssh -o ConnectTimeout=5 trenton-mac \"rm ~/Desktop/old.pdf\""), "t0", False, "deleting files over ssh"),
        (bash("ssh trenton-mac 'bash -lc \"npm install\"'"), "t0", False, "npm install over ssh"),
        (bash('ssh trenton-mac "~/voice-assistant/services/relays/RelayService.py new ~/x y"'), "t0", False, "over ssh"),
        # the turn budget
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "t1", False, "past its 12-second budget"),
        ({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, "t1", False, "budget"),
        (bash('~/voice-assistant/services/jobs/JobService.py start --folder ~/x "fix the menu"'), "t1", True, ""),
        (bash('cd ~ && python3 ~/voice-assistant/services/jobs/JobService.py list'), "t1", True, ""),
        (bash('JobService.py list && FactService.py voice'), "t1", False, "budget"),
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "t2", True, ""),         # a stale turn: no budget
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "", True, ""),           # no thread: no budget
        (bash("git push"), "job-j3", True, ""),                             # a job session
    ]


def _check_hook(check: _Check):
    """The hook: a table of decisions, then the command itself."""
    tmp, expect, expect_true = check.tmp, check.expect, check.expect_true
    data = tmp / "hookdata"
    (data / "turns").mkdir(parents=True)
    now = 1_000_000.0
    (data / "turns" / "t0.json").write_text(json.dumps({"at": now - 3, "qid": "q1", "heard": "what's up"}))
    (data / "turns" / "t1.json").write_text(json.dumps({"at": now - 20, "qid": "q2", "heard": "fix the menu"}))
    (data / "turns" / "t2.json").write_text(json.dumps({"at": now - 4000, "qid": "q3"}))
    for call, thread, want, word in _hook_cases():
        allowed, reason = check.jobs.hook_decision(call, thread, data, now, 12)
        label = (call.get("tool_input", {}).get("command") or call["tool_name"]).replace("\n", " ")[:58]
        ok = allowed == want and (not word or word in reason)
        expect_true(f"hook {'allows' if want else 'denies'} [{thread or '-'}] {label}", ok,
                    f"allowed={allowed} reason={reason!r}")
    proc = subprocess.run([sys.executable, str(check.jobs.JOBS_FILE), "hook"], capture_output=True, text=True,
                          input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": "/x"}}),
                          env={**os.environ, "SUNDAY_THREAD": ""})
    out = json.loads(proc.stdout or "{}").get("hookSpecificOutput", {})
    expect("hook prints a PreToolUse deny and exits 0",
           (proc.returncode, out.get("hookEventName"), out.get("permissionDecision")), (0, "PreToolUse", "deny"))
    proc = subprocess.run([sys.executable, str(check.jobs.JOBS_FILE), "hook"], capture_output=True, text=True, input="not json")
    expect("hook fails open on garbage", (proc.returncode, proc.stdout), (0, ""))


def _check_words(check: _Check):
    """How jobs are worded."""
    expect = check.expect
    expect("label: hide the overlay", check.jobs.label_for("Hide the game overlay when he's in a fullscreen game."),
           "hiding the game overlay")
    expect("label: check the totals", check.jobs.label_for("Check the Stripe totals for November"), "checking the Stripe totals")
    expect("label: can you fix", check.jobs.label_for("Can you fix the menu on the TaylorURL site"),
           "fixing the menu on the TaylorURL site")
    expect("label: run the tests", check.jobs.label_for("run the tests, then tell me"), "running the tests")
    expect("label: a file name stays whole", check.jobs.label_for("Create a file named done.txt here containing the word "
                                                       "ready, then say it's done."), "creating a file named done.txt")
    t = 5_000_000.0
    recs = [{"status": "running", "label": "hiding the game overlay", "started": t - 240, "where": "pi"},
            {"status": "running", "label": "checking the Stripe totals", "started": t - 10, "where": "pi"}]
    expect("describe two running", check.jobs.describe_jobs(recs, t),
           "Two jobs running: hiding the game overlay, about four minutes in; checking the Stripe totals, "
           "just started.")
    expect("describe running and waiting", check.jobs.describe_jobs(
        recs[:1] + [{"status": "queued", "label": "fixing the menu", "created": t, "where": "mac"}], t),
        "One job running: hiding the game overlay, about four minutes in. One more waiting: fixing the menu "
        "on your Mac.")
    expect("describe none", check.jobs.describe_jobs([], t), "No jobs running.")
    expect("describe last finished", check.jobs.describe_jobs(
        [{"status": "done", "label": "fixing the menu", "ended": t - 600, "where": "pi"}], t),
        "No jobs running. The last one, fixing the menu, finished about ten minutes ago.")
    expect("describe an hour in", check.jobs.since_phrase(3700), "about an hour in")


async def _check_batching(check: _Check):
    """Batching, on its own clock."""
    tmp, work, commands, expect, until = check.tmp, check.work, check.commands, check.expect, check.until
    calls = []

    async def rep(items):
        calls.append([(i["id"], i["kind"]) for i in items])

    d0 = tmp / "batch"
    r0 = check.jobs.JobRunner(d0, rep, here=check.jobs.HERE, batch=0.3, commands=commands)
    a = r0.start("SLEEP=30 a", folder=str(work))
    b = r0.start("SLEEP=30 b", folder=str(work))
    c = r0.start("SLEEP=30 c", folder=str(work))
    await until(lambda: all(r0.live.get(x) and r0.live[x].proc for x in r0.live))
    r0.stop(a["id"], tell=True)
    await asyncio.sleep(0.15)
    r0.stop(b["id"], tell=True)          # within the window of the first: one call
    await asyncio.sleep(0.8)
    r0.stop(c["id"], tell=True)          # long after: a call of its own
    await asyncio.sleep(0.6)
    expect("reports within the window go out in one call", [len(x) for x in calls], [2, 1])
    await r0.close()


async def _check_side_by_side(check: _Check):
    """The cap, the queue and done. Returns the runner, for the sections that go on with it."""
    tmp, work, commands, reports, report = check.tmp, check.work, check.commands, check.reports, check.report
    expect, expect_true, until = check.expect, check.expect_true, check.until
    d1 = tmp / "one"
    (d1 / "turns").mkdir(parents=True)
    (d1 / "turns" / "t0.json").write_text(json.dumps({"at": time.time(), "qid": "q9", "source": "voice",
                                                      "voice": "pass", "heard": "fix all the things"}))
    r = check.jobs.JobRunner(d1, report, here=check.jobs.HERE, batch=0.3, commands=commands, port=18794)
    jobs = [r.start(f"SLEEP=1.2 job {i}", folder=str(work), thread="t0") for i in range(6)]
    st = [j["status"] for j in r.status()]
    expect("all six start at once, none waits", (st.count("running"), st.count("queued")), (6, 0))
    expect("ids are short and speakable", [j["id"] for j in jobs], ["j1", "j2", "j3", "j4", "j5", "j6"])
    expect("the question is tied to the job", (jobs[0]["qid"], jobs[0]["asked"]), ("q9", "fix all the things"))
    tf = d1 / "turns" / "job-j1.json"
    tj = json.loads(tf.read_text()) if tf.exists() else {}
    expect("the job's turn file copies the question, stamped now",
           (tj.get("qid"), tj.get("heard"), tj.get("voice"), abs(tj.get("at", 0) - time.time()) < 5),
           ("q9", "fix all the things", "pass", True))
    await until(lambda: all(j["status"] == "done" for j in r.status() if j["id"] in {x["id"] for x in jobs}), 15)
    recs = {j["id"]: j for j in r.status()}
    expect("all six finished", sorted(j["status"] for j in recs.values()), ["done"] * 6)
    overlap = max(sum(1 for o in recs.values() if o["started"] <= x["started"] < o["ended"]) for x in recs.values())
    expect("all six ran side by side", overlap, 6)
    expect("the job's result is its last words", recs["j1"]["result"], "I finished the job.")
    expect("its turn file is gone once it ends", tf.exists(), False)
    await until(lambda: sum(len(x) for x in reports) >= 6, 5)
    done_items = [i for batch in reports for i in batch if i["kind"] == "done"]
    expect("every job reported once", sorted(i["id"] for i in done_items), [f"j{i}" for i in range(1, 7)])
    expect_true("finishing together is one report", len(reports) <= 3, f"{len(reports)} calls")
    expect("an item says who asked and what", sorted(done_items[0].keys()),
           ["asked", "created", "id", "kind", "label", "qid", "source", "started", "task", "text", "where"])
    return r


async def _check_change_and_news(check: _Check, r):
    """A change of course, and a job's one piece of news."""
    work, reports, expect, expect_true, until = check.work, check.reports, check.expect, check.expect_true, check.until
    reports.clear()
    j = r.start("SLEEP=1.5 bake the bread", folder=str(work))
    await until(lambda: r.live.get(r._find(j["id"])["n"]) and r.live[r._find(j["id"])["n"]].proc)
    await asyncio.sleep(0.3)
    r.change(j["id"], "use the banana recipe")
    await until(lambda: r.get(j["id"])["status"] != "running", 10)
    expect_true("a change reaches the running session and shapes its result",
                "banana" in (r.get(j["id"])["result"] or ""), repr(r.get(j["id"])))

    reports.clear()
    j = r.start("SLEEP=2 look into it", folder=str(work))
    await until(lambda: r.get(j["id"])["status"] == "running")
    r.news(j["id"], "The totals are off by forty dollars.")
    try:
        r.news(j["id"], "And another thing.")
        second = "taken"
    except ValueError as e:
        second = "refused" if "already" in str(e) else str(e)
    expect("one piece of news per job", second, "refused")
    await until(lambda: r.get(j["id"])["status"] == "done", 10)
    try:
        r.news(j["id"], "Late word.")
        late = "taken"
    except ValueError:
        late = "refused"
    expect("no news once it has finished", late, "refused")
    await until(lambda: any(i["kind"] == "done" and i["id"] == j["id"] for b in reports for i in b), 5)
    kinds = [i["kind"] for b in reports for i in b if i["id"] == j["id"]]
    expect("the news is said, and before the result", kinds, ["news", "done"])


async def _check_stop_and_failures(check: _Check, r):
    """Stopping a job, and how a failed one is said."""
    work, reports, expect, expect_true, until = check.work, check.reports, check.expect, check.expect_true, check.until
    reports.clear()
    j = r.start("SLEEP=30 a long one", folder=str(work))
    await until(lambda: r.live.get(r._find(j["id"])["n"]) and r.live[r._find(j["id"])["n"]].proc)
    proc = r.live[r._find(j["id"])["n"]].proc
    got = r.stop("latest")
    expect("stop latest stops the running job", (got["id"], got["status"]), (j["id"], "stopped"))
    await until(lambda: proc.returncode is not None, 10)
    expect_true("its session is ended", proc.returncode is not None)
    try:
        r.change(j["id"], "too late")
        ch = "taken"
    except ValueError:
        ch = "refused"
    expect("a stopped job takes no change", ch, "refused")
    await asyncio.sleep(0.5)
    expect("a stop he asked for isn't said again", [i for b in reports for i in b], [])
    q1 = r.start("SLEEP=0.1 waits", folder=str(work))
    expect("a job with a slot free runs at once", q1["status"], "running")
    j = r.start("CRASH", folder=str(work), label="checking the crash")
    await until(lambda: r.get(j["id"])["status"] != "running", 10)
    g = r.get(j["id"])
    expect("a session that dies fails with a plain reason", (g["status"], g["error"].split(":")[0]),
           ("failed", "auth"))
    await until(lambda: any(i["id"] == j["id"] for b in reports for i in b), 5)
    said = [i["text"] for b in reports for i in b if i["id"] == j["id"]]
    expect("and is said in plain words", said, ["Checking the crash couldn't run, because I couldn't sign in."])
    j = r.start("LIMIT", folder=str(work), label="checking the limit")
    await until(lambda: r.get(j["id"])["status"] != "running", 10)
    expect("a usage limit is told apart: the job waits for it to reset",
           (r.get(j["id"])["status"], r.get(j["id"])["progress"]), ("queued", check.jobs.LIMIT_WAITING))
    r.stop(j["id"])


async def _check_routes(check: _Check, r):
    """The routes."""
    work, expect, expect_true, until = check.work, check.expect, check.expect_true, check.until
    out = await r.handle("/health", {})
    expect("other paths are left to the server", out, None)
    code, body = await r.handle("/jobs/start", {"task": ["SLEEP=2 tidy the notes"], "where": ["pi"],
                                                "folder": [str(work)], "thread": ["t0"]})
    expect("/jobs/start starts", (code, body["ok"], body["job"]["status"]), (200, True, "running"))
    await until(lambda: r.live.get(r._find(body["job"]["id"])["n"]) and r.live[r._find(body["job"]["id"])["n"]].proc)
    expect_true("/jobs/start says what started", body["said"].startswith(f"Started {body['job']['id']} on the Pi"),
                body["said"])
    # A missing folder inside one that exists is made by the job (start() runs it in the
    # parent); one with nothing under / to stand in is refused.
    code, body2 = await r.handle("/jobs/start", {"task": "x", "folder": "/nope-sunday-selftest/a"})
    expect("/jobs/start refuses a folder the Pi doesn't have", (code, body2["ok"]), (400, False))
    code, body2 = await r.handle("/jobs", {})
    expect_true("/jobs lists and describes", code == 200 and body2["describe"] and body2["jobs"], repr(body2)[:200])
    code, body2 = await r.handle("/jobs", {"id": body["job"]["id"]})
    expect("/jobs?id= gets one", (code, body2["job"]["id"]), (200, body["job"]["id"]))
    code, body2 = await r.handle("/jobs/stop", {"id": "j99"})
    expect("/jobs/stop of no such job", code, 404)
    code, body2 = await r.handle("/jobs/news", {"id": body["job"]["id"], "text": "Halfway there."})
    expect("/jobs/news", (code, body2.get("ok")), (200, True))
    code, body2 = await r.handle("/jobs/change", {"id": "latest", "words": ""})
    expect("/jobs/change with nothing to say", code, 400)
    code, body2 = await r.handle("/jobs/done", {"id": body["job"]["id"], "text": "x"})
    expect("/jobs/done is for Mac jobs only", code, 400)
    code, body2 = await r.handle("/jobs/bogus", {})
    expect("/jobs/<unknown> is a 404", code, 404)


async def _check_command_lines(check: _Check, r):
    """The real command lines (built, never run)."""
    expect, expect_true = check.expect, check.expect_true
    rec = r.get("j1")
    argv = r._pi_argv(rec)
    expect_true("the Pi job runs claude headless in stream-json",
                argv[:2] == ["claude", "-p"] and argv[argv.index("--input-format") + 1] == "stream-json"
                and argv[argv.index("--output-format") + 1] == "stream-json" and "--verbose" in argv
                and argv[argv.index("--permission-mode") + 1] == "bypassPermissions"
                and argv[argv.index("--setting-sources") + 1] == ""
                and argv[argv.index("--model") + 1] == check.jobs.JOB_MODEL, argv)
    settings = json.loads(Path(argv[argv.index("--settings") + 1]).read_text())
    hook_cmd = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    expect_true("with action_gate in front of its commands",
                settings["hooks"]["PreToolUse"][0]["matcher"] == "Bash" and hook_cmd.endswith("ActionGateService.py hook"),
                hook_cmd)
    prompt = r._pi_prompt(r._find("j1"))
    expect_true("its prompt has the news command and the spoken ending",
                "JobService.py news j1" in prompt and "plain sentences" in prompt, prompt[:300])
    expect("the voice hook entry matches every tool", check.jobs.voice_hook()["matcher"], "*")
    await r.close()


async def _check_mac(check: _Check) -> tuple:
    """Mac jobs, with a fake helper and a fake relay. Returns their data folder and the job left
    with the desk, for the restart."""
    tmp, commands, relay_log, reports, report = check.tmp, check.commands, check.relay_log, check.reports, check.report
    expect, expect_true, until = check.expect, check.expect_true, check.until
    reports.clear()
    d2 = tmp / "mac"
    rm = check.jobs.JobRunner(d2, report, here=check.jobs.HERE, batch=0.2, commands=commands)
    code, body = await rm.handle("/jobs/start", {"task": "NOFOLDER fix it", "where": "mac", "folder": "~/nope",
                                                 "wait": "5"})
    expect("a Mac folder that isn't there comes back to the caller",
           (code, body["ok"], "no folder" in body.get("error", "")), (200, False, True))
    await asyncio.sleep(0.4)
    expect("and is not said again later", [i for b in reports for i in b], [])
    code, body = await rm.handle("/jobs/start", {"task": "fix the menu", "where": "mac",
                                                 "folder": "~/Development/site", "wait": "5"})
    mj = body["job"]["id"]
    expect("a Mac job the desk takes is running", (body["ok"], body["job"]["status"]), (True, "running"))
    await until(lambda: rm.get(mj)["how"] == "desk")
    expect("its folder is the Mac's", rm.get(mj)["folder"], "/Users/owner/Development/site")
    rm.change(mj, "make it blue")

    # The fake relay creates its log and writes the line into it afterwards, so waiting on the
    # file being there can read it while it is still empty, or mid-line - which is a real wait on
    # a loaded Pi, where a process can be off the cores for tens of milliseconds between the two.
    # This case is the one that failed the deploy at 20:09 on 6 December and rolled the release
    # back, and it fails this way for good whenever the fake is held up between opening the file
    # and writing to it. Wait on a line that parses instead.
    def relay_sent():
        try:
            return [json.loads(x) for x in relay_log.read_text().splitlines() if x.strip()]
        except (OSError, ValueError):
            return []

    await until(relay_sent, 5)
    sent = relay_sent()
    expect_true("a change to a desk job goes through RelayService.py send",
                sent and sent[0][0] == "send" and "make it blue" in sent[0][1] and mj in sent[0][1], sent)
    code, body = await rm.handle("/jobs/done", {"id": mj, "text": "The menu is fixed and live."})
    expect("the desk's answer lands through /jobs/done", (code, rm.get(mj)["status"]), (200, "done"))
    code, body = await rm.handle("/jobs/done", {"id": mj, "text": "again"})
    expect("a second answer isn't taken", code, 400)
    await until(lambda: any(i["id"] == mj for b in reports for i in b), 5)
    said = [(i["kind"], i["text"]) for b in reports for i in b if i["id"] == mj]
    expect("and is said once, by the job list", said, [("done", "The menu is fixed and live.")])
    code, body = await rm.handle("/jobs/start", {"task": "HEADLESS SLEEP=0.2 update the copy", "where": "mac",
                                                 "folder": "~/Development/site"})
    hj = body["job"]["id"]
    await until(lambda: rm.get(hj)["status"] != "running", 10)
    expect("with the desk closed it runs headless and its result comes back",
           (rm.get(hj)["how"], rm.get(hj)["status"], rm.get(hj)["result"]), ("headless", "done", "I finished the job."))
    # a desk job, then a restart: still the desk's, and its answer is still taken
    code, body = await rm.handle("/jobs/start", {"task": "write the proposal", "where": "mac",
                                                 "folder": "~/Development/site", "wait": "5"})
    dj = body["job"]["id"]
    await until(lambda: rm.get(dj)["how"] == "desk")
    await rm.close(flush=False)
    return d2, dj


async def _check_restart(check: _Check, d2: Path, dj: str):
    """Persistence and restart recovery."""
    tmp, work, commands, reports, report = check.tmp, check.work, check.commands, check.reports, check.report
    expect, until = check.expect, check.until
    reports.clear()
    d3 = tmp / "restart"
    ra = check.jobs.JobRunner(d3, report, max_jobs=1, here=check.jobs.HERE, batch=0.2, commands=commands)
    long = ra.start("SLEEP=60 the long one", folder=str(work), label="running the long one")
    waiting = ra.start("SLEEP=0.1 the next one", folder=str(work))
    await until(lambda: ra.live.get(ra._find(long["id"])["n"]) and ra.live[ra._find(long["id"])["n"]].proc)
    expect("with one slot the second waits", ra.get(waiting["id"])["status"], "queued")
    await ra.close(flush=False)          # the server goes down with both on the list
    rb = check.jobs.JobRunner(d3, report, max_jobs=1, here=check.jobs.HERE, batch=0.2, commands=commands)
    g = rb.get(long["id"])
    expect("a job left running is picked back up on restart", (g["status"], g["cut"], g["resumes"]),
           ("running", "the server restarted while it ran", 1))
    await until(lambda: rb.get(waiting["id"])["status"] == "done", 10)
    expect("and finishes on its own session", (rb.get(long["id"])["status"], rb.get(long["id"])["result"]),
           ("done", "I finished the job."))
    expect("a job left waiting starts after the restart", rb.get(waiting["id"])["status"], "done")
    await until(lambda: any(i["id"] == long["id"] for b in reports for i in b), 5)
    await asyncio.sleep(0.4)
    cut = [i for b in reports for i in b if i["id"] == long["id"]]
    expect("and only its end is said, once", [(i["kind"], i["text"]) for i in cut],
           [("done", "I finished the job.")])
    await rb.close()
    reports.clear()
    rc = check.jobs.JobRunner(d3, report, max_jobs=1, here=check.jobs.HERE, batch=0.2, commands=commands)
    await asyncio.sleep(0.5)
    expect("a second restart says nothing again", [i for b in reports for i in b], [])
    expect("the list survives restarts", sorted(j["id"] for j in rc.status()), ["j1", "j2"])
    await rc.close()
    rd = check.jobs.JobRunner(d2, report, here=check.jobs.HERE, batch=0.2, commands=commands)
    expect("a desk job is still the desk's after a restart", rd.get(dj)["status"], "running")
    code, _ = await rd.handle("/jobs/done", {"id": dj, "text": "The proposal is in your drafts."})
    await until(lambda: any(i["id"] == dj for b in reports for i in b), 5)
    expect("and its answer is taken when it comes", (code, rd.get(dj)["status"]), (200, "done"))
    await rd.close()


async def _run_checks(check: _Check) -> None:
    _check_hook(check)
    _check_words(check)
    await _check_batching(check)
    r = await _check_side_by_side(check)
    await _check_change_and_news(check, r)
    await _check_stop_and_failures(check, r)
    await _check_routes(check, r)
    await _check_command_lines(check, r)
    d2, dj = await _check_mac(check)
    await _check_restart(check, d2, dj)


def selftest(jobs) -> int:
    """All of the jobs module given, offline."""
    import shutil
    check = _Check(jobs)
    try:
        asyncio.run(_run_checks(check))
    finally:
        shutil.rmtree(check.tmp, ignore_errors=True)
    print("selftest:", "passed" if not check.fails else f"{check.fails} failed")
    return 1 if check.fails else 0


if __name__ == "__main__":
    import logging
    from services.jobs import JobService as jobs
    logging.basicConfig(level=logging.WARNING)
    sys.exit(selftest(jobs))
