"""The work in progress the popups are told of."""

import os
import time
from pathlib import Path

from services.claude_sessions.VoiceSessionService import pool
from services.outputs.SpeechOutService import active, broadcast

TASK_MAX_AGE = 5 * 3600    # a reporter that died without saying "end" is dropped after this


def owner_of(pid: int) -> str | None:
    """The question being answered by the Claude process that pid runs under, if any."""
    procs = {c.proc.pid: c for c in pool if c.proc and c.proc.returncode is None}
    for _ in range(40):
        if pid in procs:
            return procs[pid].owner
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat[stat.rindex(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            return None
        if pid <= 1:
            return None
    return None


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat[stat.rindex(")") + 2] != "Z"    # exited, waiting on its parent
    except (OSError, ValueError, IndexError):
        return True


def task(state: str, tid: str, kind: str = "", label: str = "", status: str = "", pid: int = 0):
    """Start, update or end one item of work the popups are told of."""
    now = time.time()
    for k in [k for k, e in active.items() if now - e["started"] > TASK_MAX_AGE]:
        active.pop(k)
        broadcast(type="task", state="end", id=k)
    if state == "start":
        owner = tid[2:] if tid.startswith("q-") else owner_of(pid) if pid else None
        if owner and not tid.startswith("q-") and "q-" + owner not in active:
            return      # its question has already ended; its work goes with it
        active[tid] = {"type": "task", "state": "start", "id": tid, "kind": kind,
                       "label": " ".join(label.split())[:120], "status": status or "Working", "started": now,
                       "pid": pid, "owner": owner}
        broadcast(**active[tid])
    elif state == "update" and tid in active:
        active[tid]["status"] = status
        broadcast(type="task", state="update", id=tid, status=status)
    elif state == "end" and active.pop(tid, None) is not None:
        broadcast(type="task", state="end", id=tid)


def end_owned(qid: str):
    """A question has ended, however it ended: so has everything it started."""
    for k, e in list(active.items()):
        if k == "q-" + qid or e.get("owner") == qid:
            task("end", k)
