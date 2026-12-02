#!/usr/bin/env python3
"""Sunday's job list: long work that runs in the background while he keeps talking.

A spoken turn has to start answering within a couple of seconds, so real work - a change to
one of his sites, a fix, research, a pile of checks - is never done inside the turn. The turn
starts a job, says in one sentence what started, and is over. Every job runs at once from the
moment it is asked for, and what it found is said as a late answer when it lands. He can ask
what is running, change a job's course, or stop it, by voice.

    jobs.py start [--where pi|mac] [--folder <path>] [--label "<a few words>"] "<task>"
    jobs.py list                              what is running, waiting and finished lately
    jobs.py resume [<id|latest>] ["<his words>"]  pick a job that failed or was stopped back up
    jobs.py pickup                            the work pickup: what ops/work-pickup.py runs every 2 minutes
    jobs.py stop <id|latest>
    jobs.py change <id|latest> "<his words>"  passed into the running work, which adapts
    jobs.py news <id> "<one sentence>"        a job's one word to him before it is done
    jobs.py done <id> ["<what it says>"]      a Mac job reporting its end (text on stdin if absent)
    jobs.py failed <id> ["<why>"]
    jobs.py hook                              the PreToolUse hook (below)
    jobs.py selftest                          all of it offline, with a fake Claude

The commands talk to the voice server at 127.0.0.1:$VOICE_PORT (8794), which holds the one
JobRunner, and pass SUNDAY_THREAD along so a job is tied to the question that started it.

Where the work runs
  pi   A headless Claude Code session on this Pi, in the job's folder, in stream-json mode so a
       change of course can be written into it while it works: Claude Code queues a message
       sent mid-turn and hands it to the model at the next tool boundary, inside the same turn
       (--replay-user-messages echoes each message as it is taken in, which is how the runner
       knows a change has been seen before it calls the job finished). It runs behind
       action_gate.py, which judges whatever it sends, pays or deletes by the question that
       started the job: that question's turn file is copied to the job's own
       (turns/job-<id>.json) when the job is asked for, and kept fresh while it runs, because a
       job an hour in is still answering that question.
  mac  relay.py's `new` path, driven piece by piece from a helper process (relay.py is never
       imported into the server: it takes over SIGTERM on import). The folder is mapped to the
       Mac's and checked, then the brief goes into the live desk chat, which runs it in a
       background agent; with the desk not open, a headless session runs it on the Mac,
       streamed back over ssh like a Pi job. Unlike relay.py new, the desk posts its answer to
       this list (`jobs.py done <id>` over ssh) instead of reading it aloud, and the headless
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
packages, deploys and releases, restarting services, `relay.py new` (that is `jobs.py start
--where mac`), in-place edits, writes, moves and deletions outside /tmp and the scratch folder,
and any of those run on another machine over ssh. A spoken turn has no time limit unless
VOICE_TURN_BUDGET sets one (seconds); past it, every tool but jobs.py is refused. The refusal
is Claude Code's PreToolUse JSON deny (hookSpecificOutput.permissionDecision "deny" with a
permissionDecisionReason, exit 0), which holds under bypassPermissions and reaches the model
as the tool's result. The hook imports only the standard library, job_hook.py and util.py, touches no
network, and lets the call through on any error of its own.

In the job sessions the same hook refuses one thing only: a change to the running copy on this
Pi (~/voice-assistant, ~/sunday-car) or the autodeploy's checkout (~/voice-src), which the next
release overwrites. A job works in a clone of the project, lands it, releases it and checks it
live.
"""

import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

from job_hook import (  # noqa: F401
    DATA, HERE, JOBS, JOBS_FILE, LIVE_DIRS, LIVE_FREE, TURN_BUDGET, _CODE_WRITE, _COMMANDS, _DEPLOY_NAME,
    _DEPLOY_TOOLS, _EDIT_TOOLS, _FILE_WRITERS, _GH_WORK, _GIT_CHANGES, _GIT_GLOBAL_ARGS, _GIT_WORK, _HEREDOC,
    _PKG, _PKG_WORK, _SCRATCH, _SERVICE_WORK, _SHELLS, _SSH_ARGS, _WRAPPERS, _WRAPPER_ARGS, _copy_work,
    _dd_work, _delete_work, _deny_budget, _deny_live, _deny_work, _deploy_tool_work, _find_work, _gh_work,
    _git_work, _home, _home_path, _hook_failed, _live_path, _move_work, _outside, _package_work, _perl_work,
    _plain, _remote_path, _roots, _sed_work, _segments, _service_work, _shell_work, _ssh_work, _tokens, _unwrap,
    _vercel_work, _work, _write_work, classify, hook, hook_decision, live_write, only_jobs, voice_hook)
