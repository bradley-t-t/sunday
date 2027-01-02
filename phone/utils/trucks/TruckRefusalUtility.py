"""Whether what the truck said when it refused a command is something that passes, so asking again soon can work."""
import re

# Only these are asked again. Anything else, no reason included, may mean no, and asking again could lock the account.
PASSES = ("BUSY", "TIMEOUT", "TIMED OUT", "ASLEEP", "SLEEPING", "SLEEP MODE", "UNREACHABLE", "NOT REACHABLE",
          "NO RESPONSE", "IN PROGRESS", "TRY AGAIN", "RATE LIMIT", "RATE LIMITED", "TOO MANY REQUESTS", "THROTTLED",
          "SESSION EXPIRED", "TOKEN EXPIRED")
# A reason naming one of these is never asked again, whatever else it says.
MEANS_NO = ("PIN", "PASSWORD", "ACCOUNT", "SUBSCRIPTION", "LOCKED", "LOCKOUT", "DENIED", "FORBIDDEN", "UNAUTHORIZED",
            "ATTEMPTS", "MAXIMUM", "DOOR", "DOORS", "HOOD", "TRUNK", "TAILGATE", "ALARM", "THEFT", "CRASH", "FUEL",
            "BATTERY", "BRAKE", "GEAR", "PARK", "KEY", "IGNITION", "ENGINE", "HAZARD", "VALET", "HTTP 401", "HTTP 403")


def refusal_passes(reason) -> bool:
    words = " %s " % " ".join(re.findall(r"[A-Z0-9]+", str(reason or "").upper()))
    return any(" %s " % w in words for w in PASSES) and not any(" %s " % w in words for w in MEANS_NO)
