"""A Sensi thermostat through Sensi's own cloud, the way its app reaches it: a sign-in kept on the Pi
beside the registry (sensi.json, never in the repo) and one socket.io connection per command. The
thermostat pushes its state on connecting and after each change, so a change counts as done only once
the thermostat itself shows it."""

import asyncio
import fcntl
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from utils.devices.DeviceUtility import REGISTRY, STATE, DeviceError, log, read_json

SIGN_IN = REGISTRY.with_name("sensi.json")
TOKEN_URL = "https://oauth.sensiapi.io/token"
SOCKET_URL = "https://rt.sensiapi.io?capabilities=operating_mode_settings,fan_mode_settings"
SIGNED_OUT = "Sensi no longer accepts Sunday's sign-in. It needs a new refresh token in ~/.config/owner/sensi.json."
UNREACHABLE = "Sensi's service isn't answering, so the thermostats can't be reached."
MODES = ("heat", "cool", "auto", "off")
FANS = ("auto", "on")
# A misheard number is refused rather than sent. The thermostat itself goes from 45 to 99.
COLDEST, HOTTEST = 55, 85


class SignedOut(DeviceError):
    """Sensi refused the kept sign-in, which only a new one fixes."""


def access_token(renew: bool = False) -> str:
    """The token a connection needs. Sensi gives a new refresh token with each one and it is kept at once.
    Several processes use the one sign-in, so a lock lets one of them renew it at a time."""
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "sensi.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        kept = read_json(SIGN_IN, {}) or {}
        if not kept.get("refresh_token"):
            raise SignedOut(SIGNED_OUT)
        if not renew and kept.get("access_token") and kept.get("expires_at", 0) > time.time() + 300:
            return kept["access_token"]
        body = urllib.parse.urlencode({"grant_type": "refresh_token", **{
            k: kept[k] for k in ("client_id", "client_secret", "refresh_token")}}).encode()
        try:
            with urllib.request.urlopen(TOKEN_URL, body, timeout=15) as r:
                new = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                raise SignedOut(SIGNED_OUT) from e
            raise DeviceError(UNREACHABLE) from e
        except (OSError, ValueError) as e:
            raise DeviceError(UNREACHABLE) from e
        kept.update(access_token=new["access_token"], refresh_token=new.get("refresh_token") or kept["refresh_token"],
                    expires_at=time.time() + int(new.get("expires_in") or 0))
        tmp = SIGN_IN.with_suffix(".json.tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(kept, f)
        tmp.replace(SIGN_IN)
        return kept["access_token"]


def degrees(value) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else "unknown"


class SensiService:
    def __init__(self, device: dict):
        self.device = device
        self.name = device["name"]
        self.icd = device["sensi"]

    def _run(self, work):
        return asyncio.run(self._session(work))

    async def _session(self, work):
        import socketio
        for attempt in range(2):
            token = access_token(renew=attempt == 1)
            client = socketio.AsyncClient(reconnection=False)
            self.state, self.changed, refused = {}, asyncio.Event(), []

            def on_state(items):
                for item in items or []:
                    if item.get("icd_id") == self.icd and item.get("state"):
                        self.state.update(item["state"])
                        self.changed.set()

            client.on("state", on_state)
            client.on("connect_error", refused.append)
            try:
                await client.connect(SOCKET_URL, headers={"Authorization": f"bearer {token}"},
                                     socketio_path="/thermostat", transports=["websocket"], wait_timeout=10)
                if not await self._until(lambda s: "operating_mode" in s, 12):
                    raise DeviceError(f"{self.name} isn't in the Sensi account, or Sensi has nothing from it.")
                return await work(client)
            except socketio.exceptions.ConnectionError as e:
                expired = any(isinstance(r, dict) and "jwt" in str(r.get("message")) for r in refused)
                if not expired or attempt:
                    raise DeviceError(UNREACHABLE) from e
            finally:
                await client.disconnect()

    async def _until(self, true_of, seconds: float) -> bool:
        """Whether the thermostat's state comes to satisfy true_of, waiting on each push."""
        end = time.monotonic() + seconds
        while not true_of(self.state):
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), end - time.monotonic())
            except asyncio.TimeoutError:
                return False
        return True

    async def _send(self, client, event: str, body: dict, shows) -> None:
        """Sends one change and waits for the thermostat to show it. Showing it ends the wait, whether or not
        Sensi has answered the request, and the log says which came first and how long it took."""
        import socketio
        if shows(self.state):
            return
        began, answered = time.monotonic(), "Sensi had not answered yet"
        shown = asyncio.create_task(self._until(shows, 20))
        asked = asyncio.create_task(client.call(event, {"icd_id": self.icd, **body}, timeout=20))
        try:
            await asyncio.wait({shown, asked}, return_when=asyncio.FIRST_COMPLETED)
            if not shown.done():
                try:
                    answer = await asked
                except socketio.exceptions.TimeoutError:
                    answer = None
                answered = f"Sensi answered after {time.monotonic() - began:.1f} s"
                for part in answer if isinstance(answer, (list, tuple)) else [answer]:
                    if isinstance(part, dict) and part.get("error"):
                        why = part["error"]
                        raise DeviceError(f"{self.name} refused that: {why.get('description', why) if isinstance(why, dict) else why}.")
            if not await shown:
                raise DeviceError(f"{self.name} was asked, but hasn't shown the change. It reads: {self._reading()}")
            log(f"{self.device['id']} {event} shown after {time.monotonic() - began:.1f} s, {answered}")
        finally:
            shown.cancel()
            asked.cancel()
            await asyncio.gather(shown, asked, return_exceptions=True)

    def _set_to(self) -> str:
        s, mode = self.state, self.state.get("operating_mode")
        heat, cool = degrees(s.get("current_heat_temp")), degrees(s.get("current_cool_temp"))
        return {"heat": f"heating to {heat}", "aux": f"on auxiliary heat to {heat}", "cool": f"cooling to {cool}",
                "auto": f"on auto, heating below {heat} and cooling above {cool}", "off": "off"}.get(mode, str(mode))

    def _reading(self) -> str:
        s = self.state
        if s.get("status") != "online":
            return f"{self.name} is offline to Sensi."
        demand = s.get("demand_status") or {}
        now = ("The heat is running." if demand.get("heat") or demand.get("aux") else
               "The air conditioning is running." if demand.get("cool") else
               "The fan is running." if demand.get("fan") or s.get("fan_mode") == "on" else "Nothing is running.")
        return (f"{self.name} reads {degrees(s.get('display_temp'))} degrees and {degrees(s.get('humidity'))}% humidity. "
                f"It's {self._set_to()}. {now}")

    def _answer(self) -> dict:
        s = self.state
        return {"device": self.device["id"], "name": self.name, "online": s.get("status") == "online",
                "temperature": s.get("display_temp"), "humidity": s.get("humidity"), "mode": s.get("operating_mode"),
                "heat_to": s.get("current_heat_temp"), "cool_to": s.get("current_cool_temp"), "fan": s.get("fan_mode"),
                "schedule": s.get("scheduling"), "hold": s.get("hold_mode"), "say": self._reading()}

    def status(self) -> dict:
        async def work(client):
            return self._answer()
        return self._run(work)

    def thermostat(self, temperature: int | None = None, mode: str | None = None, fan: str | None = None) -> dict:
        """Sets the mode, then the temperature, then the fan, each only when given."""
        if temperature is None and mode is None and fan is None:
            raise DeviceError(f"What should {self.name} be set to: a temperature, a mode or the fan?")
        if mode is not None and mode not in MODES:
            raise DeviceError(f"{self.name}'s modes are {', '.join(MODES)}, not {mode}.")
        if fan is not None and fan not in FANS:
            raise DeviceError(f"{self.name}'s fan goes to auto or on, not {fan}.")
        if temperature is not None and not COLDEST <= temperature <= HOTTEST:
            raise DeviceError(f"Sunday sets the thermostats from {COLDEST} to {HOTTEST} degrees, not {temperature}.")

        async def work(client):
            if self.state.get("status") != "online":
                raise DeviceError(self._reading())
            if temperature is not None and (mode or self.state["operating_mode"]) == "off":
                raise DeviceError(f"{self.name} is off. Name a mode with the temperature: heat, cool or auto.")
            if mode is not None:
                await self._send(client, "set_operating_mode", {"value": mode}, lambda s: s.get("operating_mode") == mode)
            if temperature is not None:
                for side, target in self._targets(temperature):
                    await self._send(client, "set_temperature",
                                     {"scale": self.state.get("display_scale", "f"), "mode": side, "target_temp": target},
                                     lambda s, side=side, target=target: s.get(f"current_{side}_temp") == target)
            if fan is not None:
                await self._send(client, "set_fan_mode", {"value": fan}, lambda s: s.get("fan_mode") == fan)
            return {"ok": True, **self._answer()}
        return self._run(work)

    def hold(self, heat: int, cool: int) -> dict:
        """Auto between two set points, with the thermostat's own schedule off so nothing moves them later."""
        if not COLDEST <= heat <= cool - 2 <= HOTTEST - 2:
            raise DeviceError(f"{self.name} can't hold {heat} to {cool} degrees.")

        async def work(client):
            if self.state.get("status") != "online":
                raise DeviceError(self._reading())
            await self._send(client, "set_control", {"icd_id": [self.icd], "mode": "off"},
                             lambda s: s.get("scheduling") == "off")
            await self._send(client, "set_operating_mode", {"value": "auto"}, lambda s: s.get("operating_mode") == "auto")
            # The one that moves away from the other goes first, so the two never cross.
            points = [("cool", cool), ("heat", heat)]
            if cool < self.state["current_heat_temp"] + (self.state.get("deadband") or 2):
                points.reverse()
            for side, target in points:
                await self._send(client, "set_temperature",
                                 {"scale": self.state.get("display_scale", "f"), "mode": side, "target_temp": target},
                                 lambda s, side=side, target=target: s.get(f"current_{side}_temp") == target)
            return {"ok": True, **self._answer()}
        return self._run(work)

    def _targets(self, wanted: int) -> list[tuple[str, int]]:
        """The set points to send, in order. On auto there are two, held apart by the deadband: the one
        that brings the room to the wanted temperature gets it, and the other is moved only when it is
        too close, first, so the two never cross."""
        mode = self.state["operating_mode"]
        if mode in ("heat", "cool"):
            return [(mode, wanted)]
        if mode != "auto":
            raise DeviceError(f"{self.name} is on {mode}. Name a mode with the temperature: heat, cool or auto.")
        gap = self.state.get("deadband") or 2
        if wanted >= self.state.get("display_temp", wanted):
            other = max(self.state["current_cool_temp"], wanted + gap)
            return [("cool", other), ("heat", wanted)]
        other = min(self.state["current_heat_temp"], wanted - gap)
        return [("heat", other), ("cool", wanted)]
