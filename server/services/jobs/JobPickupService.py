"""Work cut off partway, picked back up: after a restart, a dead session or the usage limit, and by the pickup
that runs every two minutes."""

import signal
import time
from pathlib import Path

from constants.jobs.JobConfig import LIMIT_HOURS, LIMIT_RETRY_S, LIMIT_WAITING, RECENT, RESUMES, log
from services.jobs.JobProcessService import _signal_group


class JobPickup:
    """Puts a JobRunner's cut-off jobs back on its list."""

    def __init__(self, runner):
        self.runner = runner

    def requeue(self, n: int, why: str, delay: float = 0.0, count: bool = True, pump: bool = True) -> bool:
        """Requeue a job cut off partway, to resume on its own session; nothing is said. False after
        RESUMES tries, so the caller settles it as failed."""
        if self.runner._closed:
            return True         # the server is going down: its next start picks the job up
        row = self.runner._row(n)
        if count and row["resumes"] >= RESUMES:
            log.warning("job %s cut off again (%s) after %d pickups: not picked up again", row["id"], why,
                        row["resumes"])
            return False
        self.runner.live.pop(n, None)
        self.runner.turn_files.turn_file(row).unlink(missing_ok=True)
        self.runner._update(n, status="queued", cut=why, resumes=row["resumes"] + (1 if count else 0), pid=0,
                     retry_at=time.time() + delay if delay else 0,
                     progress=LIMIT_WAITING if why == LIMIT_WAITING else "picking it back up where it stopped")
        log.info("job %s cut off (%s): picked back up%s", row["id"], why, f" in {delay:g}s" if delay else "")
        if pump:
            self.runner._pump()
        return True

    def hold_for_limit(self, n: int) -> bool:
        """A job the usage limit stopped waits for it to reset and carries on, tried again every
        LIMIT_RETRY_S, until LIMIT_HOURS after it was asked for. False once that has passed."""
        row = self.runner._row(n)
        if time.time() - (row["created"] or time.time()) > LIMIT_HOURS * 3600:
            return False
        return self.requeue(n, LIMIT_WAITING, delay=LIMIT_RETRY_S, count=False)

    def recover(self):
        """Jobs the last run left running: Pi and headless ones died with it and are resumed (failed
        after RESUMES cuts); a job the desk on the Mac took is still the desk's."""
        now = time.time()
        for row in self.runner.db.execute("select * from jobs where status = 'running'").fetchall():
            if row["where"] == "mac" and row["how"] == "desk":
                continue
            self._kill_leftover(row["pid"])
            if self.requeue(row["n"], "the server restarted while it ran", pump=False):
                continue
            self.runner._update(row["n"], status="failed", ended=now, error="restart: the server restarted while it ran",
                         reported=0, pid=0, cut="", retry_at=0)
            self.runner.turn_files.turn_file(row).unlink(missing_ok=True)
            log.info("job %s was running when the server stopped, again: marked failed", row["id"])

    def sweep(self) -> dict:
        """The work pickup (ops/work-pickup.py, every two minutes): resume running jobs whose work is gone,
        start waiting ones that are due, and say again any end that never reached the listener."""
        self.runner._ensure_boot()
        now = time.time()
        picked, failed, resent = [], [], []
        for row in self.runner.db.execute("select * from jobs where status = 'running'").fetchall():
            if row["where"] == "mac" and row["how"] == "desk":
                continue            # the desk on the Mac has it, and says when it's done
            live = self.runner.live.get(row["n"])
            if live and live.task is not None and not live.task.done():
                continue
            self._kill_leftover(row["pid"])     # never two sessions on one job
            if self.requeue(row["n"], "its work stopped without a word", pump=False):
                picked.append(row["id"])
            else:
                self.runner._finish(row["n"], "failed", error="lost: its work stopped without a word")
                failed.append(row["id"])
        before = {r[0] for r in self.runner.db.execute("select n from jobs where status = 'running'")}
        self.runner._pump()
        started = [r["id"] for r in self.runner.db.execute("select n, id from jobs where status = 'running'")
                   if r["n"] not in before]
        waiting = {n for n, _ in self.runner.reports.pending} | self.runner.reports.sending
        for row in self.runner.db.execute("select * from jobs where status in ('done', 'failed', 'stopped') and reported = 0 "
                                   "and ended > ? order by ended", (now - RECENT,)).fetchall():
            if row["n"] in waiting:
                continue
            self.runner.reports.queue(row["n"], row["status"], self.runner.reports.said(row))
            resent.append(row["id"])
        held = [r["id"] for r in self.runner.db.execute("select id from jobs where status = 'queued' and retry_at > ?", (now,))]
        running = self.runner.store.running()
        if picked or failed or started or resent:
            log.info("pickup: picked back up %s, failed %s, started %s, said again %s", picked, failed, started, resent)
        return {"picked": picked, "failed": failed, "started": started, "resent": resent, "held": held,
                "running": running}

    @staticmethod
    def _kill_leftover(pid: int):
        """A session that outlived its server (only where systemd didn't take it down with it)."""
        if not pid:
            return
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            return
        if b"claude" in cmdline or b"JobService.py" in cmdline or b"ssh" in cmdline:
            _signal_group(pid, signal.SIGTERM)
