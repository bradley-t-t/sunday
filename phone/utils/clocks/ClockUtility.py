"""Clock times as they are said."""
import datetime


def clock(t, tz=None) -> str:
    """Epoch seconds as "3:05 PM", in tz (local time when None)."""
    return datetime.datetime.fromtimestamp(t, tz).strftime("%-I:%M %p")
