#!/usr/bin/env python3
"""Where each kind of fact lives, read live from its source. Usage: [voice]; with no name it prints the map."""

import hashlib
import importlib.util
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parents[2]  # the top of server/
try:
    from constants.profiles import OwnerConfig as owner_config  # the owner's names and hosts; see OwnerConfig.py
except ImportError:  # run as a script, sys.path starts at services/facts, not the top of server/
    _spec = importlib.util.spec_from_file_location("owner_config", str(HERE / "constants" / "profiles" / "OwnerConfig.py"))
    owner_config = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(owner_config)

HOUSTON = ZoneInfo("America/Chicago")

MAP = owner_config.render((HERE / "constants" / "prompts" / "facts_map_prompt.txt").read_text(encoding="utf-8").removesuffix("\n"))


def said_day(d: date) -> str:
    today = datetime.now(HOUSTON).date()
    if d == today:
        return "today"
    if d == today - timedelta(days=1):
        return "yesterday"
    return d.strftime("%A %B ") + str(d.day) + ("" if d.year == today.year else f", {d.year}")


def now() -> str:
    return datetime.now(HOUSTON).strftime("%-I:%M %p")


def moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def when_said(value: str) -> str:
    t = moment(value).astimezone(HOUSTON)
    return f"{said_day(t.date())} at {t.strftime('%-I:%M %p')}"


def blob(path: Path) -> str:
    """The file's git blob id, so it compares with the commit's tree without a checkout here."""
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def voice():
    """Whether voice server work is finished and live: uncommitted Mac changes are open work, and a file
    here that differs from the latest commit on main is not yet deployed. Work lands on main by pull
    request, so the Mac checkout's own HEAD falls behind it; the comparison is with origin/main, fetched first."""
    repo = owner_config.get("desk.home", "").rstrip("/") + "/Development/GitHub/AI/sunday"
    p = subprocess.run(["ssh", "-o", "ConnectTimeout=10", owner_config.get("desk.ssh", ""),
                        f"cd {repo} && git fetch -q origin main && git log -1 --format=%ct%x09%s origin/main "
                        f"&& git ls-tree -r origin/main server/ && echo -- && git status --short"],
                       capture_output=True, text=True, timeout=40)
    if p.returncode or "--" not in p.stdout.split("\n"):
        sys.exit("couldn't read the voice server's checkout on the Mac: " + (p.stderr.strip() or "no answer"))
    head, rest = p.stdout.split("\n--\n", 1) if "\n--\n" in p.stdout else (p.stdout, "")
    first, *tree = head.strip().splitlines()
    at, subject = first.split("\t", 1)
    subject = subject.split(":")[0]      # the headline, before the detail a commit goes on with
    open_files = [ln[3:] for ln in rest.splitlines() if ln.strip()]
    # Only what the deploy copied (deploy-server.sh lists it in data/deployed.txt, one path under server/ a line): a tool run by
    # hand and never deployed is no part of what runs.
    listed = HERE / "data" / "deployed.txt"
    names = set(listed.read_text().split()) if listed.exists() else None
    stale = []
    for ln in tree:
        meta, path = ln.split("\t", 1)
        rel = path[len("server/"):] if path.startswith("server/") else path   # its path under the server top
        here = HERE / rel
        if names is not None and rel not in names:
            continue
        if meta.split()[1] == "blob" and here.is_file() and blob(here) != meta.split()[2]:
            stale.append(rel)
    started = subprocess.run(["systemctl", "show", "voice-assistant", "-p", "ActiveEnterTimestamp", "--value"],
                             capture_output=True, text=True).stdout.strip()
    active = subprocess.run(["systemctl", "is-active", "voice-assistant"], capture_output=True, text=True).stdout.strip()
    committed = when_said(datetime.fromtimestamp(int(at), timezone.utc).isoformat())
    me = owner_config.render("{assistant}")
    out = [(f"Work on {me} itself is still open: {len(open_files)} file"
            f"{'s are' if len(open_files) != 1 else ' is'} changed on the Mac and not committed "
            f"({', '.join(open_files[:6])}).") if open_files
           else f"No work on {me} itself is open: nothing is changed and uncommitted on the Mac."]
    out.append(f"The latest fix to {me} is not live: this Pi runs code that differs from the latest commit in "
               f"{', '.join(stale)}." if stale
               else f"Every committed fix to {me} is live: this Pi runs the latest commit, \"{subject}\", made "
                    f"{committed}.")
    if started:
        t = datetime.strptime(" ".join(started.split()[1:3]), "%Y-%m-%d %H:%M:%S").replace(tzinfo=HOUSTON)
        out.append(f"The voice server is {active}, running since {when_said(t.isoformat())}.")
    print(" ".join(out) + f" (Read at {now()}.)")


PROBES = {"voice": voice}


def main(argv):
    if not argv:
        print(MAP)
        return
    name = argv[0]
    if name not in PROBES:
        sys.exit(f"no probe called {name}: {', '.join(PROBES)}\n\n{MAP}")
    PROBES[name]()


if __name__ == "__main__":
    main(sys.argv[1:])
