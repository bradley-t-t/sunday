"""A Roku TV through Roku's External Control Protocol on port 8060 (plain HTTP on the LAN)."""

import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from services.connections.ConnectionService import wake_on_lan
from services.discoveries.DiscoveryService import locate, remember, remembered
from utils.devices.DeviceUtility import DeviceError

LIMITED = ("{name} is set to Limited for mobile apps, so it only takes remote buttons. On the TV: Settings, "
           "System, Advanced system settings, Control by mobile apps, Network access: Permissive.")

PORT = 8060
GUESS_S = 1.5               # how long the last known address gets to connect before the TV is looked for
BETWEEN_KEYS_S = 0.12       # a Roku drops a key sent too soon after the one before

KEYS = {
    "home": "Home", "back": "Back", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "select": "Select", "ok": "Select", "enter": "Enter", "play": "Play", "pause": "Play",
    "playpause": "Play", "rewind": "Rev", "fastforward": "Fwd", "forward": "Fwd", "replay": "InstantReplay",
    "info": "Info", "options": "Info", "star": "Info", "search": "Search", "backspace": "Backspace",
    "volumeup": "VolumeUp", "volumedown": "VolumeDown", "mute": "VolumeMute", "power": "Power",
    "poweron": "PowerOn", "poweroff": "PowerOff", "channelup": "ChannelUp", "channeldown": "ChannelDown",
    "livetv": "InputTuner", "hdmi1": "InputHDMI1", "hdmi2": "InputHDMI2", "hdmi3": "InputHDMI3",
    "hdmi4": "InputHDMI4", "av": "InputAV1",
}

# Channel ids for the common apps, for a TV in Limited mode, which won't list its apps.
KNOWN_APPS = {
    "netflix": "12", "prime video": "13", "amazon prime video": "13", "youtube": "837", "hulu": "2285",
    "disney plus": "291097", "disney+": "291097", "max": "61322", "hbo max": "61322",
    "the roku channel": "151908", "roku channel": "151908", "apple tv": "551012", "peacock": "593099",
    "paramount plus": "31440", "paramount+": "31440", "spotify": "22297", "pluto tv": "74519",
    "tubi": "41468", "youtube tv": "195316", "sling tv": "46041", "espn": "34376", "plex": "13535",
    "live tv": "tvinput.dtv", "hdmi 1": "tvinput.hdmi1", "hdmi 2": "tvinput.hdmi2",
    "hdmi 3": "tvinput.hdmi3", "hdmi 4": "tvinput.hdmi4", "av": "tvinput.cvbs",
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9+]+", " ", text.lower()).strip()


