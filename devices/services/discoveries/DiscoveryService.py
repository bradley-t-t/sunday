"""Finds a device's address on the LAN by its hardware address, since the router moves them.
The last address that answered is kept in state/addresses.json and tried first. Also finds the TVs
on the LAN and the computers on the tailnet that the device manager could drive but has no entry for."""

import datetime as dt
import json
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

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


def ssdp_answers(seconds: float = 3.0) -> dict[str, str]:
    """Every address that answers an SSDP search, with what its answers said in lower case."""
    message = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
               "MX: 2\r\nST: ssdp:all\r\n\r\n").encode()
    seen: dict[str, str] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.5)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        for _ in range(2):
            s.sendto(message, SSDP)
        end = time.time() + seconds
        while time.time() < end:
            try:
                data, addr = s.recvfrom(4096)
                seen[addr[0]] = seen.get(addr[0], "") + data.decode("latin-1").lower()
            except OSError:
                continue
    return seen


def ssdp_sweep(seconds: float = 3.0) -> set[str]:
    """Every address that answers an SSDP search, which also fills the neighbour table."""
    return set(ssdp_answers(seconds))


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


# What a TV's SSDP answer carries, for each kind the device manager has a driver for.
TV_SIGNS = {"roku": "roku:ecp", "webos": "urn:lge-com:service:webos-second-screen"}
# Tailscale's name for a computer's system, for each kind the device manager has a driver for.
COMPUTER_OS = {"macos": "mac", "windows": "windows"}
# A tailnet computer seen this recently counts as in the house; an older one is a machine long gone.
RECENT = dt.timedelta(days=7)


def _tailnet_peers() -> list[dict]:
    try:
        out = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=15).stdout
        return list((json.loads(out).get("Peer") or {}).values())
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []


def _recent(peer: dict) -> bool:
    if peer.get("Online"):
        return True
    try:
        seen = dt.datetime.fromisoformat(str(peer.get("LastSeen", "")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return dt.datetime.now(dt.timezone.utc) - seen <= RECENT


def strangers(devices: list[dict]) -> list[dict]:
    """The TVs answering on the LAN and the computers on the tailnet, of a kind the device manager
    can drive, that no registry entry names by hardware address or SSH host."""
    known_macs = {m.lower() for d in devices for m in d.get("mac", [])}
    known_ips = {d.get("ip") for d in devices if d.get("ip")} | set((read_json(ADDRESSES, {}) or {}).values())
    known_hosts = {d["ssh"].lower() for d in devices if d.get("ssh")}
    found = []
    tvs = {ip: kind for ip, text in ssdp_answers().items()
           for kind, sign in TV_SIGNS.items() if sign in text}
    by_ip = {ip: mac for mac, ip in neighbours().items()}
    missing = [ip for ip in tvs if ip not in by_ip]
    if missing:
        with ThreadPoolExecutor(len(missing)) as pool:
            list(pool.map(lambda ip: subprocess.run(["ping", "-c", "1", "-W", "1", ip], capture_output=True), missing))
        by_ip.update({ip: mac for mac, ip in neighbours().items()})
    for ip, kind in sorted(tvs.items()):
        mac = by_ip.get(ip)
        if (mac in known_macs) if mac else (ip in known_ips):
            continue
        found.append({"type": "tv", "kind": kind, "ip": ip, "mac": mac,
                      "say": f"a {'Roku' if kind == 'roku' else 'LG webOS'} TV at {ip}"
                             + (f" (hardware address {mac})" if mac else "")})
    for peer in _tailnet_peers():
        kind = COMPUTER_OS.get(str(peer.get("OS", "")).lower())
        host = str(peer.get("DNSName") or "").split(".")[0].lower() or str(peer.get("HostName") or "").lower()
        if not kind or not host or host in known_hosts or not _recent(peer):
            continue
        found.append({"type": "computer", "kind": kind, "host": host,
                      "say": f"a {'Mac' if kind == 'mac' else 'Windows PC'} on the tailnet as {host}"})
    return found
