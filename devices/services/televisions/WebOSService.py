"""An LG webOS TV over its local websocket API (aiowebostv). The TV asks once, on its screen, to
allow Sunday; the key it then gives is kept in state/webos-<id>.json and used from then on."""

import asyncio
import re
import subprocess
import sys
import time
from pathlib import Path

from services.connections.ConnectionService import wake_on_lan
from services.discoveries.DiscoveryService import locate, remember, remembered
from utils.devices.DeviceUtility import STATE, DeviceError, log, read_json, write_json

KEYS = {
    "home": "HOME", "back": "BACK", "exit": "EXIT", "up": "UP", "down": "DOWN", "left": "LEFT",
    "right": "RIGHT", "select": "ENTER", "ok": "ENTER", "enter": "ENTER", "play": "PLAY", "pause": "PAUSE",
    "stop": "STOP", "rewind": "REWIND", "fastforward": "FASTFORWARD", "forward": "FASTFORWARD",
    "info": "INFO", "menu": "MENU", "settings": "MENU", "guide": "GUIDE", "mute": "MUTE",
    "volumeup": "VOLUMEUP", "volumedown": "VOLUMEDOWN", "channelup": "CHANNELUP", "channeldown": "CHANNELDOWN",
    "captions": "CC", "cc": "CC", "inputs": "INPUT_HUB", "red": "RED", "green": "GREEN", "yellow": "YELLOW",
    "blue": "BLUE", **{str(n): str(n) for n in range(10)},
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9+]+", " ", (text or "").lower()).strip()


