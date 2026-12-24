"""The job list's table, data/jobs.sqlite3: its rows, their ids and what is on it. JobService.py's JobRunner
holds the one JobStore."""

import re
import sqlite3
import time
from pathlib import Path

from constants.jobs.JobConfig import RECENT, REUSE_AFTER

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
    turn text not null default '{}',
    resumes integer not null default 0,
    cut text not null default '',
    retry_at real not null default 0
);
create index if not exists jobs_id on jobs (id);
create index if not exists jobs_status on jobs (status);
"""
# cut: why a job was cut off while it waits to be picked back up ("" otherwise).
# retry_at: a waiting job doesn't start before this (usage limit, a session that just died).


class NoJob(LookupError):
    def __str__(self):
        return self.args[0] if self.args else "no such job"


class JobStore:
    """The jobs on disk, read and written from the voice server's event loop."""

    def __init__(self, data: Path):
        self.db = sqlite3.connect(str(data / "jobs.sqlite3"), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=normal")
        self.db.executescript(SCHEMA)

    def row(self, n: int):
        return self.db.execute("select * from jobs where n = ?", (n,)).fetchone()

    def update(self, n: int, **fields):
        fields.setdefault("updated", time.time())
        cols = ", ".join(f'"{k}" = ?' for k in fields)
        self.db.execute(f"update jobs set {cols} where n = ?", (*fields.values(), n))

    @staticmethod
    def rec(row) -> dict:
        d = dict(row)
        d.pop("turn", None)
        d.pop("pid", None)
        d["news"] = bool(d["news"])
        d["reported"] = bool(d["reported"])
        return d

    def get(self, which: str) -> dict | None:
        try:
            return self.rec(self.find(which))
        except NoJob:
            return None

    def find(self, which: str, running_only: bool = False):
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

    def new_id(self) -> str:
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
        return [self.rec(r) for r in rows]

    def running(self) -> int:
        return self.db.execute("select count(*) from jobs where status = 'running'").fetchone()[0]
