"""The job list's localhost routes, /jobs and the paths under it, and what a start call is told."""

import asyncio
import time

from constants.jobs.JobConfig import MAC_WAITING, log
from services.jobs.JobStoreService import NoJob
from utils.jobs.JobPhraseUtility import words


class JobRoutes:
    """Answers the job routes from a JobRunner."""

    def __init__(self, runner):
        self.runner = runner

    def started_line(self, rec: dict) -> str:
        where = "on the Pi" if rec["where"] == "pi" else "on your Mac"
        if rec["status"] == "queued":
            ahead = self.runner.store.running()
            return f"Queued {rec['id']} {where} behind {words(ahead)} running: {rec['label']}. It starts when one finishes."
        if rec["status"] == "running" and rec.get("progress") == MAC_WAITING:
            return (f"Your Mac isn't answering, so {rec['id']} is waiting for it and starts the moment it's back: "
                    f"{rec['label']}.")
        if rec["status"] == "running":
            return f"Started {rec['id']} {where}: {rec['label']}."
        return f"{rec['id']} is {rec['status']}: {rec['label']}."

    async def _await_folder(self, rec: dict, wait: float) -> dict:
        """For a Mac job, wait (briefly) for the Mac to say the folder is there, so a wrong one comes
        back to the turn that asked and it can try again, as with RelayService.py new."""
        n = self.runner.db.execute("select n from jobs where id = ? order by n desc limit 1", (rec["id"],)).fetchone()[0]
        live = self.runner.live.get(n)
        if not live:
            return rec
        live.caller_waiting = True
        deadline = time.monotonic() + wait
        try:
            while time.monotonic() < deadline and not live.folder_checked and not live.mac_waiting \
                    and self.runner._row(n)["status"] == "running":
                await asyncio.sleep(0.1)
        finally:
            live.caller_waiting = False
        return self.runner._rec(self.runner._row(n))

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
            self.runner._ensure_boot()
            if path == "/jobs":
                if q.get("id"):
                    rec = self.runner._rec(self.runner._find(q["id"]))
                    return 200, {"ok": True, "job": rec}
                return 200, {"ok": True, "jobs": self.runner.status(), "describe": self.runner.describe()}
            if path == "/jobs/start":
                rec = self.runner.start(q.get("task", ""), q.get("where") or "pi", q.get("folder", ""), q.get("asked", ""),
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
                rec = self.runner.stop(q.get("id") or "latest", tell=q.get("tell") == "1")
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/change":
                rec = self.runner.change(q.get("id") or "latest", q.get("words") or q.get("text", ""), q.get("thread", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/news":
                rec = self.runner.news(q.get("id", ""), q.get("text", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/done":
                rec = self.runner.steer.finish_mac(q.get("id", ""), q.get("text", ""), ok=q.get("failed") != "1")
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/resume":
                rec = self.runner.steer.resume(q.get("id") or "latest", q.get("words") or q.get("text", ""))
                return 200, {"ok": True, "job": rec}
            if path == "/jobs/sweep":
                return 200, {"ok": True, **self.runner.pickup.sweep()}
            return 404, {"ok": False, "error": f"no route {path}"}
        except NoJob as e:
            return 404, {"ok": False, "error": str(e)}
        except ValueError as e:
            return 400, {"ok": False, "error": str(e)}
        except Exception as e:
            log.exception("job route %s failed", path)
            return 500, {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
