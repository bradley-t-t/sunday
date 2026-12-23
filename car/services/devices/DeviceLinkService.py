"""The house's devices for the apps' remotes: the device manager's own tools (devices/DeviceMCPServer.py),
called over its HTTP door on the Pi, so a remote, the voice and the chats all go through the same code."""
import json
import urllib.request

DEVICES = "http://127.0.0.1:8796/mcp"
# The tools a remote may call, with the arguments each takes.
TOOLS = {
    "list_devices": ("status",),
    "device_status": ("device",),
    "set_power": ("device", "action"),
    "set_volume": ("device", "action", "amount"),
    "press_keys": ("device", "keys"),
    "open": ("device", "target"),
    "type_text": ("device", "text"),
    "show_message": ("device", "message"),
    "list_apps": ("device",),
}


# The types the apps have a remote for. The rest answer to the voice and the chats.
TYPES = ("tv", "computer")


class Refused(ValueError):
    """A call a remote may not make."""


def call(tool, arguments=None, timeout=60):
    """The tool's JSON answer, with `ok` false when the device manager says it failed. Raises Refused for a
    tool or an argument no remote has, and OSError or ValueError when the device manager can't be reached."""
    if tool not in TOOLS:
        raise Refused("no such tool")
    arguments = arguments or {}
    if not isinstance(arguments, dict) or set(arguments) - set(TOOLS[tool]):
        raise Refused("not its arguments")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments}}).encode()
    req = urllib.request.Request(DEVICES, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        reply = json.loads(r.read())
    if "error" in reply:
        raise ValueError(reply["error"].get("message", "the device manager refused"))
    result = reply["result"]
    out = json.loads(result["content"][0]["text"])
    out.setdefault("ok", not result.get("isError"))
    if tool == "list_devices" and "devices" in out:
        out["devices"] = [d for d in out["devices"] if d.get("type") in TYPES]
    return out
