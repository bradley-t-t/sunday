"""What the listener hears from the job list: news, ends and failures, gathered so that jobs finishing together
are one thing to say."""

import asyncio
import json
import time

from constants.jobs.JobConfig import FINAL, log
from utils.jobs.JobPhraseUtility import failure_line, label_for

FLUSH_WAIT = 10.0     # seconds flush() waits; an end not said by then is said after the next start


class JobReports:
    """The reports waiting to be said. `report` is the server's coroutine that says them, and `spawn` runs a
    coroutine as one of the runner's own tasks."""

    def __init__(self, store, report, batch: float, spawn):
        self.store = store
        self.report = report
        self.batch = float(batch)
        self.spawn = spawn
        self.pending: list = []
        self._first = self._last = 0.0
        self._flusher = None
        self.sending: set = set()     # finished jobs whose report is being said right now

    def queue(self, n: int, kind: str, text: str):
        row = self.store.row(n)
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
            self._flusher = self.spawn(self._flush_later())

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
        sending = {n for n, item in batch if item["kind"] in FINAL}
        ends = {n: self.store.row(n)["ended"] for n in sending}
        self.sending |= sending
        try:
            await self.report([item for _, item in batch])
        except Exception:
            log.exception("could not report %d job items; the pickup says them again", len(batch))
            return
        finally:
            self.sending -= sending
        for n, item in batch:
            row = self.store.row(n)
            # A job picked back up while its end waited to be said has another end to report.
            if item["kind"] in FINAL and (row["status"], row["ended"]) == (item["kind"], ends[n]):
                self.store.update(n, reported=1, updated=row["updated"])

    async def flush(self):
        """Send whatever is waiting now (for shutdown and tests)."""
        if self._flusher:
            self._flusher.cancel()
            self._flusher = None
        self._last = self._first = time.monotonic() - 4 * self.batch
        if self.pending:
            self._flusher = self.spawn(self._flush_later())
            await asyncio.wait({self._flusher}, timeout=FLUSH_WAIT)

    def said(self, row) -> str:
        """What is said for a job that has ended."""
        label = row["label"] or label_for(row["task"])
        mac_said = (row["error"] or "").startswith("mac:") and row["error"][4:].strip()
        if row["status"] == "done":
            return row["result"]
        if row["status"] == "failed":
            return mac_said or failure_line(label, row["error"])
        return f"I stopped {label}."
