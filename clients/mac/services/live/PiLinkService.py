"""The one shared ssh connection from this Mac to the Pi, and the picture's push over it."""
import json
import os
import shlex
import subprocess

from services.presences import MacPresenceService as mac_presence

DEFAULT_DEST = "voice-assistant/data/live-mac.json"
# A push that lands takes a second or two. These bound two asks and the read after them to well
# under EVERY, so a run never overruns into the minute the next one is due.
PUSH_TRIES, PUSH_TIMEOUT = 2, 12
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=5",
       "-o", "ServerAliveCountMax=2"]
# Both asks to the Pi leave this Mac through tailscaled's SOCKS proxy, and the proxy, not the
# route, is what loses them: its dial fails with "socks5: client connection failed: context
# deadline exceeded" in bursts two and three minutes long, while the Pi's own ssh into this Mac
# completes right through them. A dial costs five to twenty seconds when it works at all, and a
# fresh one every minute is a fresh chance to be inside a burst, so the asks share one connection
# that outlives the run: a reused one lands in well under a second. The path is short on purpose -
# a control socket has to fit in sun_path, and TMPDIR on macOS leaves no room for one.
MUX = "/tmp/.sunday-live-%d" % os.getuid()
MUX_PERSIST = 10 * 60
# ssh keeps the first value it is given for an option, so these stand in front of SSH's own and
# replace its keepalives. Five seconds twice is right for an ask that must not hang; it is far too
# short for a connection meant to outlive the run, because ten seconds of the proxy's ordinary
# jitter then kills the master and the next run pays for a dial again. A run stays bounded by
# PUSH_TIMEOUT whatever the master does, and hang_up() clears one that has stopped carrying.
TO_PI = ["-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3",
         "-o", "ControlMaster=auto", "-o", "ControlPath=" + MUX,
         "-o", "ControlPersist=%d" % MUX_PERSIST]
PROFILE = mac_presence.PROFILE
PI = os.environ.get("SUNDAY_LIVE_PI") or (PROFILE.get("host") or {}).get("ssh") or "sunday"


def to_pi(*args) -> list:
    """The ssh command for an ask to the Pi: SSH's options with TO_PI's in front of them."""
    return SSH[:1] + TO_PI + SSH[1:] + [PI] + list(args)


def hang_up():
    """Close the shared connection to the Pi, so the next ask dials one of its own.

    Called wherever an ask fails. Sharing a connection is worth a minute of pushes only while it is
    one that carries: a master left wedged on a route that went would otherwise cost every run
    after it its whole timeout, which is the one failure this sharing could add.
    """
    try:
        subprocess.run(["ssh", "-o", "ControlPath=" + MUX, "-O", "exit", PI],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def remote_path(dest) -> str:
    dest = dest or DEFAULT_DEST
    return dest[2:] if dest.startswith("~/") else dest


def push(doc, dest=None):
    """Write the doc on the Pi whole: into <path>.tmp, then moved over <path>.

    Tried twice. The proxy's usual failure is a connection it closes at once, which costs nothing
    to ask again over, and the second ask lands; a minute that gives up on the first ask instead
    leaves the Pi a picture two minutes old. A failed ask closes the shared connection first, so
    the second one dials rather than reusing what has just shown it will not carry. Both asks
    together are bounded well inside the minute between runs, so a slow leg can never cost the
    next run its turn.
    """
    path = shlex.quote(remote_path(dest))
    body = json.dumps(doc, separators=(",", ":"))
    why = None
    for left in range(PUSH_TRIES, 0, -1):
        try:
            p = subprocess.run(to_pi("cat > %s.tmp && mv %s.tmp %s" % (path, path, path)),
                               input=body, capture_output=True, text=True, timeout=PUSH_TIMEOUT)
        except subprocess.TimeoutExpired as e:
            why = e
        else:
            if p.returncode == 0:
                return
            why = RuntimeError((p.stderr.strip().splitlines() or ["ssh exited %d" % p.returncode])[-1][:200])
        # Whatever the ask failed on, the next one gets a connection of its own rather than this
        # one, so a second ask is a second chance and not the same wedged master over again.
        hang_up()
        if left == 1:
            raise why
