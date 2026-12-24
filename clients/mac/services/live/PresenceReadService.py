"""The owner's presence at this Mac: the app in front, the idle time, the lock and the home network."""
import plistlib
import re
import subprocess

from services.presences import MacPresenceService as mac_presence


def _run(argv, timeout=3) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def front_app():
    asn = _run(["/usr/bin/lsappinfo", "front"]).strip()
    if not asn:
        return None
    m = re.search(r'"LSDisplayName"="(.*)"', _run(["/usr/bin/lsappinfo", "info", "-only", "name", asn]))
    return m.group(1) if m else None


def screen_locked():
    try:
        root = plistlib.loads(subprocess.run(["/usr/sbin/ioreg", "-n", "Root", "-d1", "-a"],
                                             capture_output=True, timeout=3).stdout)
    except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException):
        return None
    users = root.get("IOConsoleUsers") or [] if isinstance(root, dict) else []
    return any(bool(u.get("CGSSessionScreenIsLocked")) for u in users if isinstance(u, dict))


def presence(now) -> dict:
    locked = screen_locked()
    named = mac_presence.HOME_SSID or mac_presence.HOME_GATEWAYS
    return {"at": now, "idle_s": mac_presence.idle_seconds(), "front_app": None if locked else front_app(),
            "locked": locked, "home": mac_presence.at_home() if named else None}
