"""Whether the owner is at this Mac and whether the Mac is at home, for the Mac ear (services/ears/MacEarService.py, shipped beside
this file in Sunday.app) and the Mac's live push (clients/MacLive.py, from the repo). Standard
library only, and kept parseable by macOS's own python (3.9), which runs MacLive.py.

Home is the network the owner's profile names (voice.home_ssid, voice.home_gateways), or
SUNDAY_HOME_SSID and SUNDAY_HOME_GATEWAYS (comma-separated) when set.
"""
import ctypes
import ctypes.util
import ipaddress
import json
import os
import re
import subprocess
from pathlib import Path

IPCONFIG, ARP = "/usr/sbin/ipconfig", "/usr/sbin/arp"   # the app's PATH may not hold /usr/sbin


def _profile() -> dict:
    """The owner's profile (server/constants/profiles/MTOAConfig.py's file), read directly: neither user ships
    with that reader."""
    home = Path.home()
    explicit = os.environ.get("MTOA_CONFIG")
    for p in ([Path(explicit)] if explicit else
              [home / ".claude" / "profile" / "mtoa.json", home / ".config" / "mtoa" / "mtoa.json"]):
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return {}


PROFILE = _profile()
_VOICE = PROFILE.get("voice") or {}
HOME_SSID = os.environ.get("SUNDAY_HOME_SSID", _VOICE.get("home_ssid") or "")
HOME_GATEWAYS = {g for g in os.environ.get("SUNDAY_HOME_GATEWAYS",
                                           ",".join(_VOICE.get("home_gateways") or [])).lower().split(",") if g}

try:
    _cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
    _cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    _cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int, ctypes.c_uint32]
except (OSError, AttributeError, TypeError):
    _cg = None


def idle_seconds():
    """Seconds since the last keyboard or pointer event, or None when it can't be read.
    CoreGraphics answers without any permission."""
    if _cg is None:
        return None
    # kCGEventSourceStateHIDSystemState, kCGAnyInputEventType
    return round(_cg.CGEventSourceSecondsSinceLastEventType(1, 0xFFFFFFFF), 1)


def _norm_mac(s: str) -> str:
    # arp drops leading zeros ("2c:cf:67:be:68:4").
    return ":".join(p.zfill(2) for p in s.lower().split(":"))


def _eui64_mac(addr: str):
    """The hardware address an IPv6 link-local address was made from
    (fe80::200:5eff:fe00:5301 -> 00:00:5e:00:53:01), or None."""
    try:
        b = ipaddress.IPv6Address(addr.split("%")[0]).packed[8:]
    except ValueError:
        return None
    if b[3:5] != b"\xff\xfe":
        return None
    return ":".join(f"{x:02x}" for x in (b[0] ^ 2, b[1], b[2], b[5], b[6], b[7]))


def router_macs(summary: str) -> set:
    """The Wi-Fi router's hardware address, every way the Mac sees it without a permission: its
    DHCPv6 server id, the source of its router advertisements, and ARP for its IPv4 address. Read
    from en0's summary, not the default route, which a VPN takes over."""
    found = {_norm_mac(m) for m in re.findall(r"SERVERID .*?DUID LLT? HW \d+ (?:Time \d+ )?Addr ([0-9a-f:]+)", summary)}
    found |= {m for a in re.findall(r"RouterAdvertisement : from (fe80::[0-9a-f:]+)", summary) if (m := _eui64_mac(a))}
    gw = re.search(r"^\s*Router : ([0-9.]+)\s*$", summary, re.M)
    if gw:
        arp = subprocess.run([ARP, "-n", gw.group(1)], capture_output=True, text=True, timeout=3).stdout
        if m := re.search(r" at ([0-9a-f:]+) ", arp):
            found.add(_norm_mac(m.group(1)))
    return found


def at_home() -> bool:
    """On the home network; True when the profile names no home. By the Wi-Fi's name where macOS
    shows it (it shows "<redacted>" to a process without Location access), else by the home
    router's hardware address (router_macs). Needs no permission."""
    if not HOME_SSID and not HOME_GATEWAYS:
        return True
    try:
        out = subprocess.run([IPCONFIG, "getsummary", "en0"], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"^\s*SSID : (.+)$", out, re.M)
        if m and m.group(1).strip() != "<redacted>":
            return m.group(1).strip() == HOME_SSID
        return bool(router_macs(out) & {_norm_mac(g) for g in HOME_GATEWAYS})
    except (OSError, subprocess.SubprocessError):
        return False