from util import (HAIKU_DATED, SONNET, TURN_FRESH, VOICE_PORT_DEFAULT, env_float, env_int, env_str, machine_env,
                  read_json, ssh_argv, write_json)

# The hook runs before every tool call of every voice turn, so it returns here, before the rest
# of this file (asyncio, sqlite3 and the job runner) is even imported: about 80 ms on the Pi.
if (__name__ == "__main__" and sys.argv[1:2] == ["hook"]) or \
        (os.environ.get("SUNDAY_JOBS_HOOK") == "1" and sys.argv[:1] == ["-c"]):
    sys.exit(hook())


import asyncio  # noqa: E402
import contextlib  # noqa: E402
import logging  # noqa: E402
import signal  # noqa: E402
import sqlite3  # noqa: E402
import subprocess  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402
from collections import deque  # noqa: E402

from claude_cli import first_json, once_argv  # noqa: E402
from job_session import JobSession  # noqa: E402
from job_words import (  # noqa: E402, F401
                       PORT,
                       ACTIVE, CHANGE_GRACE, CHECKS, CLAUDE_LIMIT, FINAL, JOB_HOURS, JOB_MODEL, JUDGE_MODEL,
                       JUDGE_PROMPT, LIMIT_HOURS, LIMIT_RETRY_S, LIMIT_WAITING, MAC_HOURS, MAC_RETRY_S,
                       MAC_WAITING, MAC_WAIT_HOURS, NO_SESSION, NUDGES, NoJob, RECENT, RESUMES, RESUME_DELAY,
                       REUSE_AFTER, TURN_REFRESH, UNFINISHED, _CUT_LATER, _CUT_SOON, _DOUBLE, _LEAD, _Live,
                       _NOT_VERB, _TRAIL, _claude_env, _config, _end_group, _error_code, _name, _read_errs,
                       _render_logged, _signal_group, _succeeded, _token, ago_phrase, describe_jobs,
                       failure_line, gerund, label_for, log, render, since_phrase, words)
from jobs_check import (  # noqa: E402, F401
    FAKE_CLAUDE, FAKE_MAC_START, _Check, _check_batching, _check_change_and_news, _check_command_lines,
    _check_hook, _check_mac, _check_restart, _check_routes, _check_side_by_side, _check_stop_and_failures,
    _check_words, _hook_cases, _run_checks, selftest)
from jobs_cli import (  # noqa: E402, F401
    _CLI, _call, _cli_change, _cli_done, _cli_list, _cli_news, _cli_not_done, _cli_pickup, _cli_resume,
    _cli_start, _cli_stop, _cli_text, _emit, _line, _relay, cli, mac_helper, mac_tell)
from spoken import ONES, TENS, cap  # noqa: E402

SCHEMA = """
create table if not exists jobs (
    n integer primary key autoincrement,
    id text not null,
    qid text not null default '',
    asked text not null default '',
    task text not null,
    label text not null default '',
    "where" text not null,
    folder text not null default '',
    thread text not null default '',
    status text not null,
    how text not null default '',
    created real, started real, updated real, ended real,
    progress text not null default '',
    result text not null default '',
    error text not null default '',
    news integer not null default 0,
    reported integer not null default 0,
    pid integer not null default 0,
    session text not null default '',
    turn text not null default '{}'
);
create index if not exists jobs_id on jobs (id);
create index if not exists jobs_status on jobs (status);
"""
# Columns an older jobs.sqlite3 lacks, added when it is opened:
# resumes   how many times it has been picked back up
# cut       why it was cut off, while it waits to be picked back up ("" otherwise)
# retry_at  a waiting job isn't started before this (the usage limit, a session that just died)
COLUMNS = {"resumes": "integer not null default 0", "cut": "text not null default ''",
           "retry_at": "real not null default 0"}


