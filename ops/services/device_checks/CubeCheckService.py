"""Checks the cube against the voice server, and restarts its agent when it has stopped talking to it."""
import json
import socket
import time

from services.device_checks.CheckCommandService import HOME, MINI, SSH, run
from services.device_checks.PiCheckService import clients_on_8794

try:
    CUBE_IP = json.loads((HOME / ".config" / "owner" / "owner.json").read_text())["cube"]["lan_ip"]
except (OSError, ValueError, KeyError):
    CUBE_IP = ""                   # check_cube reports it


def cube_answers():
    """Whether the cube is on the house network at all. Off the network there is nothing to restart.
    Its login is tried after the ping, so a cube that is up with ICMP blocked still counts as there."""
    rc, _ = run(["ping", "-c", "2", "-W", "2", CUBE_IP], 20)
    if rc == 0:
        return True
    try:
        with socket.create_connection((CUBE_IP, 22), timeout=5):
            return True
    except OSError:
        return False


def restart_cube():
    """(ok, what happened): the cube's agent restarted and back on the voice server.
    The cube takes the key the Mac mini deploys it with (`ssh cube`, deploy/deploy-cube.sh), so the
    restart goes through the Mac mini; the Pi has no login of its own and can't be given one while the
    cube is down."""
    rc, txt = run(SSH + [MINI, "ssh -o ConnectTimeout=10 -o BatchMode=yes cube '/etc/init.d/S99sunday restart'"], 120)
    if rc != 0:
        return False, (" ".join(txt.split())[-200:] or f"exit {rc}")
    # It reconnects as soon as its agent is up, so wait on the connection appearing, not on a clock.
    for _ in range(20):
        if f"{CUBE_IP}:" in clients_on_8794():
            return True, "back on the voice server"
        time.sleep(2)
    return False, "it restarted but did not come back on the voice server"


def check_cube(conns, state):
    out = {"name": "Cube (speaker)", "online": True, "problems": [], "fixed": []}
    if not CUBE_IP:
        out["problems"].append("the speaker can't be checked: cube.lan_ip is not in ~/.config/owner/owner.json")
        return out
    if f"{CUBE_IP}:" in conns:
        state["cube_restarted"] = False
        return out
    if not cube_answers():
        state["cube_restarted"] = False
        out["problems"].append("the speaker is off the house network: unplug its power and plug it back in")
        return out
    # On the network and not talking to the brain: its agent is wedged. One restart an outage, so a
    # cube that will not come back is reported instead of restarted every three minutes.
    if state.get("cube_restarted"):
        out["problems"].append("the speaker is on the house network but won't connect to the voice server: "
                               "restarting it didn't bring it back")
        return out
    state["cube_restarted"] = True
    ok, what = restart_cube()
    if ok:
        out["fixed"].append("the speaker had stopped talking to the voice server; restarted it")
    else:
        out["problems"].append("the speaker is on the house network but won't connect to the voice server: " + what)
    return out
