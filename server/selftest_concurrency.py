#!/usr/bin/env python3
"""Jobs and questions at once: three jobs started and two questions asked back to back, none
of them waiting for another, and every one of them still answered at once.

It sends to /ask (as text, with no sound) without waiting between them: three harmless jobs,
each making a file in a test folder of its own under /tmp,

    Start a job: in the folder /tmp/sunday-jobtest-<n>, create a file named done.txt
    containing the word ready, then tell me it's done.          (n = 1, 2, 3)

and then "What time is it?" and "What's the capital of Australia?". It passes when

  - every /ask came back with its first line within --max-first-line (2.5 s): the server's
    timing.first_line_s, or the wall time when the reply carries no timing;
  - GET /jobs shows all three jobs done within --jobs-timeout (240 s) of the first request;
  - each /tmp/sunday-jobtest-<n>/done.txt exists and says "ready";
  - GET /jobs/reports holds a report from each of the three jobs.

Run it on the Pi beside the server under test (it reads the test files locally):

    python3 selftest_concurrency.py --port 8795
    python3 selftest_concurrency.py --port 8794 --live      # the live server: only on purpose

It refuses port 8794, the live server, unless --live is given: the jobs are real work on the
server it is pointed at. It stops before sending anything when GET /jobs does not answer
with JSON, since a server without jobs would take the job requests as ordinary turns.
Exit 0 on PASS, 1 on FAIL, 2 on refusing to run.

/jobs and /jobs/reports are read loosely: a list, or an object holding one ("jobs", "reports",
"items"), or an object keyed by job id.
A job is ours when it is new since the run began (by id) and mentions its test folder; it is
done when its state/status says done (done, finished, complete(d), succeeded, success, ok,
reported), "done" is true, or it has a finished/done/ended time. A report is a job's when it
names the job's id (as its key, or in job/job_id/jid/id) or mentions the job's test folder.
"""
import argparse
import json
import pathlib
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request

import selftest_latency
from util import VOICE_PORT_DEFAULT as LIVE_PORT

JOB_TEXT = ("Start a job: in the folder /tmp/sunday-jobtest-{n}, create a file named done.txt "
            "containing the word ready, then tell me it's done.")
QUESTIONS = ["What time is it?", "What's the capital of Australia?"]
JOBS = (1, 2, 3)
DONE = {"done", "finished", "complete", "completed", "succeeded", "success", "ok", "reported"}
FAILED = {"failed", "failure", "error", "errored", "cancelled", "canceled", "killed", "timeout",
          "timed out", "timed_out", "stopped", "abandoned", "dead"}


def folder(n: int) -> pathlib.Path:
    return pathlib.Path(f"/tmp/sunday-jobtest-{n}")


def get_json(host: str, port: int, path: str, timeout: float = 10):
    """GET path as JSON: (value, None), or (None, what went wrong)."""
    try:
        with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code} {e.reason}"
    except (urllib.error.URLError, OSError) as e:
        return None, f"{type(e).__name__}: {getattr(e, 'reason', e)}"
    try:
        return json.loads(raw), None
    except ValueError:
        return None, f"not JSON: {raw[:120]!r}"


def entries(value, keys=("jobs", "reports", "items", "results")) -> list[dict]:
    """A list of dicts out of whatever shape the server answered with; a dict keyed by id gets
    the key back as "_key"."""
    if isinstance(value, dict):
        for k in keys:
            if isinstance(value.get(k), (list, dict)):
                return entries(value[k], keys)
        out = []
        for k, v in value.items():
            if isinstance(v, dict):
                out.append({**v, "_key": k})
            elif isinstance(v, list):
                out += [{**x, "_key": k} if isinstance(x, dict) else {"text": x, "_key": k} for x in v]
            else:
                out.append({"text": v, "_key": k})
        return out
    if isinstance(value, list):
        return [x if isinstance(x, dict) else {"text": x} for x in value]
    return []


def job_id(j: dict):
    for k in ("id", "job_id", "jid", "_key", "name"):
        v = j.get(k)
        if isinstance(v, (str, int)) and str(v):
            return str(v)
    return None


def job_state(j: dict) -> str:
    for k in ("state", "status", "phase"):
        v = j.get(k)
        if isinstance(v, str) and v.strip():
            s = v.strip().lower()
            return "done" if s in DONE else "failed" if s in FAILED else s
    if j.get("done") is True:
        return "done"
    for k in ("finished_at", "done_at", "ended_at", "finished", "ended"):
        if j.get(k):
            return "done"
    return "unknown"


def mentions(x, n: int) -> bool:
    return f"sunday-jobtest-{n}" in json.dumps(x, ensure_ascii=False).lower()


def ask(host: str, port: int, text: str, timeout: float, out: dict):
    out["sent"] = time.time()
    got = selftest_latency.ask(host, port, text, timeout)
    body = got["body"]
    out.update(wall_s=got["wall_s"], error=got["error"], body=body)
    timing = body.get("timing") if isinstance(body.get("timing"), dict) else {}
    try:
        out["first_line_s"] = round(float(timing["first_line_s"]), 3)
        out["timed_by"] = "server"
    except (KeyError, TypeError, ValueError):
        out["first_line_s"], out["timed_by"] = out["wall_s"], "wall"
    out["said"] = body.get("said", "")
    out["first_line"] = timing.get("first_line", "")


