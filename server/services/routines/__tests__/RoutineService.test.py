#!/usr/bin/env python3
"""python3 server/services/routines/__tests__/RoutineService.test.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from services.routines import RoutineService as routines

RUN = "/home/sunday/bin/routine-run.py"
LOGS = "/home/sunday/routine-logs"
CRONTAB = f"""SHELL=/bin/bash
# The error routine. The tick reads the queue cheaply.
*/10 * * * *  {RUN} error-monitor -- /home/sunday/bin/error-monitor-tick.sh

# The daily maintenance routine. One turn a day.
0 3 * * *    {RUN} portfolio-speed-scores -- flock -n -E 75 {LOGS}/portfolio-speed-scores.lock /home/sunday/bin/portfolio-speed-scores-run.sh

# Client billing: reads every client's billing.
0 8 * * *     {RUN} client-monitor -- flock -n {LOGS}/client-monitor.lock /home/sunday/bin/with-credential.py a=B -- python3 /x/client_monitor.py

# The truck routine, on the Pi's own clock (nothing on the phone fires it). Weekdays at 6:25 it starts.
25 6 * * 1-5  {RUN} truck-routine -- /usr/bin/python3 /home/sunday/sunday-phone/CarRoutine.py run morning
55 16 * * *   {RUN} truck-routine -- /usr/bin/python3 /home/sunday/sunday-phone/CarRoutine.py run evening
33 7 * * *  {RUN} wait-guard-count -- /usr/bin/python3 /home/sunday/bin/wait-guard-count.py
7,22,37,52 * * * * /usr/bin/python3 /home/sunday/bin/routine-watchdog.py
"""
LEDGER = """2026-12-15T09:00:08Z\tportfolio-speed-scores\tok\t0\t1.0\t
2026-12-15T10:00:08Z\tportfolio-speed-scores\tattention\t0\t799.9\tROUTINE-STATUS: attention add the credential
2026-12-15T11:00:08Z\tportfolio-speed-scores\tskip\t75\t0.0\tbusy
2026-12-15T14:00:02Z\tclient-monitor\tfail\t1\t15.3\texit 1: no key
2026-12-16T01:20:02Z\terror-monitor\tok\t0\t2.3\tno output reached routine-run.py
broken line
"""

with tempfile.TemporaryDirectory() as folder:
    routines.LOGS = Path(folder)
    routines.LEDGER = Path(folder) / "run-ledger.tsv"
    routines.LEDGER.write_text(LEDGER)
    routines._crontab = lambda: CRONTAB
    routines._procs = lambda: [f"python3 {RUN} client-monitor -- flock", f"python3 {RUN} error-monitor-2 -- x"]
    rows = {r["id"]: r for r in routines.cron_routines()}
    said = routines.brief(rows.values())
    routines.LEDGER.unlink()
    bare = routines.cron_routines()

got = {key: (r["result"], r["went"]) for key, r in rows.items()}
assert got == {
    "core:error-monitor": ("ok", "ok"),
    "core:portfolio-speed-scores": ("attention", "attention"),      # a skip is no result
    "core:client-monitor": ("running", "failed"),              # running doesn't hide the last one
    "core:truck-routine": ("", ""), "core:truck-routine-2": ("", ""),
    "core:wait-guard-count": ("", ""), "core:routine-watchdog": ("", ""),
}, got
assert rows["core:wait-guard-count"]["name"] == "Wait guard count", rows["core:wait-guard-count"]["name"]
assert rows["core:error-monitor"]["summary"] == ""
assert "result: failed | running now | exit 1: no key" in said, said
assert "result: attention | add the credential" in said, said
assert said.count("none on record") == 4, said
assert all(r["went"] == "" for r in bare)
print("ok: the routine list")
