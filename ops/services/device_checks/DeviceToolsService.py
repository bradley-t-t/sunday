"""The device manager's tools in each machine's Claude Code, checked and put back."""

# Claude Code on each machine has the device manager as its `devices` tools: the same entry the chat
# window's replies get (popup/services/chats/ChatDeviceService.js), so the voice, the chats, the local model
# and every Claude Code reach the one device registry on the Pi. One missing or changed is put back.
DEVICE_PY, DEVICE_SERVER = "/home/sunday/sunday-devices/venv/bin/python", "/home/sunday/sunday-devices/DeviceMCPServer.py"
DEVICE_TOOLS = {
    "pi": ({"type": "stdio", "command": DEVICE_PY, "args": [DEVICE_SERVER]}, ["--", DEVICE_PY, DEVICE_SERVER]),
    "mac": ({"type": "stdio", "command": "/usr/bin/ssh", "args": ["-o", "BatchMode=yes", "sunday", DEVICE_PY, DEVICE_SERVER]},
            ["--", "/usr/bin/ssh", "-o", "BatchMode=yes", "sunday", DEVICE_PY, DEVICE_SERVER]),
    "pc": ({"type": "http", "url": "http://sunday.tail1f78d7.ts.net:8796/mcp"},
           ["--transport", "http", "http://sunday.tail1f78d7.ts.net:8796/mcp"]),
}
READ_TOOLS = "import json,pathlib;print(json.dumps(json.loads((pathlib.Path.home()/'.claude.json').read_text()).get('mcpServers',{}).get('devices')))"


def device_tools(out, where, read, claude):
    """Puts the machine's `devices` tools back when they are missing or not DEVICE_TOOLS' entry. read() gives
    the entry or None; claude(args) runs that machine's Claude Code command line."""
    want, add = DEVICE_TOOLS[where]
    have = read()
    if isinstance(have, dict) and all(have.get(k) == v for k, v in want.items()):
        return
    claude(["mcp", "remove", "-s", "user", "devices"])
    claude(["mcp", "add", "-s", "user", "devices", *add])
    now_ = read()
    if isinstance(now_, dict) and all(now_.get(k) == v for k, v in want.items()):
        out["fixed"].append(f"Claude Code's devices tools were {'missing' if have is None else 'changed'}; put them back")
    else:
        out["problems"].append("Claude Code's devices tools are missing or changed and could not be put back")