def short(s, n=70) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "~"


def _args(argv):
    ap = argparse.ArgumentParser(description="Three jobs and two questions at once against /ask.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--live", action="store_true", help=f"allow port {LIVE_PORT}, the live server")
    ap.add_argument("--max-first-line", type=float, default=2.5, help="first-line limit per /ask, s (2.5)")
    ap.add_argument("--jobs-timeout", type=float, default=240, help="all jobs done within, s (240)")
    ap.add_argument("--ask-timeout", type=float, default=90, help="client timeout per /ask, s (90)")
    ap.add_argument("--stagger", type=float, default=0.05,
                    help="seconds between sending one request and the next, never waiting for a reply (0.05)")
    ap.add_argument("--poll", type=float, default=3, help="seconds between GET /jobs polls (3)")
    ap.add_argument("--out", help="also write the details as JSON here")
    return ap.parse_args(argv)


def _send(a):
    """Every request at once: (what was sent, with room for what comes back; the threads; when it began)."""
    sends = [("job", n, JOB_TEXT.format(n=n)) for n in JOBS] + [("question", i, q) for i, q in enumerate(QUESTIONS, 1)]
    asks = [{"kind": k, "n": n, "text": t} for k, n, t in sends]
    t0 = time.monotonic()
    threads = []
    for i, rec in enumerate(asks):
        th = threading.Thread(target=ask, args=(a.host, a.port, rec["text"], a.ask_timeout, rec), daemon=True)
        th.start()
        threads.append(th)
        if a.stagger and i < len(asks) - 1:
            time.sleep(a.stagger)
    print(f"sent {len(asks)} requests in {time.monotonic() - t0:.2f} s; watching /jobs for up to {a.jobs_timeout:g} s")
    return asks, threads, t0


class _Watch:
    """What has been seen of the jobs so far."""

    def __init__(self, old):
        self.old = old                          # ids of the jobs from before this run
        self.ours: dict[int, dict] = {}         # n -> the job as last seen
        self.done_at: dict[int, float] = {}     # n -> seconds from the first request
        self.failed: dict[int, str] = {}
        self.reports: dict[int, dict] = {}
        self.jobs_err = self.reports_err = None


def _see_jobs(a, w, t0, now):
    """One look at /jobs."""
    value, w.jobs_err = get_json(a.host, a.port, "/jobs")
    if value is not None:
        fresh = [j for j in entries(value) if job_id(j) not in w.old]
        for n in JOBS:
            mine = [j for j in fresh if mentions(j, n)]
            if mine:
                w.ours[n] = mine[-1]
                state = job_state(mine[-1])
                if state == "done" and n not in w.done_at:
                    w.done_at[n] = round(now - t0, 1)
                    print(f"  job {n} done at {w.done_at[n]:.1f} s (id {job_id(mine[-1])})")
                elif state == "failed" and n not in w.failed:
                    w.failed[n] = str(mine[-1].get("state") or mine[-1].get("status") or "failed")
                    print(f"  job {n} {w.failed[n]} at {now - t0:.1f} s (id {job_id(mine[-1])})")


def _see_reports(a, w):
    """One look at /jobs/reports."""
    if any(n in w.ours for n in JOBS):
        value, w.reports_err = get_json(a.host, a.port, "/jobs/reports")
        if value is not None:
            for rep in entries(value):
                for n in JOBS:
                    if n in w.reports:
                        continue
                    jid = job_id(w.ours[n]) if n in w.ours else None
                    named = jid is not None and any(
                        str(rep.get(k)) == jid for k in ("_key", "job", "job_id", "jid", "id"))
                    if named or mentions(rep, n):
                        w.reports[n] = rep


def _watch(a, w, t0):
    """Polls until every job is settled and reported, or the time is up."""
    deadline = t0 + a.jobs_timeout
    while True:
        now = time.monotonic()
        _see_jobs(a, w, t0, now)
        _see_reports(a, w)
        settled = all(n in w.done_at or n in w.failed for n in JOBS)
        if (settled and all(n in w.reports for n in JOBS)) or now >= deadline:
            break
        if settled and now >= min(deadline, t0 + max(w.done_at.values(), default=0) + 30):
            break  # every job is settled; a report that has not come 30 s after the last is not coming
        time.sleep(a.poll)


def _ask_rows(a, asks) -> list:
    """A row for each request: how soon its first line came."""
    rows = []
    for rec in asks:
        label = f"ask {'job ' + str(rec['n']) if rec['kind'] == 'job' else short(rec['text'], 34)}"
        if rec.get("wall_s") is None:
            rows.append((label, False, "-", f"{a.max_first_line:g} s", "no reply"))
            continue
        ok = not rec["error"] and rec["first_line_s"] <= a.max_first_line
        detail = f"ERROR {rec['error']}" if rec["error"] else \
            f"{rec['timed_by']}; {short(rec.get('first_line') or rec.get('said'), 60)!r}"
        rows.append((label + " first line", ok, f"{rec['first_line_s']:.2f} s", f"{a.max_first_line:g} s", detail))
    return rows


