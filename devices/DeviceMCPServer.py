#!/usr/bin/env python3
"""The house's devices as an MCP server over stdio: the TVs and the computers, by name.
Runs on the Pi (~/sunday-devices), which is on the house LAN. The Mac and the PC start it with
`ssh sunday ~/sunday-devices/venv/bin/python ~/sunday-devices/DeviceMCPServer.py`."""

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from services.devices.DeviceService import act, listing, registry  # noqa: E402
from utils.devices.DeviceUtility import DeviceError, log  # noqa: E402

DEVICE = {"type": "string", "description": "The device's id, name, room or a common name for it, e.g. "
                                           "\"bedroom tv\", \"living room\", \"lg\", \"mac\", \"pc\"."}


def _names() -> str:
    return "; ".join(f"{d['id']} ({d['name']}{', ' + d['room'] if d.get('room') else ''})" for d in registry())


TOOLS = [
    {"name": "list_devices",
     "description": "Every device in the house with whether it's on and what it's showing. The devices: " + _names() + ".",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "device_status",
     "description": "One device's state: power, the app or input on a TV, volume; battery, lock and front app on a computer.",
     "inputSchema": {"type": "object", "properties": {"device": DEVICE}, "required": ["device"]}},
    {"name": "set_power",
     "description": "Turn a device on or off. TVs: on, off, screen_off, screen_on (LG). Computers: wake, sleep, lock, "
                    "screen_off, restart, shutdown.",
     "inputSchema": {"type": "object", "properties": {
         "device": DEVICE,
         "action": {"type": "string", "enum": ["on", "off", "wake", "sleep", "lock", "screen_off", "screen_on",
                                               "restart", "shutdown"]}},
         "required": ["device", "action"]}},
    {"name": "set_volume",
     "description": "Change a device's volume. up and down move by amount (Roku: button presses; LG, Mac and PC: "
                    "percent points); set goes to the level in amount (0-100).",
     "inputSchema": {"type": "object", "properties": {
         "device": DEVICE,
         "action": {"type": "string", "enum": ["up", "down", "mute", "unmute", "set"]},
         "amount": {"type": "integer", "minimum": 0, "maximum": 100}},
         "required": ["device", "action"]}},
    {"name": "press_keys",
     "description": "Press TV remote buttons in order: home, back, up, down, left, right, select, play, pause, "
                    "rewind, fastforward, info, search, mute, volumeup, volumedown, channelup, channeldown, hdmi1-4, "
                    "livetv, menu, exit, 0-9.",
     "inputSchema": {"type": "object", "properties": {
         "device": DEVICE, "keys": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
         "required": ["device", "keys"]}},
    {"name": "open",
     "description": "Open something on a device. A TV: an app (Netflix, YouTube, Hulu, Disney Plus...) or an input "
                    "by its name (PlayStation 5, HDMI 2, Live TV). A computer: an app by name, or a URL.",
     "inputSchema": {"type": "object", "properties": {"device": DEVICE, "target": {"type": "string"}},
                     "required": ["device", "target"]}},
    {"name": "type_text",
     "description": "Type text into the search or text box that's open on a TV.",
     "inputSchema": {"type": "object", "properties": {"device": DEVICE, "text": {"type": "string"}},
                     "required": ["device", "text"]}},
    {"name": "show_message",
     "description": "Put a short message on a device's screen (LG TV, Mac, PC; Roku TVs can't).",
     "inputSchema": {"type": "object", "properties": {"device": DEVICE, "message": {"type": "string"}},
                     "required": ["device", "message"]}},
    {"name": "list_apps",
     "description": "The apps and inputs a TV has, or the apps on a computer.",
     "inputSchema": {"type": "object", "properties": {"device": DEVICE}, "required": ["device"]}},
]


def call(name: str, a: dict) -> dict:
    if name == "list_devices":
        return listing()
    if name == "device_status":
        return act("status", a["device"])
    if name == "set_power":
        return act("power", a["device"], a["action"])
    if name == "set_volume":
        return act("volume", a["device"], a["action"], a.get("amount"))
    if name == "press_keys":
        return act("keys", a["device"], a["keys"])
    if name == "open":
        return act("open", a["device"], a["target"])
    if name == "type_text":
        return act("type", a["device"], a["text"])
    if name == "show_message":
        return act("notify", a["device"], a["message"])
    if name == "list_apps":
        return act("apps", a["device"])
    raise DeviceError(f"There's no tool called {name}.")


def reply(rid, result=None, error=None) -> None:
    message = {"jsonrpc": "2.0", "id": rid}
    message.update({"error": error} if error else {"result": result})
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def handle(msg: dict) -> None:
    method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if rid is None:
        return  # a notification
    if method == "initialize":
        reply(rid, {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "sunday-devices", "version": "1.0.0"},
                    "instructions": "The TVs and computers in the house. Name a device the way a person would; "
                                    "each result's `say` is the sentence to tell them."})
    elif method == "tools/list":
        reply(rid, {"tools": TOOLS})
    elif method == "tools/call":
        try:
            out = call(params.get("name"), params.get("arguments") or {})
            reply(rid, {"content": [{"type": "text", "text": json.dumps(out)}], "isError": False})
        except DeviceError as e:
            reply(rid, {"content": [{"type": "text", "text": json.dumps({"ok": False, "say": str(e)})}], "isError": True})
        except Exception as e:
            log(f"tool {params.get('name')} failed: {traceback.format_exc()[-600:]}")
            reply(rid, {"content": [{"type": "text", "text": json.dumps({"ok": False, "say": f"That failed: {e}"})}],
                        "isError": True})
    elif method == "ping":
        reply(rid, {})
    else:
        reply(rid, error={"code": -32601, "message": f"no method {method}"})


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except ValueError:
            reply(None, error={"code": -32700, "message": "parse error"})


if __name__ == "__main__":
    main()
