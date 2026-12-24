"""Claude's usage limit: when it was hit, when it resets, and what is said meanwhile."""

import re
import time

# What `claude` says when the account's usage limit is used up.
CLAUDE_LIMIT = re.compile(r"hit your (?:[\w-]+ ){0,2}limit|usage limit (?:reached|hit|exceeded)"
                          r"|reached your (?:[\w-]+ ){0,2}(?:usage )?limit|out of (?:extra )?usage", re.I)
# After a usage-limit refusal, questions get limit_line() at once until the named reset (or five
# minutes). No other model answers in Claude's place.
claude_limited = {"until": 0.0, "why": "", "named": False}
LIMIT_RESETS = re.compile(r"resets\s+(?:(?:at\s+)?([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(?:at\s+)?)?"
                          r"(\d{1,2})(?::(\d\d))?\s*([ap]m)", re.I)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def limit_reset(text: str, base: float):
    """When a refusal ("... resets Nov 12, 6pm (America/Chicago)") says the limit ends, as a
    timestamp in this host's local time (Chicago, as Claude says it), or None."""
    m = LIMIT_RESETS.search(text or "")
    if not m:
        return None
    mon, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0)
    t = time.localtime(base)
    try:
        if mon and mon.lower()[:3] in _MONTHS:
            month = _MONTHS.index(mon.lower()[:3]) + 1
            at = time.mktime((t.tm_year, month, int(day), hour, int(minute or 0), 0, 0, 0, -1))
            if at < base - 180 * 86400:
                at = time.mktime((t.tm_year + 1, month, int(day), hour, int(minute or 0), 0, 0, 0, -1))
        else:
            at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, int(minute or 0), 0, 0, 0, -1))
            if at <= base:
                at += 86400
    except (OverflowError, ValueError):
        return None
    return at


def note_limit(why: str):
    now = time.time()
    reset = limit_reset(why, now)
    named = reset is not None and reset > now
    until = min(reset, now + 8 * 86400) if named else now + 300
    claude_limited.update(until=until, why=why, named=named)


def limit_line() -> str:
    """What Sunday says while Claude's usage limit is hit: that it is, and when it resets if the
    refusal said."""
    if not claude_limited.get("named"):
        return "Claude's usage is used up right now. Ask me again in a few minutes."
    at = time.localtime(claude_limited["until"])
    hour = time.strftime("%I", at).lstrip("0") + ("" if at.tm_min == 0 else time.strftime(":%M", at))
    when = f"{hour} {'AM' if at.tm_hour < 12 else 'PM'}"
    if time.strftime("%Y%m%d", at) != time.strftime("%Y%m%d"):
        when = f"{time.strftime('%A', at)} at {when}"
    return f"Claude's usage is used up until {when}."
