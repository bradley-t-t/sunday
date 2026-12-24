"""The phone's key: made once, and checked on every phone request."""

import hmac
import os
import secrets

from constants.voices.VoiceConfig import DATA, log

# The phone's shortcut calls GET /phone?text=.. with this key in X-Sunday-Key and plays the WAV
# that comes back; the key keeps guests on the home network from asking.
PHONE_KEY = DATA / "phone_key"


def phone_key() -> str:
    """The shortcut's key, made the first time it is asked for and readable only by this account."""
    try:
        if key := PHONE_KEY.read_text().strip():
            return key
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("phone: the key could not be read, so a new one is made: %s: %s", type(e).__name__, e)
    key = secrets.token_urlsafe(24)
    fd = os.open(PHONE_KEY, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    return key


def phone_keyed(request) -> bool:
    """The request carries the phone's key (X-Sunday-Key)."""
    return hmac.compare_digest(request.headers.get("X-Sunday-Key", "").encode(), phone_key().encode())
