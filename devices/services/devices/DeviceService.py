#!/usr/bin/env python3
"""The house's devices, by name: the registry, finding one from how a person says it, and one
call shape for every kind. Also the command line:

    DeviceService.py list
    DeviceService.py status <device>
    DeviceService.py power <device> on|off|wake|sleep|lock|screen_off|screen_on|restart|shutdown
    DeviceService.py volume <device> up|down|mute|unmute|set [amount]
    DeviceService.py keys <device> <key> [key ...]
    DeviceService.py open <device> <app, input or URL>
    DeviceService.py type <device> <text>
    DeviceService.py notify <device> <message>
    DeviceService.py apps <device>
    DeviceService.py thermostat <device> [degrees] [heat|cool|auto|off] [fan_auto|fan_on]
    DeviceService.py pair <device>
    DeviceService.py unknown
    DeviceService.py signins

`unknown` lists the TVs and computers in the house that the device manager could drive but has no
entry for. `signins` lists the services that no longer accept Sunday's sign-in. Each prints one JSON
line; `say` is the sentence to tell the owner.
"""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.computers.MacService import MacService  # noqa: E402
from services.computers.WindowsService import WindowsService  # noqa: E402
from services.discoveries.DiscoveryService import strangers  # noqa: E402
from services.televisions.RokuService import RokuService  # noqa: E402
from services.televisions.WebOSService import WebOSService  # noqa: E402
from services.thermostats.SensiService import SensiService, SignedOut, access_token  # noqa: E402
from utils.devices.DeviceUtility import REGISTRY, STATE, DeviceError, log, read_json, write_json  # noqa: E402

ASKED = STATE / "asked.json"  # when each thermostat was last asked for a temperature

DRIVERS = {"roku": RokuService, "webos": WebOSService, "mac": MacService, "windows": WindowsService,
           "sensi": SensiService}
KINDS = {"roku": "tv", "webos": "tv", "mac": "computer", "windows": "computer", "sensi": "thermostat"}
# The driver method behind each command.
METHODS = {"type": "type_text"}


def registry() -> list[dict]:
    return (read_json(REGISTRY, {}) or {}).get("devices", [])


FILLER = {"the", "my", "a", "tv", "television"}


def _norm(text: str) -> str:
    words = re.sub(r"[^a-z0-9+ ]+", " ", (text or "").lower()).split()
    return " ".join(w for w in words if w not in FILLER)


def find(name: str, command: str = "status") -> dict:
    """The one device a name means, of those that take the command: its id, its name, an alias or its room."""
    want = _norm(name)
    devices = [d for d in registry() if hasattr(DRIVERS[d["kind"]], METHODS.get(command, command))]
    if not want:
        named = [d["name"] for d in devices if KINDS[d["kind"]] == "tv"] or [d["name"] for d in devices]
        raise DeviceError(f"Which one: {', '.join(named)}?")
    for field in ("id", "name", "aliases", "room"):
        hits = []
        for d in devices:
            values = d.get(field) or []
            values = values if isinstance(values, list) else [values]
            if any(_norm(v) == want for v in values if v):
                hits.append(d)
        if len(hits) == 1:
            return hits[0]
    def near(v):
        v = _norm(v)
        return bool(v and want) and (want in v or v in want)
    loose = [d for d in devices if any(near(v) for v in [d["id"], d["name"], d.get("room"), *d.get("aliases", [])])]
    if len(loose) == 1:
        return loose[0]
    names = ", ".join(d["name"] for d in (loose or devices))
    if loose:
        raise DeviceError(f"{name} could be {names}. Which one?")
    if command != "status":
        raise DeviceError(f"{find(name)['name']} can't do that. The devices that can: {names}.")
    raise DeviceError(f"There's no device called {name}. The devices are: {names}.")


def driver(name: str, command: str = "status"):
    device = find(name, command)
    return DRIVERS[device["kind"]](device)


def listing(with_status: bool = True) -> dict:
    devices = registry()

    def one(d):
        row = {"device": d["id"], "name": d["name"], "type": KINDS[d["kind"]], "kind": d["kind"],
               "room": d.get("room") or None, "model": d.get("model"), "aliases": d.get("aliases", [])}
        if with_status:
            try:
                s = DRIVERS[d["kind"]](d).status()
                row.update({"online": s.get("online"), "power": s.get("power"), "app": s.get("app"), "status": s.get("say")})
            except DeviceError as e:
                row.update({"online": None, "status": str(e)})
        return row
    with ThreadPoolExecutor(len(devices) or 1) as pool:
        rows = list(pool.map(one, devices))
    on = [r["name"] for r in rows if r.get("power") == "on"]
    return {"devices": rows, "say": f"{len(rows)} devices; on now: {', '.join(on) if on else 'none'}."}


def unknown() -> dict:
    found = strangers(registry())
    say = ("Every TV and computer in the house is in the registry." if not found else
           "Not in the registry: " + "; ".join(f["say"] for f in found) + ".")
    return {"unknown": found, "say": say}


def signins() -> dict:
    """The services a device is reached through that no longer accept the sign-in kept for them."""
    refused = []
    if any(d["kind"] == "sensi" for d in registry()):
        try:
            access_token()
        except SignedOut as e:
            refused.append({"service": "sensi", "say": str(e)})
        except DeviceError:
            pass  # Sensi being down says nothing about the sign-in
    return {"refused": refused, "say": " ".join(r["say"] for r in refused) or "Every sign-in is accepted."}


def thermostat_words(words: tuple) -> dict:
    """The command line's words for a thermostat, as the driver's arguments."""
    out = {}
    for word in words:
        if word.lstrip("-").isdigit():
            out["temperature"] = int(word)
        elif word.startswith("fan_"):
            out["fan"] = word[4:]
        else:
            out["mode"] = word
    return out


def act(command: str, device: str, *args) -> dict:
    """One command on one device, as the command line and the MCP server both call it."""
    d = driver(device, command)
    if command == "status":
        out = d.status()
    elif command == "power":
        out = d.power(args[0])
    elif command == "volume":
        out = d.volume(args[0], int(args[1]) if len(args) > 1 and args[1] is not None else None)
    elif command == "keys":
        out = d.keys(list(args[0]) if args and isinstance(args[0], list) else list(args))
    elif command == "open":
        out = d.open(" ".join(str(a) for a in args))
    elif command == "type":
        out = d.type_text(" ".join(args))
    elif command == "notify":
        out = d.notify(" ".join(args))
    elif command == "apps":
        apps = d.apps()
        out = {"apps": apps, "say": f"{d.name} has {len(apps)}: {', '.join(a['name'] for a in apps if a['name'])}."}
    elif command == "thermostat":
        out = d.thermostat(**(args[0] if args and isinstance(args[0], dict) else thermostat_words(args)))
        asked = read_json(ASKED, {}) or {}
        asked[d.device["id"]] = time.time()
        write_json(ASKED, asked)
    elif command == "pair":
        out = d.pair()
    else:
        raise DeviceError(f"There's no {command} command.")
    if command not in ("status", "apps"):
        log(f"{d.device['id']} {command} {' '.join(str(a) for a in args)}: {out.get('say')}")
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    try:
        out = listing() if argv[0] == "list" else unknown() if argv[0] == "unknown" else signins() if argv[0] == "signins" else act(argv[0], argv[1], *argv[2:]) if len(argv) > 1 else None
        if out is None:
            raise DeviceError(f"{argv[0]} needs a device.")
    except DeviceError as e:
        print(json.dumps({"ok": False, "say": str(e)}))
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
