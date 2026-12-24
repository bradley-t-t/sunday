#!/usr/bin/env python3
"""Sunday's job list: long work that runs in the background while he keeps talking.

A spoken turn has to start answering within a couple of seconds, so real work - a change to
one of his sites, a fix, research, a pile of checks - is never done inside the turn. The turn
starts a job, says in one sentence what started, and is over. Every job runs at once from the
moment it is asked for, and what it found is said as a late answer when it lands. He can ask
what is running, change a job's course, or stop it, by voice.

    JobService.py start [--where pi|mac] [--folder <path>] [--label "<a few words>"] "<task>"
    JobService.py list                              what is running, waiting and finished lately
    JobService.py resume [<id|latest>] ["<his words>"]  pick a job that failed or was stopped back up
    JobService.py pickup                            the work pickup: what ops/work-pickup.py runs every 2 minutes
    JobService.py stop <id|latest>
    JobService.py change <id|latest> "<his words>"  passed into the running work, which adapts
    JobService.py news <id> "<one sentence>"        a job's one word to him before it is done
    JobService.py done <id> ["<what it says>"]      a Mac job reporting its end (text on stdin if absent)
    JobService.py failed <id> ["<why>"]
    JobService.py hook                              the PreToolUse hook (below)

The commands talk to the voice server at 127.0.0.1:$VOICE_PORT (8794), which holds the one
JobRunner, and pass SUNDAY_THREAD along so a job is tied to the question that started it.

Where the work runs
  pi   A headless Claude Code session on this Pi, in the job's folder, in stream-json mode so a
       change of course can be written into it while it works: Claude Code queues a message
       sent mid-turn and hands it to the model at the next tool boundary, inside the same turn
       (--replay-user-messages echoes each message as it is taken in, which is how the runner
       knows a change has been seen before it calls the job finished). It runs behind
       ActionGateService.py, which judges whatever it sends, pays or deletes by the question that
       started the job: that question's turn file is copied to the job's own
       (turns/job-<id>.json) when the job is asked for, and kept fresh while it runs, because a
       job an hour in is still answering that question.
  mac  RelayService.py's `new` path, driven piece by piece from a helper process (RelayService.py is never
       imported into the server: it takes over SIGTERM on import). The folder is mapped to the
       Mac's and checked, then the brief goes into the live desk chat, which runs it in a
       background agent; with the desk not open, a headless session runs it on the Mac,
       streamed back over ssh like a Pi job. Unlike RelayService.py new, the desk posts its answer to
       this list (`JobService.py done <id>` over ssh) instead of reading it aloud, and the headless
       run's answer comes back in its own stream, so a Mac job's result is said once, from here.

Everything is kept in data/jobs.sqlite3. Work cut off partway is picked back up, not dropped: a
job left running when the server stopped (a restart, a deploy, a job restarting the server to
load its own fix) carries on when it starts again, on its own Claude session (--resume), told
it was cut off and to check what is done before it goes on; so does one whose session died
with an error. Nothing is said about the pickup: he hears the job's end. A job is said to have
failed only once it has been cut off RESUMES times (3). One the usage limit stopped waits for
it to reset and carries on, tried every half hour for twelve hours from when it was asked. One
left waiting starts when the server does; one the desk on the Mac has is still the desk's, and
its answer is taken whenever it comes. Every two minutes the work pickup (ops/work-pickup.py
calling /jobs/sweep) picks up a job whose work went missing without a word, starts what is
due, and says again a job's end that never reached him.

What he hears goes through `report(items)`, the server's own coroutine, which says the items
as late answers. Items that come within 15 seconds of each other arrive in one call, so two
jobs finishing together are one thing to say. Each item is {"id", "asked", "task", "label",
"where", "kind": done|failed|news|stopped, "text"}; "text" is what to say (a job's own last
words, or a plain line for a failure). A job gets one piece of news at most, and none once it
has finished. A stop he asked for is answered by the turn that stopped it, so it is not
reported again unless the caller asks (tell=1).

The hook keeps spoken turns short. It runs before each tool call of the voice sessions and
refuses, with a reason the model reads, anything that is real work: editing files, git commits,
pushes, merges, rebases and new branches, opening or merging pull requests, installing
packages, deploys and releases, restarting services, `RelayService.py new` (that is `JobService.py start
--where mac`), in-place edits, writes, moves and deletions outside /tmp and the scratch folder,
and any of those run on another machine over ssh. A spoken turn has no time limit unless
VOICE_TURN_BUDGET sets one (seconds); past it, every tool but JobService.py is refused. The refusal
is Claude Code's PreToolUse JSON deny (hookSpecificOutput.permissionDecision "deny" with a
permissionDecisionReason, exit 0), which holds under bypassPermissions and reaches the model
as the tool's result. The hook imports only the standard library, JobHookService.py, ShellWorkUtility.py,
ServerConstants.py, FileUtility.py and EnvironmentUtility.py, touches no
network, and lets the call through on any error of its own.

In the job sessions the same hook refuses one thing only: a change to the running copy on this
Pi (~/voice-assistant, ~/sunday-phone) or the autodeploy's checkout (~/voice-src), which the next
release overwrites. A job works in a clone of the project, lands it, releases it and checks it
live.
"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from services.jobs.JobHookService import HERE, JOBS_FILE, hook, hook_decision, voice_hook  # noqa: F401

# The hook runs before every tool call of every voice turn, so it returns here, before the rest
# of this file (asyncio, sqlite3 and the job runner) is even imported: about 80 ms on the Pi.
if (__name__ == "__main__" and sys.argv[1:2] == ["hook"]) or \
        (os.environ.get("SUNDAY_JOBS_HOOK") == "1" and sys.argv[:1] == ["-c"]):
    sys.exit(hook())


import asyncio  # noqa: E402
import signal  # noqa: E402

from services.jobs.JobCLIService import cli, mac_helper, mac_tell  # noqa: E402
from services.jobs.JobMacService import JobMac  # noqa: E402
from services.jobs.JobPickupService import JobPickup  # noqa: E402
from services.jobs.JobReportService import JobReports  # noqa: E402
from services.jobs.JobRouteService import JobRoutes  # noqa: E402
from services.jobs.JobSessionService import JobSession  # noqa: E402
from services.jobs.JobSteerService import JobSteer  # noqa: E402
from services.jobs.JobStoreService import JobStore  # noqa: E402
from services.jobs.JobTurnService import JobTurns  # noqa: E402
from constants.jobs.JobConfig import PORT, ACTIVE, JOB_MODEL, LIMIT_WAITING, MAC_HOURS, RECENT, log  # noqa: E402, F401
from services.jobs.JobProcessService import _Live, _claude_env, _signal_group  # noqa: E402, F401
from utils.jobs.JobPhraseUtility import describe_jobs, failure_line, label_for, since_phrase  # noqa: E402, F401


class JobRunner:
    """The job list, inside the voice server's event loop. `report` is the server's
    `async def report(items: list[dict])`, which says them as late answers."""

    def __init__(self, data_dir, report, max_jobs: int | None = None, here=HERE, *, port: int | None = None,
                 python: str = sys.executable, model: str | None = None, batch: float = 15.0,
                 commands: dict | None = None):
        self.data = Path(data_dir)
        self.data.mkdir(parents=True, exist_ok=True)
        # No cap by default: every job starts the moment it is asked for. A cap (a test's) makes
        # the rest wait their turn, first in, first out.
        self.max_jobs = None if max_jobs is None else max(1, int(max_jobs))
        self.here = Path(here)
        self.port = int(port if port is not None else PORT)
        self.python = python
        self.model = model or JOB_MODEL
        self.live: dict = {}
        self._tasks: set = set()
        self._booted = False
        self._closed = False
        self._waker = None             # the wake-up for the soonest held job
        self._wake_at = 0.0
        self.store = JobStore(self.data)
        self.db = self.store.db
        self.turn_files = JobTurns(self.data / "turns")
        self.reports = JobReports(self.store, report, batch, self._spawn)
        self.pickup = JobPickup(self)
        self.commands: dict = {}       # shared with the session and the Mac, whose own ones fill it
        self.session = JobSession(self.store, self.commands, self._spawn, finish=self._finish,
                                  requeue=self.pickup.requeue, hold_for_limit=self.pickup.hold_for_limit,
                                  write_turn=self.turn_files.write_turn, data=self.data, here=self.here,
                                  python=self.python, model=self.model)
        self.mac = JobMac(self.store, self.commands, self._spawn, self.session, finish=self._finish, here=self.here,
                          port=self.port, python=self.python)
        self.commands.update({"pi": self.session.pi_argv, "mac_start": self.mac.start_argv,
                              "mac_session": self.mac.session_argv, "relay_send": self.mac.relay_send_argv,
                              "mac_tell": self.mac.tell_argv, "judge": self.session.judge_argv, **(commands or {})})
        self.steer = JobSteer(self)
        self.routes = JobRoutes(self)
        self.pickup.recover()
        try:
            asyncio.get_running_loop()
            self._boot()
        except RuntimeError:
            pass        # booted by the first call made from inside the loop

    def _row(self, n: int):
        return self.store.row(n)

    def _update(self, n: int, **fields):
        self.store.update(n, **fields)

    def _rec(self, row) -> dict:
        return self.store.rec(row)

    def _find(self, which: str, running_only: bool = False):
        return self.store.find(which, running_only)

    def _write_turn(self, row, turn: dict | None = None):
        self.turn_files.write_turn(row, turn)

    def _pi_argv(self, rec: dict) -> list:
        return self.session.pi_argv(rec)

    def _pi_prompt(self, row) -> str:
        return self.session.pi_prompt(row)

    def get(self, which: str) -> dict | None:
        return self.store.get(which)

    def for_question(self, qid: str) -> bool:
        return self.store.for_question(qid)

    def status(self) -> list:
        return self.store.status()

    def stop(self, which: str = "latest", tell: bool = False) -> dict:
        return self.steer.stop(which, tell)

    def change(self, which: str, words_: str, thread: str = "") -> dict:
        return self.steer.change(which, words_, thread)

    def news(self, which: str, text: str) -> dict:
        return self.steer.news(which, text)

    async def handle(self, path: str, query: dict):
        return await self.routes.handle(path, query)

    def describe(self) -> str:
        return describe_jobs(self.status())

    def _spawn(self, coro):
        t = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._task_done)
        return t

    def _task_done(self, t):
        self._tasks.discard(t)
        if not t.cancelled() and (e := t.exception()) is not None:
            name = getattr(t.get_coro(), "__qualname__", t.get_name())
            log.error("the background task %s failed", name, exc_info=e)

    def start(self, task: str, where: str = "pi", folder: str = "", asked: str = "", qid: str = "",
              thread: str = "", label: str = "", source: str = "") -> dict:
        """Put a job on the list and return its record at once; it starts when a slot is free. `source`
        ("phone") is kept with the job so its report still goes there after a restart."""
        self._ensure_boot()
        task = (task or "").strip()
        where = (where or "pi").strip().lower()
        if not task:
            raise ValueError("nothing to do: the task is empty")
        if where not in ("pi", "mac"):
            raise ValueError("where is pi or mac")
        if where == "pi":
            folder = os.path.abspath(os.path.expanduser(folder or str(Path.home())))
            if not os.path.isdir(folder):
                # A folder the work is to make ("in /tmp/new, create..."): the job runs in the
                # nearest folder that exists, and its task still names the one it makes.
                parent = Path(folder)
                while not parent.is_dir() and parent != parent.parent:
                    parent = parent.parent
                if not parent.is_dir() or str(parent) == "/":
                    raise ValueError(f"there is no folder {folder} on the Pi, so nothing was started; pass one that exists")
                if folder not in task:
                    task = f"{task} (in the folder {folder}, which doesn't exist yet: make it)"
                folder = str(parent)
        elif not folder.strip():
            raise ValueError("a Mac job needs --folder, the project's folder on the Mac")
        # The question behind it, as it stands now: by the time a queued job runs, the voice
        # thread's turn file belongs to some later question.
        turn = self.turn_files.turn_of(thread)
        if qid and turn.get("qid") and turn.get("qid") != qid:
            turn = {}
        turn = dict(turn) or {"source": source or "unknown", "qid": qid, "heard": asked}
        turn["asked_at"] = turn.get("at") or time.time()
        asked = asked or turn.get("heard", "") or ""
        qid = qid or turn.get("qid", "") or ""
        jid, now = self.store.new_id(), time.time()
        cur = self.db.execute(
            'insert into jobs (id, qid, asked, task, label, "where", folder, thread, status, created, updated, turn) '
            "values (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)",
            (jid, qid, asked, task, (label or "").strip() or label_for(task), where, folder.strip(), thread, now, now,
             json.dumps(turn)))
        n = cur.lastrowid
        log.info("job %s asked for (%s, %s): %s", jid, where, folder, task[:160])
        self._pump()
        return self._rec(self._row(n))

    def _pump(self):
        """Start waiting jobs, oldest first, while there are free slots. One held back for a
        while (retry_at: the usage limit, a session that just died) waits until then."""
        if self._closed:
            return
        running = self.store.running()
        while self.max_jobs is None or running < self.max_jobs:
            row = self.db.execute("select * from jobs where status = 'queued' and retry_at <= ? order by n limit 1",
                                  (time.time(),)).fetchone()
            if not row:
                break
            self._launch(row)
            running += 1
        self._wake_for_held()

    def _wake_for_held(self):
        """One wake-up for the soonest job held back, so it starts on time even when nothing
        else happens (after a restart too, since the hold is on disk)."""
        nxt = self.db.execute("select min(retry_at) from jobs where status = 'queued' and retry_at > ?",
                              (time.time(),)).fetchone()[0]
        if not nxt or (self._waker is not None and not self._waker.done() and self._wake_at <= nxt):
            return
        if self._waker is not None and not self._waker.done():
            self._waker.cancel()
        try:
            self._waker = self._spawn(self._pump_later(nxt - time.time()))
            self._wake_at = nxt
        except RuntimeError:
            pass        # no loop yet: the boot pumps

    async def _pump_later(self, delay: float):
        await asyncio.sleep(max(0.0, delay) + 0.05)
        self._waker = None
        self._pump()

    def _launch(self, row):
        n = row["n"]
        # A job picked back up keeps the time it first started: it is the same job.
        self._update(n, status="running", started=row["started"] if row["cut"] and row["started"] else time.time(),
                     retry_at=0)
        live = self.live[n] = _Live()
        if row["where"] == "pi":
            self._write_turn(row)
        live.task = self._spawn(self._run(n, live))
        log.info("job %s %s", row["id"], f"picked back up ({row['cut']})" if row["cut"] else "started")

    async def _run(self, n: int, live: _Live):
        row = self._row(n)
        try:
            if row["where"] == "pi":
                env = _claude_env(SUNDAY_THREAD=self.turn_files.job_thread(row), VOICE_DATA=str(self.data),
                                  VOICE_PORT=str(self.port))
                # Cut off with a session: resume it so it keeps what it found. Without one, start
                # again from the task, told to check what the first try did.
                prompt = self.session.resume_prompt(row) if row["cut"] and row["session"] else self.session.pi_prompt(row)
                await self.session.run(n, live, self.commands["pi"](self._rec(row)), row["folder"], env, prompt,
                                    fresh_turn=True)
            elif row["cut"] and row["how"] == "headless" and row["session"]:
                await self.mac.resume(n, live)
            else:
                await self.mac.run(n, live)
        except Exception as e:
            log.exception("job %s failed to run", row["id"])
            self._finish(n, "failed", error=f"error: {type(e).__name__}: {e}")

    def _finish(self, n: int, status: str, result: str = "", error: str = "", text: str | None = None,
                tell: bool = True, revive: bool = False):
        row = self._row(n)
        if self._closed or (row["status"] not in ACTIVE and not revive):
            return
        self._update(n, status=status, ended=time.time(), result=result or row["result"], error=error, pid=0,
                     reported=0, cut="", retry_at=0)
        self.turn_files.turn_file(row).unlink(missing_ok=True)
        live = self.live.pop(n, None)
        label = row["label"] or label_for(row["task"])
        said = text or (result if status == "done" else failure_line(label, error) if status == "failed"
                        else f"I stopped {label}.")
        if not tell or (live and live.caller_waiting):
            self._update(n, reported=1)       # whoever asked has the answer already
        else:
            self.reports.queue(n, status, said)
        log.info("job %s %s: %s", row["id"], status, (said or "")[:160])
        self._pump()

    def _ensure_boot(self):
        if not self._booted:
            self._boot()

    def _boot(self):
        self._booted = True
        now = time.time()
        for row in self.db.execute("select * from jobs where status in ('done', 'failed', 'stopped') and reported = 0 "
                                   "order by ended").fetchall():
            if (row["ended"] or 0) < now - RECENT:
                self._update(row["n"], reported=1, updated=row["updated"])     # too old to be worth saying now
                continue
            self.reports.queue(row["n"], row["status"], self.reports.said(row))
        for row in self.db.execute("select * from jobs where status = 'running' and \"where\" = 'mac' and how = 'desk'"):
            self._spawn(self.mac.desk_watch(row["n"], (row["started"] or now) + MAC_HOURS * 3600))
        self._pump()

    async def close(self, flush: bool = True):
        """Shut down: say what is waiting to be said, and end the sessions. Their jobs stay
        marked running, so the next start picks them back up."""
        if flush:
            await self.reports.flush()
        # Closed first, so a session dying here settles nothing and frees no slot to start another.
        self._closed = True
        for t in list(self._tasks):
            t.cancel()
        for live in list(self.live.values()):
            for proc in (live.proc, live.helper):
                if proc and proc.returncode is None:
                    _signal_group(proc.pid, signal.SIGKILL)
                    try:
                        await asyncio.wait_for(proc.wait(), 5)
                    except asyncio.TimeoutError:
                        pass
        self.live.clear()


def main(argv: list) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "hook":
        return hook()
    if cmd == "_mac" and len(argv) > 2:
        mac_helper(json.loads(argv[2]))
        return 0
    if cmd == "_mac_tell" and len(argv) > 2:
        mac_tell(json.loads(argv[2]))
        return 0
    if cmd in ("start", "list", "pickup", "resume", "stop", "change", "news", "done", "failed"):
        return cli(argv[1:])
    print(__doc__)
    return 0 if cmd in ("", "-h", "--help", "help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