class RokuService:
    def __init__(self, device: dict):
        self.device = device
        self.name = device["name"]
        self.ip = None

    # The wire

    def _http(self, path: str, method: str = "GET", timeout: float = 8) -> tuple[int, str]:
        req = urllib.request.Request(f"http://{self.ip}:{PORT}{path}", method=method,
                                     data=b"" if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")

    def _reach(self, wake: bool = False, failed: str | None = None) -> None:
        """Finds the TV, past an address that just failed. Only a command to turn it on wakes it from
        deep standby."""
        if self.ip:
            return
        for attempt in range(3 if wake else 2):
            for ip in dict.fromkeys(filter(None, [remembered(self.device), locate(self.device) if attempt else None])):
                if ip == failed and not attempt:
                    continue
                self.ip = ip
                try:
                    status, body = self._http("/query/device-info", timeout=8)
                except OSError:
                    continue
                if status in (200, 403):
                    remember(self.device, ip)
                    return
            if attempt == 1 and wake:
                wake_on_lan(self.device.get("mac", []))
                time.sleep(4)
        self.ip = None
        raise DeviceError(f"{self.name} isn't answering on the network: it's in deep standby, unplugged or off its Wi-Fi.")

    def _send(self, path: str, method: str = "GET") -> tuple[int, str]:
        """Goes straight to the address the TV last had, and only looks for it when that doesn't answer,
        so a key press is one request rather than a check and then the press."""
        if not self.ip and (known := remembered(self.device)):
            # Only whether it connects: a TV waking from idle can take seconds to answer, but a wrong
            # address doesn't connect at all.
            try:
                socket.create_connection((known, PORT), timeout=GUESS_S).close()
                self.ip = known
            except OSError:
                self._reach(failed=known)
        self._reach()
        return self._http(path, method)

    def _get(self, path: str) -> str:
        status, body = self._send(path)
        if "Limited mode" in body or status == 403:
            raise DeviceError(LIMITED.format(name=self.name))
        if status != 200:
            raise DeviceError(f"{self.name} refused {path} ({status}).")
        return body

    def _post(self, path: str) -> None:
        status, body = self._send(path, "POST")
        if "Limited mode" in body or status == 403:
            raise DeviceError(LIMITED.format(name=self.name))
        if status not in (200, 202, 204):
            raise DeviceError(f"{self.name} refused {path} ({status}).")

    def _press(self, key: str) -> None:
        self._post(f"/keypress/{urllib.parse.quote(key)}")

    # What every device answers

    def status(self) -> dict:
        info = ET.fromstring(self._get("/query/device-info"))
        power = (info.findtext("power-mode") or "").strip()
        on = power == "PowerOn"
        out = {"device": self.device["id"], "name": self.name, "online": True, "ip": self.ip,
               "power": "on" if on else "standby", "power_mode": power}
        if on:
            try:
                app = ET.fromstring(self._get("/query/active-app"))
                current = app.find("app")
                saver = app.find("screensaver")
                home = current is not None and current.get("type") == "home"
                out["app"] = "the home screen" if home else (current.text if current is not None else None)
                if saver is not None:
                    out["screensaver"] = saver.text
            except DeviceError as e:
                out["app"] = None
                out["note"] = str(e)
        out["say"] = f"{self.name} is {'on' + (', on ' + out['app'] if out.get('app') else '') if on else 'off'}."
        return out

    def power(self, action: str) -> dict:
        if action in ("on", "wake"):
            self._reach(wake=True)
            self._press("PowerOn")
        elif action in ("off", "sleep", "shutdown"):
            self._press("PowerOff")
        elif action == "toggle":
            self._press("Power")
        else:
            raise DeviceError(f"{self.name} can be turned on or off, not {action}.")
        return {"ok": True, "say": f"{self.name} is turning {'on' if action in ('on', 'wake') else 'off'}."}

    def volume(self, action: str, amount: int | None = None) -> dict:
        steps = max(1, min(int(amount or 1), 100))
        if action == "up":
            for _ in range(steps):
                self._press("VolumeUp")
        elif action == "down":
            for _ in range(steps):
                self._press("VolumeDown")
        elif action in ("mute", "unmute", "toggle_mute"):
            self._press("VolumeMute")
        elif action == "set":
            # Roku reports no volume level, so a level is reached from zero.
            for _ in range(60):
                self._press("VolumeDown")
            for _ in range(max(0, min(int(amount or 0), 100))):
                self._press("VolumeUp")
        else:
            raise DeviceError(f"Volume on {self.name} goes up, down, mute or set.")
        what = {"up": f"up {steps}", "down": f"down {steps}", "set": f"to {amount}"}.get(action, "muted or unmuted")
        return {"ok": True, "say": f"{self.name}'s volume is {what}."}

    def keys(self, keys: list[str]) -> dict:
        pressed = []
        for raw in keys:
            key = KEYS.get(_norm(raw).replace(" ", ""))
            if not key:
                raise DeviceError(f"{self.name} has no {raw} button. It has: {', '.join(sorted(KEYS))}.")
            if pressed:
                time.sleep(BETWEEN_KEYS_S)
            self._press(key)
            pressed.append(key)
        return {"ok": True, "pressed": pressed, "say": f"Pressed {', '.join(pressed)} on {self.name}."}

    def apps(self) -> list[dict]:
        root = ET.fromstring(self._get("/query/apps"))
        return [{"id": a.get("id"), "name": a.text, "type": a.get("type")} for a in root.findall("app")]

    def open(self, target: str) -> dict:
        want = _norm(target)
        app_id, label = None, target
        try:
            listed = self.apps()
            exact = [a for a in listed if _norm(a["name"] or "") == want]
            loose = [a for a in listed if want and want in _norm(a["name"] or "")]
            pick = (exact or loose or [None])[0]
            if pick:
                app_id, label = pick["id"], pick["name"]
        except DeviceError:
            listed = None
        if not app_id:
            app_id = KNOWN_APPS.get(want)
        if not app_id:
            names = ", ".join(a["name"] for a in listed or [])
            raise DeviceError(f"{self.name} has no app called {target}." + (f" It has: {names}." if names else ""))
        self._post(f"/launch/{urllib.parse.quote(app_id)}")
        return {"ok": True, "app": label, "say": f"Opening {label} on {self.name}."}

    def type_text(self, text: str) -> dict:
        for ch in text:
            self._post(f"/keypress/Lit_{urllib.parse.quote(ch, safe='')}")
        return {"ok": True, "say": f"Typed it on {self.name}."}

    def notify(self, message: str) -> dict:
        raise DeviceError("A Roku TV can't show a message from outside it.")
