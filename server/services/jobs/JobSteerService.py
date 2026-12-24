"""What the speaker, the desk on the Mac or a job itself says about a job already on the list: stop it, change its
course, pass on its news, take its end, pick it back up."""

import json

from constants.jobs.JobConfig import ACTIVE, FINAL, log
from services.jobs.JobStoreService import NoJob


class JobSteer:
    """Steers a JobRunner's jobs."""

    def __init__(self, runner):
        self.runner = runner

    def stop(self, which: str = "latest", tell: bool = False) -> dict:
        """Stop a job: a waiting one never starts, a running one is ended now. Said only with
        tell=True, since the turn that stopped it says so itself."""
        self.runner._ensure_boot()
        row = self.runner._find(which)
        n = row["n"]
        if row["status"] in FINAL:
            return self.runner._rec(row)
        live = self.runner.live.get(n)
        if live:
            live.stopping = True
            if live.proc:
                self.runner._spawn(self.runner.session.kill(live))
            if live.route == "desk":
                self.runner.mac.tell_desk(n, self.runner.mac.stop_message(row))
        self.runner._finish(n, "stopped", tell=tell)
        log.info("job %s stopped", row["id"])
        return self.runner._rec(self.runner._row(n))

    def change(self, which: str, words_: str, thread: str = "") -> dict:
        """Hand the speaker's words to a job: a waiting one gets them in its task, a running one is told."""
        self.runner._ensure_boot()
        words_ = (words_ or "").strip()
        if not words_:
            raise ValueError("nothing to pass on")
        row = self.runner._find(which)
        n = row["n"]
        if row["status"] == "queued":
            self.runner._update(n, task=row["task"] + f"\n\n(Then he added: {words_})")
            return self.runner._rec(self.runner._row(n))
        live = self.runner.live.get(n)
        if row["status"] != "running" or (live and (live.closing or live.stopping)):
            raise ValueError(f"{row['id']} has already finished, so nothing was passed on; start a new job for that")
        # The speaker's newer words stand behind what the job does from here, for the gate too.
        new = self.runner.turn_files.turn_of(thread)
        if new:
            try:
                old = json.loads(row["turn"] or "{}")
            except ValueError:
                old = {}
            merged = {**new, "heard": f"{old.get('heard', '')} ... Later: {new.get('heard', '')}".strip(" ."),
                      "asked_at": old.get("asked_at") or new.get("at")}
            self.runner._update(n, turn=json.dumps(merged))
            if row["where"] == "pi":
                self.runner._write_turn(self.runner._row(n), merged)
        if live and live.proc and live.proc.returncode is None:
            self.runner.session.say_to(live, self.runner.session.change_text(words_))
        elif live and live.route == "desk" or (row["where"] == "mac" and row["how"] == "desk"):
            self.runner.mac.relay_change(n, words_)
        elif live:
            live.early.append(words_)       # a Mac job still on its way to the desk or a session
        else:
            raise ValueError(f"{row['id']} can't take changes now; stop it and start it again with the change")
        self.runner._update(n, progress=f"changed: {words_[:120]}")
        log.info("job %s changed: %s", row["id"], words_[:120])
        return self.runner._rec(self.runner._row(n))

    def news(self, which: str, text: str) -> dict:
        """A job's one word to the listener before it is done."""
        self.runner._ensure_boot()
        text = " ".join((text or "").split())[:400]
        if not text:
            raise ValueError("no news to pass on")
        row = self.runner._find(which)
        if row["status"] != "running":
            raise ValueError(f"{row['id']} isn't running, so its news wasn't passed on")
        if row["news"]:
            raise ValueError(f"{row['id']} has already passed on its one piece of news; save the rest for the end")
        self.runner._update(row["n"], news=1)
        self.runner.reports.queue(row["n"], "news", text)
        return self.runner._rec(self.runner._row(row["n"]))

    def finish_mac(self, which: str, text: str, ok: bool = True) -> dict:
        """The desk on the Mac reporting a job's end (JobService.py done / failed over ssh)."""
        self.runner._ensure_boot()
        row = self.runner._find(which)
        text = (text or "").strip()
        if row["where"] != "mac":
            raise ValueError(f"{row['id']} runs on the Pi and reports through its own session")
        revived = row["status"] == "failed" and (row["error"] or "").startswith("restart")
        if row["status"] != "running" and not revived:
            raise ValueError(f"{row['id']} is already {row['status']}, so this wasn't taken")
        if ok:
            self.runner._finish(row["n"], "done", result=text or "It's done.", revive=revived)
        else:
            self.runner._finish(row["n"], "failed", error=f"mac: {text[:300]}", text=text or None, revive=revived)
        return self.runner._rec(self.runner._row(row["n"]))

    def resume(self, which: str = "latest", words_: str = "") -> dict:
        """Resume a failed or stopped job on its own session, with the speaker's words if given.
        "latest" is the job that ended last that way."""
        self.runner._ensure_boot()
        w = (which or "latest").strip().lower()
        if w in ("latest", "last", "newest", "it", ""):
            row = self.runner.db.execute("select * from jobs where status in ('failed', 'stopped') "
                                  "order by ended desc, n desc limit 1").fetchone()
            if not row:
                raise NoJob("no job has stopped short lately")
        else:
            row = self.runner._find(which)
        if row["status"] in ACTIVE:
            raise ValueError(f"{row['id']} is still {row['status']}; pass his words to it with change instead")
        if row["status"] == "done":
            raise ValueError(f"{row['id']} already finished; start a new job for anything more")
        words_ = " ".join((words_ or "").split())
        why = "it is being picked back up" + (f", with this to go on: {words_}" if words_ else "")
        self.runner._update(row["n"], status="queued", cut=why, resumes=row["resumes"] + 1, ended=None, error="",
                     reported=0, retry_at=0, progress="picking it back up where it stopped")
        log.info("job %s picked back up on his word", row["id"])
        self.runner._pump()
        return self.runner._rec(self.runner._row(row["n"]))
