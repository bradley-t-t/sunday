"""One run of the live push: the picture collected and pushed, and how the run went kept."""
import json
import subprocess
import sys
import time

from constants.live.LiveConstants import HOME, LABEL
from services.live.PiLinkService import PI, push, remote_path
from services.live.PresenceReadService import presence
from services.live.StoreHopService import kept_stores, read_stores

LAST = HOME / "Library" / "Caches" / (LABEL + ".json")


def collect() -> dict:
    now = time.time()
    doc = {"at": now, "machine": "mac", "presence": presence(now)}
    doc.update(read_stores(now))
    return doc


def last_run() -> dict:
    try:
        return json.loads(LAST.read_text())
    except (OSError, ValueError):
        return {}


def run_push(dest=None) -> int:
    """One run: push the picture, then read the stores for the run after this one. A line reaches
    the log only when the outcome changes.

    The push goes first and the read follows it. The read goes through the hop, and the hop takes anything from three to twenty-five seconds over
    this Mac's Tailscale proxy. Reading first put that wait in front of every single push, which
    left the file on the Pi over a minute old most minutes with nothing failing at all. Pushing
    first costs calendar and mail a minute of age, against the ten minutes LivePictureService.py
    says either as current for, and presence is still read fresh in this process every minute.
    """
    began = time.monotonic()
    now = time.time()
    doc = {"at": now, "machine": "mac", "presence": presence(now)}
    # No reading worth pushing: the first run after a restart, or a read that has been failing for
    # CARRY. Then this minute pays for the read, so a picture never goes without the sections.
    stores = kept_stores(now) or read_stores(now)
    doc.update(stores)
    error = None
    try:
        push(doc, dest)
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        error = "couldn't push to %s: %s" % (PI, e)
    # Read for the next run, with the push already landed, so no read's time is in front of a push.
    # What it found is what the log and the state below report: a hop that has started failing is
    # said in the minute it failed, not in the minute its reading is used.
    read = read_stores(time.time()) if stores.get("via") == "kept" else stores
    store_errors = read.get("errors") or {}
    carried = read.get("carried") or {}
    state = {"at": doc["at"], "ok": error is None, "error": error, "store_errors": store_errors,
             # Names only: the hop's message differs from drop to drop, and a line a minute saying
             # the same thing happened would bury the outcomes that changed.
             "carried": sorted(carried),
             "via": stores.get("via"), "read": read.get("via"),
             "took": round(time.monotonic() - began, 2),
             "events": len((doc.get("calendar") or {}).get("events") or []),
             "unread": (doc.get("mail") or {}).get("unread"), "dest": remote_path(dest)}
    before = last_run()
    if (before.get("ok"), before.get("error"), before.get("store_errors"),
            before.get("carried")) != (state["ok"], error, store_errors, state["carried"]):
        line = "pushed via %s" % state["via"] if error is None else error
        if store_errors:
            line += " (%s)" % "; ".join("%s: %s" % kv for kv in store_errors.items())
        if carried:
            line += " (kept the %s it last read: %s)" % (
                " and ".join(sorted(carried)), sorted(carried.values())[0])
        print(time.strftime("%Y-%m-%d %H:%M:%S"), line, file=sys.stderr, flush=True)
    try:
        LAST.parent.mkdir(parents=True, exist_ok=True)
        LAST.write_text(json.dumps(state))
    except OSError:
        pass
    return 0   # quiet either way: launchd has nothing to do about a Pi that is away
