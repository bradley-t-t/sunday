"""Shared paths, JSON files, the log, SSH and Wake-on-LAN for the device manager."""

import base64
import json
import os
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The house's devices, kept beside the owner's profile and never in the repo (.agents/Devices.md).
REGISTRY = Path(os.environ.get("SUNDAY_DEVICES_REGISTRY") or Path.home() / ".config" / "owner" / "devices.json")
STATE = Path(os.environ.get("SUNDAY_DEVICES_STATE", ROOT / "state"))
LOG = ROOT / "devices.log"


class DeviceError(Exception):
    """A device that can't do what was asked, with the sentence that says why."""


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path: Path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2))
    tmp.replace(path)


def log(message: str) -> None:
    try:
        with LOG.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {message}\n")
    except OSError:
        pass


def ssh(host: str, command: str, timeout: float = 20, stdin: str | None = None) -> tuple[int, str]:
    """Runs command on host over SSH with keys only. Returns (exit code, output); 255 means unreachable."""
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", host, command]
    try:
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 255, "timed out"
    return r.returncode, (r.stdout + r.stderr).strip()


def powershell(host: str, script: str, timeout: float = 30) -> tuple[int, str]:
    """Runs a PowerShell script on a Windows host, encoded so cmd.exe leaves its quoting alone."""
    script = "$ProgressPreference = 'SilentlyContinue'\n" + script
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return ssh(host, f"powershell -NoProfile -NonInteractive -EncodedCommand {encoded}", timeout)


def last_json(text: str) -> dict | None:
    """The last line of text that is a JSON object."""
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def lan_broadcasts() -> list[str]:
    """The broadcast address of each /24 the registry's devices are on, after the general one."""
    ips = [d.get("ip") for d in (read_json(REGISTRY, {}) or {}).get("devices", [])]
    return ["255.255.255.255", *sorted({ip.rsplit(".", 1)[0] + ".255" for ip in ips if ip})]


def wake_on_lan(macs: list[str]) -> None:
    """Sends the magic packet for each address to the LAN broadcast, three times."""
    targets = lan_broadcasts()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for mac in macs:
            raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
            packet = b"\xff" * 6 + raw * 16
            for _ in range(3):
                for target in targets:
                    for port in (9, 7):
                        try:
                            s.sendto(packet, (target, port))
                        except OSError:
                            pass
                time.sleep(0.1)
