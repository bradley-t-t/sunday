#!/usr/bin/env python3
"""The house's devices as an MCP server: the TVs, the computers and the thermostats, by name. Runs on the Pi
(~/sunday-devices), which is on the house LAN. With no arguments it speaks MCP over stdio, as the
Pi's own Claude Code starts it. With --http PORT it serves MCP over HTTP at /mcp for the Mac and the
PC (the sunday-devices service), and answers only the loopback and tailnet addresses."""

import ipaddress
import json
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from services.devices.DeviceService import act, listing, registry  # noqa: E402
from utils.devices.DeviceUtility import DeviceError, log  # noqa: E402

DEVICE = {"type": "string", "description": "The device's id, name, room or a common name for it, e.g. "
                                           "\"bedroom tv\", \"living room\", \"lg\", \"mac\", \"pc\", \"upstairs thermostat\"."}


def _names() -> str:
    return "; ".join(f"{d['id']} ({d['name']}{', ' + d['room'] if d.get('room') else ''})" for d in registry())


TOOLS = [
    {"name": "list_devices",
     "description": "Every device in the house with whether it's on and what it's showing. The devices: " + _names() + ".",
     "inputSchema": {"type": "object", "properties": {
         "status": {"type": "boolean", "description": "false lists the devices at once, without asking each how it is."}}}},
    {"name": "device_status",
     "description": "One device's state: power, the app or input on a TV, volume; battery, lock and front app on a computer; "
                    "temperature, humidity, mode and set points on a thermostat.",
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
    {"name": "set_thermostat",
     "description": "Set a thermostat: the temperature in degrees Fahrenheit, the mode, the fan, or any of them together. "
                    "On auto the thermostat has a heating and a cooling set point, and temperature moves the one that "
                    "brings the room to it. For a relative change (warmer, 2 degrees cooler) read device_status first. "
                    "For the whole house, set each thermostat. When the person names no thermostat (\"in here\", "
                    "\"the thermostat\"), ask whether they mean upstairs or downstairs rather than pick one: nothing "
                    "tells Sunday which floor they are on. off stops the heating and cooling. What is set stands until "
                    "the house next changes between someone home, someone on the way home and nobody home, which sets both, "
                    "or until a thermostat's daily time on a later day.",
     "inputSchema": {"type": "object", "properties": {
         "device": DEVICE,
         "temperature": {"type": "integer"},
         "mode": {"type": "string", "enum": ["heat", "cool", "auto", "off"]},
         "fan": {"type": "string", "enum": ["auto", "on"]}},
         "required": ["device"]}},
    {"name": "list_apps",
     "description": "The apps and inputs a TV has, or the apps on a computer.",
     "inputSchema": {"type": "object", "properties": {"device": DEVICE}, "required": ["device"]}},
]


def call(name: str, a: dict) -> dict:
    if name == "list_devices":
        if a.get("status") is not False:
            return listing()
        out = listing(False)
        out["say"] = f"{len(out['devices'])} devices: {', '.join(d['name'] for d in out['devices'])}."
        return out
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
    if name == "set_thermostat":
        return act("thermostat", a["device"], {k: a[k] for k in ("temperature", "mode", "fan") if a.get(k) is not None})
    if name == "list_apps":
        return act("apps", a["device"])
    raise DeviceError(f"There's no tool called {name}.")


TAILNET = ipaddress.ip_network("100.64.0.0/10")


def answer(rid, result=None, error=None) -> dict:
    message = {"jsonrpc": "2.0", "id": rid}
    message.update({"error": error} if error else {"result": result})
    return message


def handle(msg: dict) -> dict | None:
    """The reply to one JSON-RPC message; None for a notification."""
    method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if rid is None:
        return None
    if method == "initialize":
        return answer(rid, {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "sunday-devices", "version": "1.0.0"},
                            "instructions": "The TVs, computers and thermostats in the house. Name a device the way a person "
                                            "would; each result's `say` is the sentence to tell them."})
    if method == "tools/list":
        return answer(rid, {"tools": TOOLS})
    if method == "tools/call":
        try:
            out, failed = call(params.get("name"), params.get("arguments") or {}), False
        except DeviceError as e:
            out, failed = {"ok": False, "say": str(e)}, True
        except Exception as e:
            log(f"tool {params.get('name')} failed: {traceback.format_exc()[-600:]}")
            out, failed = {"ok": False, "say": f"That failed: {e}"}, True
        return answer(rid, {"content": [{"type": "text", "text": json.dumps(out)}], "isError": failed})
    if method == "ping":
        return answer(rid, {})
    return answer(rid, error={"code": -32601, "message": f"no method {method}"})


def serve_stdio() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            out = handle(json.loads(line))
        except ValueError:
            out = answer(None, error={"code": -32700, "message": "parse error"})
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()


class HTTPHandler(BaseHTTPRequestHandler):
    def _allowed(self) -> bool:
        peer = ipaddress.ip_address(self.client_address[0].removeprefix("::ffff:"))
        if peer.is_loopback or peer in TAILNET:
            return True
        self._send(403, {"error": "tailnet only"})
        return False

    def _send(self, code: int, body=None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._allowed():
            return
        if self.path.split("?")[0] != "/mcp":
            return self._send(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        except ValueError:
            return self._send(400, answer(None, error={"code": -32700, "message": "parse error"}))
        if isinstance(body, list):
            replies = [r for r in (handle(m) for m in body) if r is not None]
            return self._send(200, replies) if replies else self._send(202)
        reply = handle(body or {})
        return self._send(200, reply) if reply is not None else self._send(202)

    def do_GET(self):
        if self._allowed():
            self._send(405, {"error": "POST JSON-RPC to /mcp"})

    def do_DELETE(self):
        if self._allowed():
            self._send(405, {"error": "no sessions"})

    def log_message(self, *args):
        pass


def serve_http(port: int) -> None:
    ThreadingHTTPServer(("0.0.0.0", port), HTTPHandler).serve_forever()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--http":
        serve_http(int(sys.argv[2]))
    else:
        serve_stdio()