class JobRunner(JobSession):
    """The job list, inside the voice server's event loop. `report` is the server's
    `async def report(items: list[dict])`, which says them as late answers."""

    def __init__(self, data_dir, report, max_jobs: int | None = None, here=HERE, *, port: int | None = None,
                 python: str = sys.executable, model: str | None = None, batch: float = 15.0,
                 commands: dict | None = None):
        self.data = Path(data_dir)
        self.data.mkdir(parents=True, exist_ok=True)
        self.turns = self.data / "turns"
        self.turns.mkdir(parents=True, exist_ok=True)
        self.report = report
        # No cap by default: every job starts the moment it is asked for. A cap (a test's) makes
        # the rest wait their turn, first in, first out.
        self.max_jobs = None if max_jobs is None else max(1, int(max_jobs))
        self.here = Path(here)
        self.port = int(port if port is not None else PORT)
        self.python = python
        self.model = model or JOB_MODEL
        self.batch = float(batch)
        self.commands = {"pi": self._pi_argv, "mac_start": self._mac_start_argv, "mac_session": self._mac_session_argv,
                         "relay_send": self._relay_send_argv, "mac_tell": self._mac_tell_argv,
                         "judge": self._judge_argv, **(commands or {})}
        self.live: dict = {}
        self.pending: list = []
        self._first = self._last = 0.0
        self._flusher = None
        self._tasks: set = set()
        self._booted = False
        self._closed = False
        self._sending: set = set()     # finished jobs whose report is being said right now
        self._waker = None             # the wake-up for the soonest held job
        self._wake_at = 0.0
        self.db = sqlite3.connect(str(self.data / "jobs.sqlite3"), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=normal")
        self.db.executescript(SCHEMA)
        have = {r[1] for r in self.db.execute("pragma table_info(jobs)")}
        for col, ddl in COLUMNS.items():
            if col not in have:
                self.db.execute(f"alter table jobs add column {col} {ddl}")
        self._recover()
        try:
            asyncio.get_running_loop()
            self._boot()
        except RuntimeError:
            pass        # booted by the first call made from inside the loop

    # ------------------------------------------------------------ the record

    def _row(self, n: int):
        return self.db.execute("select * from jobs where n = ?", (n,)).fetchone()

    def _update(self, n: int, **fields):
        fields.setdefault("updated", time.time())
        cols = ", ".join(f'"{k}" = ?' for k in fields)
        self.db.execute(f"update jobs set {cols} where n = ?", (*fields.values(), n))

    @staticmethod
    def _rec(row) -> dict:
        d = dict(row)
        d.pop("turn", None)
        d.pop("pid", None)
        d["news"] = bool(d["news"])
        d["reported"] = bool(d["reported"])
        return d

    def get(self, which: str) -> dict | None:
        try:
            return self._rec(self._find(which))
        except NoJob:
            return None

    def _find(self, which: str, running_only: bool = False):
        w = (which or "latest").strip().lower()
        if w in ("latest", "last", "newest", "current", "it", ""):
            row = self.db.execute("select * from jobs where status = 'running' order by started desc, n desc "
                                  "limit 1").fetchone()
            if not row and not running_only:
                row = self.db.execute("select * from jobs where status = 'queued' order by n desc limit 1").fetchone()
            if not row:
                raise NoJob("no job is running")
            return row
        m = re.search(r"(\d+)", w)
        if not m:
            raise NoJob(f"no job called {which}: jobs are named like j7")
        row = self.db.execute("select * from jobs where id = ? order by n desc limit 1", (f"j{int(m.group(1))}",)).fetchone()
        if not row:
            raise NoJob(f"there is no job j{int(m.group(1))}")
        return row

    def _new_id(self) -> str:
        """The smallest number no recent job has, so ids stay short enough to say: j1, j2, ..."""
        now = time.time()
        used = {r[0] for r in self.db.execute(
            "select id from jobs where status in ('queued', 'running') or coalesce(ended, created) > ?",
            (now - REUSE_AFTER,))}
        k = 1
        while f"j{k}" in used:
            k += 1
        return f"j{k}"

    def for_question(self, qid: str) -> bool:
        """Whether a job was started for question `qid`."""
        return bool(qid) and self.db.execute("select 1 from jobs where qid = ? limit 1", (qid,)).fetchone() is not None

    def status(self) -> list:
        """Running, then waiting, then whatever finished in the last two hours."""
        since = time.time() - RECENT
        rows = self.db.execute(
            "select * from jobs where status in ('queued', 'running') or ended > ? order by "
            "case status when 'running' then 0 when 'queued' then 1 else 2 end, "
            "case when status = 'running' then started when status = 'queued' then n else -ended end", (since,))
        return [self._rec(r) for r in rows]

    def describe(self) -> str:
        return describe_jobs(self.status())

    # ------------------------------------------------------------ starting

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

    def _turn_of(self, thread: str) -> dict:
        if not thread:
            return {}
        t = read_json(self.turns / f"{thread}.json")
        return t if time.time() - float(t.get("at") or 0) <= TURN_FRESH else {}

    def start(self, task: str, where: str = "pi", folder: str = "", asked: str = "", qid: str = "",
              thread: str = "", label: str = "", source: str = "") -> dict:
        """Put a job on the list and return its record at once; it starts when a slot is free.
        `source` is where the question came from ("phone"), for a caller with no voice thread:
        it is kept with the job, so its report still goes there after a restart."""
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
        turn = self._turn_of(thread)
        if qid and turn.get("qid") and turn.get("qid") != qid:
            turn = {}
        turn = dict(turn) or {"source": source or "unknown", "qid": qid, "heard": asked}
        turn["asked_at"] = turn.get("at") or time.time()
        asked = asked or turn.get("heard", "") or ""
        qid = qid or turn.get("qid", "") or ""
        jid, now = self._new_id(), time.time()
        cur = self.db.execute(
            'insert into jobs (id, qid, asked, task, label, "where", folder, thread, status, created, updated, turn) '
            "values (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)",
            (jid, qid, asked, task, (label or "").strip() or label_for(task), where, folder.strip(), thread, now, now,
             json.dumps(turn)))
        n = cur.lastrowid
        log.info("job %s asked for (%s, %s): %s", jid, where, folder, task[:160])
        self._pump()
        return self._rec(self._row(n))

    def _running(self) -> int:
        return self.db.execute("select count(*) from jobs where status = 'running'").fetchone()[0]

    def _pump(self):
        """Start waiting jobs, oldest first, while there are free slots. One held back for a
        while (retry_at: the usage limit, a session that just died) waits until then."""
        if self._closed:
            return
        running = self._running()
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

    def _job_thread(self, row) -> str:
        return f"job-{row['id']}"

    def _turn_file(self, row) -> Path:
        return self.turns / f"{self._job_thread(row)}.json"

    def _write_turn(self, row, turn: dict | None = None):
        """The question the job answers, where action_gate reads it, stamped now."""
        try:
            t = dict(turn if turn is not None else json.loads(row["turn"] or "{}"))
        except ValueError:
            t = {}
        t.update(at=time.time(), job=row["id"])
        write_json(self._turn_file(row), t)

    async def _run(self, n: int, live: _Live):
        row = self._row(n)
        try:
            if row["where"] == "pi":
                env = _claude_env(SUNDAY_THREAD=self._job_thread(row), VOICE_DATA=str(self.data),
                                  VOICE_PORT=str(self.port))
                # Cut off partway with a session to go back to: that session carries on, so it
                # knows everything it did and found. With none (it died before it began), it
                # starts again from the task, told to check what the first try did.
                prompt = self._resume_prompt(row) if row["cut"] and row["session"] else self._pi_prompt(row)
                await self._session(n, live, self.commands["pi"](self._rec(row)), row["folder"], env, prompt,
                                    fresh_turn=True)
            elif row["cut"] and row["how"] == "headless" and row["session"]:
                await self._resume_mac(n, live)
            else:
                await self._run_mac(n, live)
        except Exception as e:
            log.exception("job %s failed to run", row["id"])
            self._finish(n, "failed", error=f"error: {type(e).__name__}: {e}")

    # ------------------------------------------------------------ stopping, changing, news

    def stop(self, which: str = "latest", tell: bool = False) -> dict:
        """Stop a job: a waiting one never starts, a running one is ended now. Said only with
        tell=True, since the turn that stopped it says so itself."""
        self._ensure_boot()
        row = self._find(which)
        n = row["n"]
        if row["status"] in FINAL:
            return self._rec(row)
        live = self.live.get(n)
        if live:
            live.stopping = True
            if live.proc:
                self._spawn(self._kill(live))
            if live.route == "desk":
                self._tell_desk(n, self._stop_message(row))
        self._finish(n, "stopped", tell=tell)
        log.info("job %s stopped", row["id"])
        return self._rec(self._row(n))

    def change(self, which: str, words_: str, thread: str = "") -> dict:
        """Hand his words to a job: a waiting one gets them in its task, a running one is told."""
        self._ensure_boot()
        words_ = (words_ or "").strip()
        if not words_:
            raise ValueError("nothing to pass on")
        row = self._find(which)
        n = row["n"]
        if row["status"] == "queued":
            self._update(n, task=row["task"] + f"\n\n(Then he added: {words_})")
            return self._rec(self._row(n))
        live = self.live.get(n)
        if row["status"] != "running" or (live and (live.closing or live.stopping)):
            raise ValueError(f"{row['id']} has already finished, so nothing was passed on; start a new job for that")
        # His newer words stand behind what the job does from here, for the gate too.
        new = self._turn_of(thread)
        if new:
            try:
                old = json.loads(row["turn"] or "{}")
            except ValueError:
                old = {}
            merged = {**new, "heard": f"{old.get('heard', '')} ... Later: {new.get('heard', '')}".strip(" ."),
                      "asked_at": old.get("asked_at") or new.get("at")}
            self._update(n, turn=json.dumps(merged))
            if row["where"] == "pi":
                self._write_turn(self._row(n), merged)
        if live and live.proc and live.proc.returncode is None:
            self._say_to(live, self._change_text(words_))
        elif live and live.route == "desk" or (row["where"] == "mac" and row["how"] == "desk"):
            self._relay_change(n, words_)
        elif live:
            live.early.append(words_)       # a Mac job still on its way to the desk or a session
        else:
            raise ValueError(f"{row['id']} can't take changes now; stop it and start it again with the change")
        self._update(n, progress=f"changed: {words_[:120]}")
        log.info("job %s changed: %s", row["id"], words_[:120])
        return self._rec(self._row(n))

    def news(self, which: str, text: str) -> dict:
        """A job's one word to him before it is done."""
        self._ensure_boot()
        text = " ".join((text or "").split())[:400]
        if not text:
            raise ValueError("no news to pass on")
        row = self._find(which)
        if row["status"] != "running":
            raise ValueError(f"{row['id']} isn't running, so its news wasn't passed on")
        if row["news"]:
            raise ValueError(f"{row['id']} has already passed on its one piece of news; save the rest for the end")
        self._update(row["n"], news=1)
        self._queue_report(row["n"], "news", text)
        return self._rec(self._row(row["n"]))

    def finish_mac(self, which: str, text: str, ok: bool = True) -> dict:
        """The desk on the Mac reporting a job's end (jobs.py done / failed over ssh)."""
        self._ensure_boot()
        row = self._find(which)
        text = (text or "").strip()
        if row["where"] != "mac":
            raise ValueError(f"{row['id']} runs on the Pi and reports through its own session")
        revived = row["status"] == "failed" and (row["error"] or "").startswith("restart")
        if row["status"] != "running" and not revived:
            raise ValueError(f"{row['id']} is already {row['status']}, so this wasn't taken")
        if ok:
            self._finish(row["n"], "done", result=text or "It's done.", revive=revived)
        else:
            self._finish(row["n"], "failed", error=f"mac: {text[:300]}", text=text or None, revive=revived)
        return self._rec(self._row(row["n"]))

    def _finish(self, n: int, status: str, result: str = "", error: str = "", text: str | None = None,
                tell: bool = True, revive: bool = False):
        row = self._row(n)
        if self._closed or (row["status"] not in ACTIVE and not revive):
            return
        self._update(n, status=status, ended=time.time(), result=result or row["result"], error=error, pid=0,
                     reported=0, cut="", retry_at=0)
        self._turn_file(row).unlink(missing_ok=True)
        live = self.live.pop(n, None)
        label = row["label"] or label_for(row["task"])
        said = text or (result if status == "done" else failure_line(label, error) if status == "failed"
                        else f"I stopped {label}.")
        if not tell or (live and live.caller_waiting):
            self._update(n, reported=1)       # whoever asked has the answer already
        else:
            self._queue_report(n, status, said)
        log.info("job %s %s: %s", row["id"], status, (said or "")[:160])
        self._pump()

    # ------------------------------------------------------------ reports, batched

    def _queue_report(self, n: int, kind: str, text: str):
        row = self._row(n)
        try:
            source = str(json.loads(row["turn"] or "{}").get("source") or "")
        except (ValueError, AttributeError):
            source = ""
        item = {"id": row["id"], "asked": row["asked"], "task": row["task"], "label": row["label"],
                "where": row["where"], "kind": kind, "text": text, "qid": row["qid"], "created": row["created"],
                "started": row["started"] or row["created"], "source": source}
        now = time.monotonic()
        if not self.pending:
            self._first = now
        self._last = now
        self.pending.append((n, item))
        if self._flusher is None:
            self._flusher = self._spawn(self._flush_later())

    async def _flush_later(self):
        """Reports that come within `batch` seconds of each other go out together, and none
        waits more than four windows behind the first."""
        while True:
            due = min(self._last + self.batch, self._first + 4 * self.batch)
            wait = due - time.monotonic()
            if wait <= 0:
                break
            await asyncio.sleep(wait)
        batch, self.pending, self._flusher = self.pending, [], None
        if not batch:
            return
        sending = {n for n, _ in batch}
        self._sending |= sending
        try:
            await self.report([item for _, item in batch])
        except Exception:
            log.exception("could not report %d job items; the pickup says them again", len(batch))
            return
        finally:
            self._sending -= sending
        for n, item in batch:
            if item["kind"] in FINAL:
                self._update(n, reported=1, updated=self._row(n)["updated"])

    async def flush(self):
        """Send whatever is waiting now (for shutdown and tests)."""
        if self._flusher:
            self._flusher.cancel()
            self._flusher = None
        self._last = self._first = time.monotonic() - 4 * self.batch
        if self.pending:
            self._flusher = self._spawn(self._flush_later())
            await self._flusher

    # ------------------------------------------------------------ picking work back up

    def _requeue(self, n: int, why: str, delay: float = 0.0, count: bool = True, pump: bool = True) -> bool:
        """Put a job that was cut off partway back on the list, to be picked up where it stopped
        on its own session. Nothing is said: what he hears is the job's end. False when it has
        been picked back up RESUMES times already, so the caller settles it as failed."""
        if self._closed:
            return True         # the server is going down: its next start picks the job up
        row = self._row(n)
        if count and row["resumes"] >= RESUMES:
            log.warning("job %s cut off again (%s) after %d pickups: not picked up again", row["id"], why,
                        row["resumes"])
            return False
        self.live.pop(n, None)
        self._turn_file(row).unlink(missing_ok=True)
        self._update(n, status="queued", cut=why, resumes=row["resumes"] + (1 if count else 0), pid=0,
                     retry_at=time.time() + delay if delay else 0,
                     progress=LIMIT_WAITING if why == LIMIT_WAITING else "picking it back up where it stopped")
        log.info("job %s cut off (%s): picked back up%s", row["id"], why, f" in {delay:g}s" if delay else "")
        if pump:
            self._pump()
        return True

    def _hold_for_limit(self, n: int) -> bool:
        """A job the usage limit stopped waits for it to reset and carries on, tried again every
        LIMIT_RETRY_S, until LIMIT_HOURS after it was asked for. False once that has passed."""
        row = self._row(n)
        if time.time() - (row["created"] or time.time()) > LIMIT_HOURS * 3600:
            return False
        return self._requeue(n, LIMIT_WAITING, delay=LIMIT_RETRY_S, count=False)

    def _recover(self):
        """Jobs the last run left running: a Pi or headless session died with that server, so
        it is picked back up where it stopped (and said to have failed only once it has been
        cut off RESUMES times); a job the desk on the Mac took is still the desk's."""
        now = time.time()
        for row in self.db.execute("select * from jobs where status = 'running'").fetchall():
            if row["where"] == "mac" and row["how"] == "desk":
                continue
            self._kill_leftover(row["pid"])
            if self._requeue(row["n"], "the server restarted while it ran", pump=False):
                continue
            self._update(row["n"], status="failed", ended=now, error="restart: the server restarted while it ran",
                         reported=0, pid=0, cut="", retry_at=0)
            self._turn_file(row).unlink(missing_ok=True)
            log.info("job %s was running when the server stopped, again: marked failed", row["id"])

    def sweep(self) -> dict:
        """The work pickup, every two minutes (ops/work-pickup.py) and whenever it is asked:
        a job still marked running whose work has gone is picked back up, a waiting one whose
        time has come starts, and a finished one whose end never reached him is said again."""
        self._ensure_boot()
        now = time.time()
        picked, failed, resent = [], [], []
        for row in self.db.execute("select * from jobs where status = 'running'").fetchall():
            if row["where"] == "mac" and row["how"] == "desk":
                continue            # the desk on the Mac has it, and says when it's done
            live = self.live.get(row["n"])
            if live and live.task is not None and not live.task.done():
                continue
            self._kill_leftover(row["pid"])     # never two sessions on one job
            if self._requeue(row["n"], "its work stopped without a word", pump=False):
                picked.append(row["id"])
            else:
                self._finish(row["n"], "failed", error="lost: its work stopped without a word")
                failed.append(row["id"])
        before = {r[0] for r in self.db.execute("select n from jobs where status = 'running'")}
        self._pump()
        started = [r["id"] for r in self.db.execute("select n, id from jobs where status = 'running'")
                   if r["n"] not in before]
        waiting = {n for n, _ in self.pending} | self._sending
        for row in self.db.execute("select * from jobs where status in ('done', 'failed', 'stopped') and reported = 0 "
                                   "and ended > ? order by ended", (now - RECENT,)).fetchall():
            if row["n"] in waiting:
                continue
            self._queue_report(row["n"], row["status"], self._said(row))
            resent.append(row["id"])
        held = [r["id"] for r in self.db.execute("select id from jobs where status = 'queued' and retry_at > ?", (now,))]
        running = self._running()
        if picked or failed or started or resent:
            log.info("pickup: picked back up %s, failed %s, started %s, said again %s", picked, failed, started, resent)
        return {"picked": picked, "failed": failed, "started": started, "resent": resent, "held": held,
                "running": running}

    def resume(self, which: str = "latest", words_: str = "") -> dict:
        """Pick a job back up on his word: one that failed or was stopped carries on where it
        stopped, on its own session, with his words if he gave any. "latest" is the job that
        ended last that way."""
        self._ensure_boot()
        w = (which or "latest").strip().lower()
        if w in ("latest", "last", "newest", "it", ""):
            row = self.db.execute("select * from jobs where status in ('failed', 'stopped') "
                                  "order by ended desc, n desc limit 1").fetchone()
            if not row:
                raise NoJob("no job has stopped short lately")
        else:
            row = self._find(which)
        if row["status"] in ACTIVE:
            raise ValueError(f"{row['id']} is still {row['status']}; pass his words to it with change instead")
        if row["status"] == "done":
            raise ValueError(f"{row['id']} already finished; start a new job for anything more")
        words_ = " ".join((words_ or "").split())
        why = "it is being picked back up" + (f", with this to go on: {words_}" if words_ else "")
        self._update(row["n"], status="queued", cut=why, resumes=row["resumes"] + 1, ended=None, error="",
                     reported=0, retry_at=0, progress="picking it back up where it stopped")
        log.info("job %s picked back up on his word", row["id"])
        self._pump()
        return self._rec(self._row(row["n"]))

    def _said(self, row) -> str:
        """What is said for a job that has ended."""
        label = row["label"] or label_for(row["task"])
        mac_said = (row["error"] or "").startswith("mac:") and row["error"][4:].strip()
        if row["status"] == "done":
            return row["result"]
        if row["status"] == "failed":
            return mac_said or failure_line(label, row["error"])
        return f"I stopped {label}."

    @staticmethod
    def _kill_leftover(pid: int):
        """A session that outlived its server (only where systemd didn't take it down with it)."""
        if not pid:
            return
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            return
        if b"claude" in cmdline or b"jobs.py" in cmdline or b"ssh" in cmdline:
            _signal_group(pid, signal.SIGTERM)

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
            self._queue_report(row["n"], row["status"], self._said(row))
        for row in self.db.execute("select * from jobs where status = 'running' and \"where\" = 'mac' and how = 'desk'"):
            self._spawn(self._desk_watch(row["n"], (row["started"] or now) + MAC_HOURS * 3600))
        self._pump()

    async def close(self, flush: bool = True):
        """Shut down: say what is waiting to be said, and end the sessions. Their jobs stay
        marked running, so the next start picks them back up."""
        if flush:
            await self.flush()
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

    # ------------------------------------------------------------ HTTP

    def started_line(self, rec: dict) -> str:
        where = "on the Pi" if rec["where"] == "pi" else "on your Mac"
        if rec["status"] == "queued":
            ahead = self._running()
            return f"Queued {rec['id']} {where} behind {words(ahead)} running: {rec['label']}. It starts when one finishes."
        if rec["status"] == "running" and rec.get("progress") == MAC_WAITING:
            return (f"Your Mac isn't answering, so {rec['id']} is waiting for it and starts the moment it's back: "
                    f"{rec['label']}.")
        if rec["status"] == "running":
            return f"Started {rec['id']} {where}: {rec['label']}."
        return f"{rec['id']} is {rec['status']}: {rec['label']}."

    async def _await_folder(self, rec: dict, wait: float) -> dict:
        """For a Mac job, wait (briefly) for the Mac to say the folder is there, so a wrong one comes
        back to the turn that asked and it can try again, as with relay.py new."""
        n = self.db.execute("select n from jobs where id = ? order by n desc limit 1", (rec["id"],)).fetchone()[0]
        live = self.live.get(n)
        if not live:
            return rec
        live.caller_waiting = True
        deadline = time.monotonic() + wait
        try:
            while time.monotonic() < deadline and not live.folder_checked and not live.mac_waiting \
                    and self._row(n)["status"] == "running":
                await asyncio.sleep(0.1)
        finally:
            live.caller_waiting = False
        return self._rec(self._row(n))

    async def handle(self, path: str, query: dict):
        """The localhost routes, for the server's request hook: (status, body) for /jobs...,
        None for any other path. `query` is parse_qs's dict, or a plain one."""
        if path != "/jobs" and not path.startswith("/jobs/"):
            return None
        q = {}
        for k, v in (query or {}).items():
            v = v[0] if isinstance(v, (list, tuple)) and v else v
            q[k] = "" if v is None or isinstance(v, (list, tuple)) else str(v)
        try:
            self._ensure_boot()
            if path == "/jobs":
                if q.get("id"):
                    rec = self._rec(self._find(q["id"]))
                    return 200, {"ok": True, "job": rec}
                return 200, {"ok": True, "jobs": self.status(), "describe": self.describe()}
            if path == "/jobs/start":
                rec = self.start(q.get("task", ""), q.get("where") or "pi", q.get("folder", ""), q.get("asked", ""),
                                 q.get("qid", ""), q.get("thread", ""), q.get("label", ""))
                try:
                    wait = min(max(float(q.get("wait") or 0), 0.0), 20.0)
                except ValueError:
                    wait = 0.0
                if wait and rec["where"] == "mac" and rec["status"] == "running":
                    rec = await self._await_folder(rec, wait)
                if rec["status"] == "failed":
                    detail = rec["error"].split(":", 1)[-1].strip()
                    return 200, {"ok": False, "job": rec, "error": f"nothing was started: {detail}"}
                return 200, {"ok": True, "job": rec, "said": self.started_line(rec)}
            if path == "/jobs/stop":
                rec = self.stop(q.get("id") or "latest", tell=q.get("tell") == "1")
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/change":
                rec = self.change(q.get("id") or "latest", q.get("words") or q.get("text", ""), q.get("thread", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/news":
                rec = self.news(q.get("id", ""), q.get("text", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/done":
                rec = self.finish_mac(q.get("id", ""), q.get("text", ""), ok=q.get("failed") != "1")
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/resume":
                rec = self.resume(q.get("id") or "latest", q.get("words") or q.get("text", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/sweep":
                return 200, {"ok": True, **self.sweep()}
            return 404, {"ok": False, "error": f"no route {path}"}
        except NoJob as e:
            return 404, {"ok": False, "error": str(e)}
        except ValueError as e:
            return 400, {"ok": False, "error": str(e)}
        except Exception as e:
            log.exception("job route %s failed", path)
            return 500, {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}


def main(argv: list) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "hook":
        return hook()
    if cmd == "selftest":
        logging.basicConfig(level=logging.WARNING)
        return selftest(sys.modules[__name__])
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