def _job_rows(a, w) -> list:
    """A row for each job: whether it was done in time."""
    rows = []
    for n in JOBS:
        if n in w.done_at:
            rows.append((f"job {n} done", True, f"{w.done_at[n]:.1f} s", f"{a.jobs_timeout:g} s", f"id {job_id(w.ours[n])}"))
        elif n in w.failed:
            rows.append((f"job {n} done", False, w.failed[n], f"{a.jobs_timeout:g} s", f"id {job_id(w.ours[n])}"))
        elif n in w.ours:
            rows.append((f"job {n} done", False, job_state(w.ours[n]), f"{a.jobs_timeout:g} s",
                         f"id {job_id(w.ours[n])}, not done in time"))
        else:
            rows.append((f"job {n} done", False, "-", f"{a.jobs_timeout:g} s",
                         f"no new job in /jobs mentions {folder(n)}" + (f" ({w.jobs_err})" if w.jobs_err else "")))
    return rows


def _result_rows(w) -> list:
    """Rows for the file each job left and the report it gave."""
    rows = []
    for n in JOBS:
        f = folder(n) / "done.txt"
        try:
            text = f.read_text().strip()
            rows.append((f"file {f}", "ready" in text.lower(), repr(short(text, 20)), "'ready'", ""))
        except OSError as e:
            rows.append((f"file {f}", False, "-", "'ready'", type(e).__name__))
    for n in JOBS:
        rep = w.reports.get(n)
        text = next((rep.get(k) for k in ("text", "report", "said", "message", "summary") if rep and rep.get(k)), "") if rep else ""
        rows.append((f"report from job {n}", rep is not None, "yes" if rep else "-", "",
                     repr(short(text or (json.dumps(rep) if rep else ""), 60)) if rep else
                     ("GET /jobs/reports: " + w.reports_err if w.reports_err else "none names it")))
    return rows


def _print_rows(a, rows, passed, t0):
    """The table, and how many passed."""
    widths = [max(len(str(r[i])) for r in rows + [("check", "", "value", "limit", "")]) for i in (0, 2, 3)]
    print()
    print(f"{'check'.ljust(widths[0])}  result  {'value'.rjust(widths[1])}  {'limit'.rjust(widths[2])}  detail")
    for check, ok, value, limit, detail in rows:
        print(f"{check.ljust(widths[0])}  {'PASS' if ok else 'FAIL':<6}  {str(value).rjust(widths[1])}  "
              f"{str(limit).rjust(widths[2])}  {detail}")
    print(f"\n{'PASS' if passed else 'FAIL'}: {sum(r[1] for r in rows)}/{len(rows)} checks passed "
          f"against {a.host}:{a.port} in {time.monotonic() - t0:.0f} s")


def main(argv=None) -> int:
    a = _args(argv)

    if a.port == LIVE_PORT and not a.live:
        print(f"refusing to run against port {LIVE_PORT}, the live server: the jobs are real work there. "
              f"Pass --live to do it on purpose.")
        return 2

    before, err = get_json(a.host, a.port, "/jobs")
    if err:
        print(f"FAIL  GET /jobs on {a.host}:{a.port} before starting: {err}. Not the server with jobs? Nothing sent.")
        return 1
    old = {job_id(j) for j in entries(before)} - {None}

    for n in JOBS:  # a done.txt left from an earlier run would pass without the job doing anything
        if folder(n).exists():
            shutil.rmtree(folder(n), ignore_errors=True)
        if folder(n).exists():
            print(f"FAIL  cannot clear {folder(n)} from an earlier run. Nothing sent.")
            return 1

    # His own pool keeps a warm session for each question that can be worked on at once; /ask
    # gets as many before the burst (GET /ask?warm=3), so a cold start isn't what is measured.
    warm, err = get_json(a.host, a.port, "/ask?warm=3", timeout=90)
    print(f"warm /ask sessions: {warm.get('warm') if isinstance(warm, dict) else err}")
    time.sleep(6)   # a session just started takes a few seconds to be ready, as his always are

    asks, threads, t0 = _send(a)
    w = _Watch(old)
    _watch(a, w, t0)

    for th in threads:
        th.join(timeout=max(0.0, t0 + a.ask_timeout + 5 - time.monotonic()))

    # (check, ok, value, limit, detail)
    rows = _ask_rows(a, asks) + _job_rows(a, w) + _result_rows(w)
    passed = all(r[1] for r in rows)
    _print_rows(a, rows, passed, t0)
    if a.out:
        pathlib.Path(a.out).expanduser().write_text(json.dumps(
            {"pass": passed, "port": a.port, "asks": asks, "jobs": w.ours, "done_at": w.done_at, "failed": w.failed,
             "reports": w.reports, "checks": [dict(zip(("check", "ok", "value", "limit", "detail"), r)) for r in rows]},
            indent=1, default=str) + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
