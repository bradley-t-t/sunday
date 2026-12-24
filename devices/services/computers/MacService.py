"""The Mac over SSH. Commands run as the signed-in user, so osascript and open reach the desktop."""

import json
import shlex
import time

from services.connections.ConnectionService import ssh, wake_on_lan
from utils.devices.DeviceUtility import DeviceError, last_json

STATUS = r"""
batt=$(pmset -g batt | grep -Eo '[0-9]+%;[^;]*' | head -1)
vol=$(osascript -e 'output volume of (get volume settings)' 2>/dev/null)
muted=$(osascript -e 'output muted of (get volume settings)' 2>/dev/null)
front=$(osascript -e 'tell application "System Events" to get name of first process whose frontmost is true' 2>/dev/null)
idle=$(ioreg -c IOHIDSystem | awk '/HIDIdleTime/ {print int($NF/1000000000); exit}')
locked=$(python3 -c 'import Quartz; d=Quartz.CGSessionCopyCurrentDictionary() or {}; print(bool(d.get("CGSSessionScreenIsLocked")))' 2>/dev/null)
printf '{"battery":"%s","volume":"%s","muted":"%s","front":"%s","idle":"%s","locked":"%s","uptime":"%s"}\n' \
  "$batt" "$vol" "$muted" "$front" "$idle" "$locked" "$(uptime | sed 's/.*up \([^,]*\),.*/\1/')"
"""


class MacService:
    def __init__(self, device: dict):
        self.device = device
        self.name = device["name"]
        self.host = device["ssh"]

    def _do(self, command: str, timeout: float = 20) -> str:
        code, out = ssh(self.host, command, timeout)
        if code == 255:
            raise DeviceError(f"The {self.name} isn't answering. It's asleep or away from the network.")
        if code != 0:
            raise DeviceError(f"The {self.name} refused that: {out[-200:]}")
        return out

    def _osa(self, script: str) -> str:
        return self._do(f"osascript -e {shlex.quote(script)}")

    def status(self) -> dict:
        code, out = ssh(self.host, STATUS, 20)
        if code == 255:
            return {"device": self.device["id"], "name": self.name, "online": False, "power": "asleep or away",
                    "say": f"The {self.name} isn't answering, so it's asleep or away from home."}
        s = last_json(out)
        if s is None:
            raise DeviceError(f"The {self.name} answered oddly: {out[-200:]}")
        locked = s.get("locked") == "True"
        say = (f"The {self.name} is awake{', locked' if locked else ''}, battery {s['battery'].split(';')[0]}, "
               f"volume {s['volume']}{' muted' if s['muted'] == 'true' else ''}"
               + (f", {s['front']} in front." if s.get("front") and not locked else "."))
        return {"device": self.device["id"], "name": self.name, "online": True, "power": "on", "locked": locked,
                "battery": s["battery"], "volume": s["volume"], "muted": s["muted"] == "true",
                "front_app": s["front"], "idle_seconds": s["idle"], "uptime": s["uptime"], "say": say}

    def power(self, action: str) -> dict:
        if action in ("on", "wake"):
            if ssh(self.host, "true", 10)[0] == 0:
                self._do("caffeinate -u -t 2")
                return {"ok": True, "say": f"The {self.name} is awake."}
            wake_on_lan(self.device.get("mac", []))
            for _ in range(6):
                time.sleep(3)
                if ssh(self.host, "caffeinate -u -t 2", 10)[0] == 0:
                    return {"ok": True, "say": f"The {self.name} is awake."}
            raise DeviceError(f"The {self.name} is asleep and won't wake over the network. Open its lid or press a key.")
        commands = {
            "sleep": ("pmset sleepnow", "is going to sleep"),
            "lock": ("pmset displaysleepnow", "is locked"),
            "screen_off": ("pmset displaysleepnow", "has its screen off"),
            "restart": ("osascript -e 'tell application \"System Events\" to restart'", "is restarting"),
            "shutdown": ("osascript -e 'tell application \"System Events\" to shut down'", "is shutting down"),
            "off": ("osascript -e 'tell application \"System Events\" to shut down'", "is shutting down"),
        }
        if action not in commands:
            raise DeviceError(f"The {self.name} can wake, sleep, lock, screen_off, restart or shutdown.")
        command, said = commands[action]
        self._do(command)
        return {"ok": True, "say": f"The {self.name} {said}."}

    def volume(self, action: str, amount: int | None = None) -> dict:
        if action == "set":
            level = max(0, min(int(amount or 0), 100))
            self._osa(f"set volume output volume {level} without output muted")
        elif action in ("up", "down"):
            step = int(amount or 10) * (1 if action == "up" else -1)
            self._osa(f"set volume output volume ((output volume of (get volume settings)) + {step}) without output muted")
        elif action in ("mute", "unmute"):
            self._osa(f"set volume {'with' if action == 'mute' else 'without'} output muted")
        else:
            raise DeviceError(f"Volume on the {self.name} goes up, down, mute, unmute or set.")
        level = self._osa("output volume of (get volume settings)")
        return {"ok": True, "volume": level, "say": f"The {self.name} is {'muted' if action == 'mute' else 'at volume ' + level}."}

    def keys(self, keys: list[str]) -> dict:
        raise DeviceError(f"The {self.name} has no remote buttons. Open an app or a page on it instead.")

    def apps(self) -> list[dict]:
        out = self._do("ls /Applications /System/Applications | grep '\\.app$'")
        return [{"id": n, "name": n[:-4], "type": "app"} for n in sorted(set(out.splitlines()))]

    def open(self, target: str) -> dict:
        if "://" in target or target.startswith("www."):
            url = target if "://" in target else "https://" + target
            self._do(f"open {shlex.quote(url)}")
            return {"ok": True, "say": f"It's open on the {self.name}."}
        self._do(f"open -a {shlex.quote(target)}")
        return {"ok": True, "say": f"{target} is open on the {self.name}."}

    def type_text(self, text: str) -> dict:
        raise DeviceError(f"I don't type into the {self.name}'s apps blind. Open the thing you want instead.")

    def notify(self, message: str) -> dict:
        self._osa(f"display notification {json.dumps(message)} with title \"Sunday\"")
        return {"ok": True, "say": f"It's on the {self.name}'s screen."}
