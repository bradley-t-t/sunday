// The house's TVs and computers as Claude Code tools for a chat reply, the same `devices` server every
// Claude Code on the Mac, the PC and the Pi has. The server runs on the Pi and reads the one device
// registry there, so a device added to it reaches every chat, every model and every computer at once.
// The Pi starts it itself, the Mac over SSH, and the PC over HTTP on the tailnet: Windows' SSH doesn't
// pass a program's input along.

const os = require("os");
const path = require("path");

const PI_HOME = "/home/sunday";
const SERVER = (home) => [path.posix.join(home, "sunday-devices", "venv", "bin", "python"), path.posix.join(home, "sunday-devices", "DeviceMCPServer.py")];
const URL = "http://sunday.tail1f78d7.ts.net:8796/mcp";

// The `devices` entry of an --mcp-config for a reply written on `place` ("mac", "pc" or "core").
function deviceServer(place) {
  if (place === "pc") return { type: "http", url: URL };
  if (place === "mac") return { type: "stdio", command: "/usr/bin/ssh", args: ["-o", "BatchMode=yes", "sunday", ...SERVER(PI_HOME)] };
  const [command, ...args] = SERVER(os.homedir());
  return { type: "stdio", command, args };
}

module.exports = { deviceServer };
