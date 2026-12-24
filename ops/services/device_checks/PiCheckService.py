"""Checks and repairs Sunday's services on the Pi, and reads what is connected to the voice server."""
import json
import sys
import urllib.request

from services.device_checks.CheckCommandService import HOME, last_json, run
from services.device_checks.DeviceToolsService import READ_TOOLS, device_tools

DEVICES = HOME / "sunday-devices"


def check_pi():
    out = {"name": "Pi", "online": True, "problems": [], "fixed": []}
    for svc in ("voice-assistant", "sunday-phone", "sunday-devices"):
        rc, st = run(["systemctl", "is-active", svc])
        if st.strip() != "active":
            run(["sudo", "-n", "systemctl", "restart", svc], 90)
            rc, st = run(["systemctl", "is-active", svc])
            if st.strip() == "active":
                out["fixed"].append(f"{svc} was down; restarted")
            else:
                out["problems"].append(f"{svc} is {st.strip()} and would not restart")
    rc, st = run(["ss", "-ltn", "sport = :8794"])
    if ":8794" not in st:
        out["problems"].append("voice server is not listening on 8794")
    try:
        ping = urllib.request.Request("http://127.0.0.1:8796/mcp", method="POST", headers={"Content-Type": "application/json"},
                                      data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode())
        with urllib.request.urlopen(ping, timeout=10) as r:
            if json.loads(r.read()).get("result") != {}:
                out["problems"].append("the device manager (sunday-devices, :8796) answered a ping wrongly")
    except Exception as e:
        out["problems"].append(f"the device manager (sunday-devices, :8796) did not answer a ping: {e}")
    # A TV or computer that joined the house with no registry entry can't be named to the device
    # manager. Each one is its own problem, so one that stays 15 minutes is raised and a ticket asks
    # for its entry in ~/.config/owner/devices.json.
    rc, st = run([str(DEVICES / "venv" / "bin" / "python"), str(DEVICES / "services" / "devices" / "DeviceService.py"), "unknown"], 90)
    found = last_json(st)
    if rc != 0 or found is None:
        out["problems"].append(f"the new device check (DeviceService.py unknown) failed: {st.strip()[-300:]}")
    else:
        for f in found.get("unknown") or []:
            out["problems"].append(f"{f['say']} is in the house with no entry in ~/.config/owner/devices.json")
    # A service that no longer accepts the sign-in kept for it takes its devices away until it has a new one.
    rc, st = run([str(DEVICES / "venv" / "bin" / "python"), str(DEVICES / "services" / "devices" / "DeviceService.py"), "signins"], 90)
    kept = last_json(st)
    if rc != 0 or kept is None:
        out["problems"].append(f"the sign-in check (DeviceService.py signins) failed: {st.strip()[-300:]}")
    else:
        out["problems"] += [r["say"] for r in kept.get("refused") or []]
    # Who is home, and the thermostats set by it. A reading takes about 20 seconds when one is due, and
    # the first after the reader changes compiles it on the Mac mini.
    rc, st = run([str(DEVICES / "venv" / "bin" / "python"), str(DEVICES / "services" / "presences" / "PresenceService.py"), "tick"], 400)
    house = last_json(st)
    if rc != 0 or house is None:
        out["problems"].append(f"setting the thermostats by who is home (PresenceService.py tick) failed: {st.strip()[-300:]}")
    else:
        out["problems"] += house.get("problems") or []
    device_tools(out, "pi", lambda: last_json(run([sys.executable, "-c", READ_TOOLS])[1]),
                 lambda args: run([str(HOME / ".local" / "bin" / "claude"), *args], 60))
    try:
        with urllib.request.urlopen("https://sunday.tail1f78d7.ts.net/car/health", timeout=20) as r:
            ok = json.loads(r.read()).get("ok")
        if not ok:
            out["problems"].append("/car/health (the iPhone's way in) answered but not ok")
    except Exception as e:
        out["problems"].append(f"/car/health (the iPhone's way in) did not answer: {e}")
    return out


def clients_on_8794():
    rc, st = run(["ss", "-tn", "state", "established", "( sport = :8794 )"])
    return st
