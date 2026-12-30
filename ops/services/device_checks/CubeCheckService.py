"""Checks the cube against the voice server, restarts its agent when it has stopped talking to it, and keeps its files on main."""
import json
import socket
import time

from services.device_checks.CheckCommandService import HOME, MINI, SSH, log, now, run
from services.device_checks.PiCheckService import clients_on_8794
from services.device_checks.PopupReleaseService import BRANCH, REPO

try:
    CUBE_IP = json.loads((HOME / ".config" / "owner" / "owner.json").read_text())["cube"]["lan_ip"]
except (OSError, ValueError, KeyError):
    CUBE_IP = ""                   # check_cube reports it


# What deploy/deploy-cube.sh puts on the cube, and the scripts that do it.
CUBE_PATHS = ("cube", "deploy/cube", "deploy/deploy-cube.sh", "popup/constants/wake-words")
# Runs on the Mac mini, which holds the cube's key, from a worktree of main. An update stops the cube listening
# for a few seconds, so it waits for a minute with nothing in the cube's log and for its mute button to be off,
# since a restart turns the microphones back on.
CUBE_SYNC = r"""
set -eu
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
R=$HOME/Development/GitHub/AI/sunday
T=$(mktemp -d /tmp/sunday-cube.XXXXXX)
trap 'git -C "$R" worktree remove --force "$T/w" 2>/dev/null; rm -rf "$T"' EXIT
git -C "$R" fetch -q origin main
git -C "$R" worktree add -q --detach "$T/w" origin/main
cd "$T/w"
B=$(deploy/deploy-cube.sh behind < /dev/null)
echo behind= $B
[ -n "$B" ] && [ "$UPDATE" = 1 ] || exit 0
ssh -n cube '[ -z "$(find /tmp/sunday.log -mmin -1)" ] && [ "$(cat /sys/class/gpio/gpio438/value)" = 1 ]' || { echo waits=1; exit 0; }
deploy/deploy-cube.sh < /dev/null
B=$(deploy/deploy-cube.sh behind < /dev/null)
echo left= $B
"""


def cube_files(out, state):
    """Compares the cube's files with main when main's copy moves and once a day, and updates a cube that is behind.
    A failed update is tried once per copy and day, since each try restarts the cube."""
    _, main = run(["git", "-C", str(REPO), "log", "-1", "--format=%H", BRANCH, "--", *CUBE_PATHS])
    want = f"{main.strip()} {now():%Y-%m-%d}"
    if main.strip() and state.get("cube_files") == want:
        out["code"] = "matches main"
        return
    out["code"] = "not confirmed"
    update = state.get("cube_tried") != want
    rc, txt = run(SSH + [MINI, "sh -s"], 600, inp=f"UPDATE={int(update)}\n{CUBE_SYNC}")
    got = dict(l.split("=", 1) for l in txt.splitlines() if l.startswith(("behind=", "waits=", "left=")))
    behind = ", ".join(got.get("behind", "").split())
    if "behind" not in got:
        out["problems"].append("couldn't read the speaker's files to compare them with main: " + (txt.strip()[-200:] or f"exit {rc}"))
    elif not behind or got.get("left", "?").strip() == "":
        state["cube_files"], out["code"] = want, "matches main"
        if behind:
            log(f"cube deploy: {behind}")
            out["fixed"].append(f"the speaker was behind main ({behind}); updated it and restarted it")
    elif "waits" in got:
        out["problems"].append(f"the speaker is behind main: {behind}; the update waits until it has been quiet for a minute with its microphones on")
    elif not update:
        out["problems"].append(f"the speaker is behind main: {behind}; its last update failed, and the next try is tomorrow or when main's copy changes")
    else:
        state["cube_tried"] = want
        out["problems"].append(f"the speaker is behind main: {behind}; the update failed: " + (got.get("left") or txt.strip()[-300:]))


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
        cube_files(out, state)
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
