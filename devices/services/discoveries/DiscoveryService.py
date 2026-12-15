"""Finds a device's address on the LAN by its hardware address, since the router moves them.
The last address that answered is kept in state/addresses.json and tried first."""

import socket
import subprocess
import time

from utils.devices.DeviceUtility import STATE, log, read_json, write_json

ADDRESSES = STATE / "addresses.json"
SSDP = ("239.255.255.250", 1900)


def neighbours() -> dict[str, str]:
    """Hardware address -> IPv4 address, from the kernel's neighbour table."""
    try:
        out = subprocess.run(["ip", "-4", "neigh"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    found = {}
    for line in out.splitlines():
        parts = line.split()
        if "lladdr" in parts and parts[-1] != "FAILED":
            found[parts[parts.index("lladdr") + 1].lower()] = parts[0]
    return found


def ssdp_sweep(seconds: float = 3.0) -> set[str]:
    """Every address that answers an SSDP search, which also fills the neighbour table."""
    message = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
               "MX: 2\r\nST: ssdp:all\r\n\r\n").encode()
    seen = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.5)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        for _ in range(2):
            s.sendto(message, SSDP)
        end = time.time() + seconds
        while time.time() < end:
            try:
                _, addr = s.recvfrom(4096)
                seen.add(addr[0])
            except OSError:
                continue
    return seen


def remembered(device: dict) -> str | None:
    return (read_json(ADDRESSES, {}) or {}).get(device["id"]) or device.get("ip")


def remember(device: dict, ip: str) -> None:
    known = read_json(ADDRESSES, {}) or {}
    if known.get(device["id"]) != ip:
        known[device["id"]] = ip
        write_json(ADDRESSES, known)
        log(f"{device['id']} is at {ip}")


def locate(device: dict) -> str | None:
    """The device's address now: from the neighbour table, then after an SSDP sweep."""
    macs = [m.lower() for m in device.get("mac", [])]
    for attempt in range(2):
        table = neighbours()
        for mac in macs:
            if mac in table:
                remember(device, table[mac])
                return table[mac]
        if attempt == 0:
            ssdp_sweep()
    return None