class WebOSService:
    def __init__(self, device: dict):
        self.device = device
        self.name = device["name"]
        self.keyfile = STATE / f"webos-{device['id']}.json"

    def _key(self) -> str | None:
        return (read_json(self.keyfile, {}) or {}).get("client_key")

    def _run(self, work, pairing: bool = False):
        return asyncio.run(self._session(work, pairing))

    async def _session(self, work, pairing: bool):
        from aiowebostv import WebOsClient
        import aiowebostv.webos_client as client_module
        if pairing:
            client_module.RECEIVE_TIMEOUT = 120
        elif not self._key():
            self._ask_to_pair()
        last, tried = None, set()
        # The last known address first; the TV is only looked for on the network when that one fails.
        for find in (lambda: remembered(self.device), lambda: locate(self.device)):
            ip = find()
            if not ip or ip in tried:
                continue
            tried.add(ip)
            client = WebOsClient(ip, self._key(), connect_timeout=8 if not pairing else 130)
            try:
                await client.connect()
            except Exception as e:  # the library raises several kinds for an unreachable or refusing TV
                last = e
                await client.disconnect()
                continue
            try:
                remember(self.device, ip)
                if client.client_key and client.client_key != self._key():
                    write_json(self.keyfile, {"client_key": client.client_key, "paired": time.strftime("%Y-%m-%d")})
                    log(f"{self.device['id']}: paired")
                return await work(client)
            finally:
                await client.disconnect()
        if last and "pair" in type(last).__name__.lower():
            raise DeviceError(f"{self.name} refused Sunday ({last}). Pair it again and press Allow on the TV.")
        raise DeviceError(f"{self.name} isn't answering. It's off or on standby without network wake.")

    def _ask_to_pair(self) -> None:
        """Puts the Allow prompt on the TV in the background, at most once every two minutes."""
        marker = STATE / f"webos-{self.device['id']}.pairing"
        if not marker.exists() or time.time() - marker.stat().st_mtime > 130:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
            service = Path(__file__).resolve().parents[1] / "devices" / "DeviceService.py"
            subprocess.Popen([sys.executable, str(service), "pair", self.device["id"]], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        raise DeviceError(f"{self.name} is asking on its screen to allow Sunday. Press Allow with its remote, "
                          "then ask again.")

    def pair(self) -> dict:
        async def work(client):
            return {"ok": True, "say": f"{self.name} allowed Sunday."}
        return self._run(work, pairing=True)

    # What every device answers

    def status(self) -> dict:
        async def work(client):
            s = client.tv_state
            app = s.apps.get(s.current_app_id or "", {}).get("title") or s.current_app_id
            for source in (s.inputs or {}).values():
                if source.get("appId") == s.current_app_id:
                    app = source.get("label") or app
            return {"device": self.device["id"], "name": self.name, "online": True, "power": "on" if s.is_on else "standby",
                    "app": app, "volume": s.volume, "muted": s.muted,
                    "say": f"{self.name} is {'on' + (', on ' + app if app else '') if s.is_on else 'off'}"
                           + (f", volume {s.volume}{' and muted' if s.muted else ''}." if s.is_on else ".")}
        try:
            return self._run(work)
        except DeviceError as e:
            if "allow" in str(e):
                raise
            return {"device": self.device["id"], "name": self.name, "online": False, "power": "off",
                    "say": f"{self.name} is off.", "note": str(e)}

    def power(self, action: str) -> dict:
        if action in ("on", "wake"):
            wake_on_lan(self.device.get("mac", []))
            for _ in range(10):
                time.sleep(2)
                try:
                    if self.status().get("online"):
                        return {"ok": True, "say": f"{self.name} is on."}
                except DeviceError:
                    pass
            raise DeviceError(f"{self.name} didn't wake. On the TV: Settings, General, Devices, TV Management "
                              "(or Mobile TV On), Turn on via Wi-Fi.")

        async def work(client):
            if action in ("off", "sleep", "shutdown"):
                await client.power_off()
                return {"ok": True, "say": f"{self.name} is turning off."}
            if action == "screen_off":
                await client.set_screen_state(False)
                return {"ok": True, "say": f"{self.name}'s screen is off and the sound plays on."}
            if action == "screen_on":
                await client.set_screen_state(True)
                return {"ok": True, "say": f"{self.name}'s screen is back on."}
            raise DeviceError(f"{self.name} can be turned on, off, screen_off or screen_on, not {action}.")
        return self._run(work)

    def volume(self, action: str, amount: int | None = None) -> dict:
        async def work(client):
            if action == "set":
                level = max(0, min(int(amount or 0), 100))
                await client.set_volume(level)
                return {"ok": True, "say": f"{self.name}'s volume is {level}."}
            if action in ("up", "down"):
                level = max(0, min((client.tv_state.volume or 0) + (1 if action == "up" else -1) * int(amount or 2), 100))
                await client.set_volume(level)
                return {"ok": True, "say": f"{self.name}'s volume is {level}."}
            if action in ("mute", "unmute"):
                await client.set_mute(action == "mute")
                return {"ok": True, "say": f"{self.name} is {action}d."}
            raise DeviceError(f"Volume on {self.name} goes up, down, mute, unmute or set.")
        return self._run(work)

    def keys(self, keys: list[str]) -> dict:
        names = []
        for raw in keys:
            key = KEYS.get(_norm(raw).replace(" ", ""))
            if not key:
                raise DeviceError(f"{self.name} has no {raw} button. It has: {', '.join(sorted(KEYS))}.")
            names.append(key)

        async def work(client):
            for i, key in enumerate(names):
                if i:
                    await asyncio.sleep(0.2)
                await client.button(key)
            return {"ok": True, "pressed": names, "say": f"Pressed {', '.join(names)} on {self.name}."}
        return self._run(work)

    def apps(self) -> list[dict]:
        async def work(client):
            s = client.tv_state
            listed = [{"id": k, "name": v.get("title"), "type": "app"} for k, v in (s.apps or {}).items()]
            listed += [{"id": v.get("id"), "name": v.get("label"), "type": "input"} for v in (s.inputs or {}).values()]
            return listed
        return self._run(work)

    def open(self, target: str) -> dict:
        want = _norm(target)

        async def work(client):
            s = client.tv_state
            inputs = [(v.get("id"), v.get("label")) for v in (s.inputs or {}).values()]
            apps = [(k, v.get("title")) for k, v in (s.apps or {}).items()]
            for kind, pool in (("input", inputs), ("app", apps)):
                for match in (lambda n: _norm(n) == want, lambda n: want in _norm(n)):
                    for ident, label in pool:
                        if label and match(label):
                            if kind == "input":
                                await client.set_input(ident)
                            else:
                                await client.launch_app(ident)
                            return {"ok": True, "app": label, "say": f"Opening {label} on {self.name}."}
            names = ", ".join(label for _, label in inputs + apps if label)
            raise DeviceError(f"{self.name} has no app or input called {target}. It has: {names}.")
        return self._run(work)

    def type_text(self, text: str) -> dict:
        async def work(client):
            await client.request("com.webos.service.ime/insertText", {"text": text, "replace": 0})
            return {"ok": True, "say": f"Typed it on {self.name}."}
        return self._run(work)

    def notify(self, message: str) -> dict:
        async def work(client):
            await client.send_message(message)
            return {"ok": True, "say": f"It's on {self.name}'s screen."}
        return self._run(work)
