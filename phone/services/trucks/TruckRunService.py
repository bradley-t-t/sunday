"""The truck routine's runs in state/routine.json, and the lock a run holds on its slot for as long as it lives."""
import contextlib
import fcntl
import threading

from constants.cars.CarConfig import STATE
from services.files.CarFileService import log, read_json, write_json

RUNS = STATE / "routine.json"
RUNS_LOCK = STATE / "routine.lock"
KEEP_RUNS = 100


@contextlib.contextmanager
def runs_locked():
    """Held over a read of RUNS and its write: the gateway and the cron run are two processes. A lock that can't be had
    is logged and done without, since a truck left cold is worse than a run lost from the list."""
    held = None
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        held = open(RUNS_LOCK, "w")
        fcntl.flock(held, fcntl.LOCK_EX)
    except OSError as e:
        log("routine: runs not locked: %s" % e)
    try:
        yield
    finally:
        if held:
            held.close()


def kept_runs() -> list:
    """Every run in RUNS, unfinished ones included."""
    got = read_json(RUNS).get("runs")
    return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []


def put_run(run):
    """Put run in RUNS, in place of what it said before. Called inside runs_locked()."""
    try:
        write_json(RUNS, {"runs": ([r for r in kept_runs() if r.get("id") != run["id"]] + [run])[-KEEP_RUNS:]}, indent=1)
    except OSError as e:
        log("routine: run not kept: %s" % e)


def keep_run(run):
    with runs_locked():
        put_run(run)


def _slot_lock(slot):
    return open(STATE / ("routine-%s.lock" % slot), "w")


def take_slot(slot):
    """The slot's lock, held until it is closed or this process dies. Raises BlockingIOError while another run holds it.
    None when it can't be had at all, which is logged."""
    held = None
    try:
        held = _slot_lock(slot)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return held
    except BlockingIOError:
        held.close()
        raise
    except OSError as e:
        log("routine: %s not locked: %s" % (slot, e))
        return None


def wait_slot(slot, seconds) -> bool:
    """True once no run holds the slot, False when one still does after so many seconds."""
    free = threading.Event()

    def wait():
        try:
            with _slot_lock(slot) as held:
                fcntl.flock(held, fcntl.LOCK_EX)
        except OSError as e:
            log("routine: %s not waited for: %s" % (slot, e))
        free.set()
    threading.Thread(target=wait, daemon=True).start()
    return free.wait(max(0.0, seconds))
