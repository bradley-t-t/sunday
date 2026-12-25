#!/usr/bin/env python3
"""Checks and repairs Sunday on the Pi, the PC, both Macs and the cube. A sleeping machine counts as offline, not broken."""
import json
import sys
import time
from pathlib import Path

# voice-autodeploy.sh puts services/device_checks beside this file in ~/bin. A copy installed without
# it finds it in the checkout this file came from.
sys.path.append(str(Path.home() / "voice-src" / "Sunday" / "ops"))
from services.device_checks.CheckCommandService import DIR, log, now  # noqa: E402
from services.device_checks.CubeCheckService import check_cube  # noqa: E402
from services.device_checks.MacCheckService import MAC_MINI, MACBOOK, check_mac  # noqa: E402
from services.device_checks.PiCheckService import check_pi, clients_on_8794  # noqa: E402
from services.device_checks.PopupReleaseService import main_popup  # noqa: E402
from services.device_checks.WindowsCheckService import check_windows  # noqa: E402

STATE = DIR / "state.json"
REPORT = DIR / "report.md"
# A problem the check could not repair that has lasted this long goes in the run's ROUTINE-STATUS
# line, so routine-run.py files a ticket; most last one or two checks while an app restarts.
LASTING = 15 * 60


def main():
    DIR.mkdir(parents=True, exist_ok=True)
    try:
        state = json.loads(STATE.read_text())
    except FileNotFoundError:
        state = {}
    except (OSError, ValueError) as e:
        log(f"state not read, started afresh: {type(e).__name__}: {e}")
        state = {}
    tree, app, files, res = main_popup()
    results = [check_pi()]
    results.append(check_windows(state, tree, app, files, res))
    results += [check_mac(mac, state, tree, app, files) for mac in (MACBOOK, MAC_MINI)]
    results.append(check_cube(clients_on_8794(), state))
    # Each problem by its device and the words before any detail, so the same fault reads the same
    # from run to run, with the time it was first seen; a fault gone from this run is dropped.
    since = state.get("problems_since") or {}
    t = time.time()
    current = {f"{r['name']}: {p.split(': ', 1)[0].strip()}" for r in results for p in r["problems"]}
    state["problems_since"] = {k: since.get(k, t) for k in sorted(current)}
    lasting = [k for k, first in state["problems_since"].items() if t - first >= LASTING]
    STATE.write_text(json.dumps(state, indent=1))

    stamp = now().strftime("%b %-d, %Y %-I:%M %p CT")
    lines = ["# Sunday on every device", "", f"Last check: {stamp} (every 3 minutes; main popup {(tree or '?')[:7]})", ""]
    for r in results:
        if not r["online"]:
            status = "offline"
        elif r["problems"]:
            status = "NEEDS ATTENTION"
        else:
            status = "good"
        lines.append(f"## {r['name']}: {status}")
        if r.get("note"):
            lines.append(f"- {r['note']}")
        if r.get("code"):
            lines.append(f"- app code: {r['code']}")
        if r.get("checkout"):
            lines.append(f"- {r['checkout']}")
        for f in r["fixed"]:
            lines.append(f"- fixed: {f}")
        for p in r["problems"]:
            lines.append(f"- problem: {p}")
        lines.append("")
    REPORT.write_text("\n".join(lines))
    summary = "; ".join(f"{r['name']}={'offline' if not r['online'] else ('bad' if r['problems'] else 'good')}" for r in results)
    log(summary + "".join(f" | {r['name']} fixed: {f}" for r in results for f in r["fixed"])
        + "".join(f" | {r['name']} problem: {p}" for r in results for p in r["problems"]))
    if "--report" in sys.argv:
        print(REPORT.read_text())
    # routine-deliver.py closes this routine's ticket only on a run whose log it reads as ok, and
    # that reading needs a status line, so a clean run says which device was in which state.
    if lasting:
        print("ROUTINE-STATUS: attention Sunday has a device problem the check could not repair "
              "for 15 minutes: " + "; ".join(lasting))
    else:
        print("ROUTINE-STATUS: ok " + summary)


if __name__ == "__main__":
    main()
