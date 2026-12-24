"""The calendar and mail as the Mac mini reads them, by way of the Pi, and the last reading kept for a
minute whose read fails."""
import json
import os
import shlex
import subprocess

from constants.live.LiveConstants import HOME, LABEL, SYSTEM_PYTHON
from services.live.PiLinkService import SSH, hang_up, to_pi

# Calendar and mail as they were last read, so a minute whose read failed can push what it had
# rather than a picture with neither section in it.
STORES = HOME / "Library" / "Caches" / (LABEL + ".stores.json")
# How old a kept reading may be and still be worth pushing. LivePictureService.py stops saying
# either section as current at ten minutes (its STALE), so a reading past that buys the reader
# nothing, and the failure becomes the honest thing to send.
CARRY = 10 * 60
# The Mac whose calendar and mail are read, and where the autodeploy keeps MacLive.py on it.
SOURCE = os.environ.get("SUNDAY_LIVE_SOURCE") or "trenton-mini"
SOURCE_COPY = ".sunday/live/clients/MacLive.py"


def read_through_hop(now) -> dict:
    """The calendar and mail as the Mac mini reads them, asked for by way of the Pi."""
    far = " ".join(shlex.quote(x) for x in (SYSTEM_PYTHON, SOURCE_COPY, "read"))
    inner = " ".join(shlex.quote(x) for x in SSH + [SOURCE, far])
    try:
        p = subprocess.run(to_pi(inner), capture_output=True, text=True, timeout=20)
        got = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        got, p = None, e
    if not isinstance(got, dict):
        why = getattr(p, "stderr", "") or str(p)
        # A timeout carries whatever it had read undecoded, even where the run asked for text, so
        # this is bytes exactly when the hop is slow rather than shut: the case it must describe.
        why = why.decode("utf-8", "replace") if isinstance(why, bytes) else why
        why = (why.strip().splitlines() or ["no answer"])[-1][:200]
        hang_up()
        return {"errors": {"calendar": "the hop failed: " + why, "mail": "the hop failed: " + why}}
    got["via"] = "hop"
    return got


def _kept() -> dict:
    try:
        return json.loads(STORES.read_text())
    except (OSError, ValueError):
        return {}


def _keep(stores) -> None:
    """Remember this minute's sections. A carried section is written back with the "at" it was read
    at, not this minute's, so it keeps ageing out of CARRY. A write that fails costs the next failed
    read its fallback and nothing else."""
    had = _kept()
    had.update({name: stores[name] for name in ("calendar", "mail") if isinstance(stores.get(name), dict)})
    try:
        STORES.parent.mkdir(parents=True, exist_ok=True)
        STORES.write_text(json.dumps(had))
    except OSError:
        pass


def carry(stores, now) -> None:
    """Fill a section whose read failed with its last reading, named under "carried", while that is under CARRY old, so
    a dropped hop doesn't look like both stores failing. An older one stays in "errors", which the Pi's watchdog reports."""
    errors = stores.get("errors") if isinstance(stores.get("errors"), dict) else {}
    kept, carried = _kept(), {}
    for name in ("calendar", "mail"):
        was = kept.get(name) if name in errors else None
        at = was.get("at") if isinstance(was, dict) else None
        if not isinstance(at, (int, float)) or not -120 <= now - at <= CARRY:
            continue
        stores[name] = was
        carried[name] = errors.pop(name)
    if carried:
        stores["carried"] = carried
    if errors:
        stores["errors"] = errors
    else:
        stores.pop("errors", None)
    _keep(stores)


def read_stores(now) -> dict:
    """Calendar and mail, read and kept for whatever asks next."""
    stores = read_through_hop(now)
    carry(stores, now)
    return stores


def kept_stores(now) -> dict:
    """Calendar and mail as they were last read, for a push that must not wait on the read. Empty
    when either section is missing or has aged past CARRY, which is when the read has to be made
    before the push instead."""
    kept, out = _kept(), {}
    for name in ("calendar", "mail"):
        was = kept.get(name)
        at = was.get("at") if isinstance(was, dict) else None
        if not isinstance(at, (int, float)) or not -120 <= now - at <= CARRY:
            return {}
        out[name] = was
    out["via"] = "kept"
    return out
