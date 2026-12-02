"""What InstantAnswerService.py and its parts share: what he said, cleaned; numbers, heard and said; and the
small speaking helpers."""
import math
import os
import re
from datetime import date
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parents[2]  # the top of server/
try:
    from utils.spoken_forms import SpokenFormUtility as spoken
except ImportError:  # imported from another directory
    import importlib.util
    _spec = importlib.util.spec_from_file_location("spoken", str(HERE / "utils" / "spoken_forms" / "SpokenFormUtility.py"))
    spoken = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(spoken)

HOME = ZoneInfo("America/Chicago")

# Anything longer than this is not one of these questions; it is not worth parsing.
MAX_CHARS = 160

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = spoken.MONTHS


def _data_dir(data_dir) -> Path:
    return Path(data_dir) if data_dir else Path(os.environ.get("VOICE_DATA", HERE / "data"))


# --- what he said, cleaned -------------------------------------------------------------

# The name and the noises in front of a question, in any order: "Hey Sunday,", "Sunday.",
# "Okay so Sunday", "Sunday Sunday,".
_OPENING = re.compile(r"^(?:(?:hey|hi|hello|okay|ok|yo|so|um+|uh+|er|alright|all right|and|well|sunday|someday|"
                      r"sundae)\b[\s,.!?:]*)+", re.I)
# A polite wrapper around the question itself. What it wraps is still matched whole.
_POLITE = re.compile(r"^(?:(?:can|could|would|will) you(?: please)?(?: tell me| let me know)?|please|do you know|"
                     r"tell me|let me know|i want to know|i would like to know|i'd like to know|quick question|"
                     r"real quick|quickly)\b[\s,]*", re.I)
# The name after a comma at the end ("What time is it, Sunday?"), and the courtesies. The name
# needs the comma: "how many days until Sunday" asks about the day.
_CLOSING = re.compile(r"(?:,\s*(?:sunday|someday|sundae)|[\s,]+(?:please|thanks|thank you|real quick|for me))"
                      r"\s*[.?!]*\s*$", re.I)
_CONTRACTIONS = [
    (r"\bwhat's\b|\bwhats\b", "what is"), (r"\bwhat're\b", "what are"), (r"\bit's\b|\bits\b", "it is"),
    (r"\bhow's\b|\bhows\b", "how is"), (r"\bwhen's\b|\bwhens\b", "when is"), (r"\bthere's\b|\btheres\b", "there is"),
    (r"\bwhat'll\b", "what will"), (r"\bit'll\b", "it will"), (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"),
    (r"\bi'd\b", "i would"), (r"'s\b", "s"), (r"(?<=s)'(?=\s|$)", ""), (r"'", ""),
]
_CONTRACTIONS = [(re.compile(a), b) for a, b in _CONTRACTIONS]


def clean(heard: str) -> str:
    """What he said, as one lowercase sentence of plain words, or "" when it is not one sentence."""
    s = (heard or "").replace("’", "'").replace("‘", "'").replace("—", " ").replace("–", "-")
    s = " ".join(s.split())
    if not s or len(s) > MAX_CHARS:
        return ""
    s = re.sub(r"\b([ap])\.\s?m\.", r"\1m", s, flags=re.I)
    s = re.sub(r"\bst\.\s*(?=patrick)", "saint ", s, flags=re.I)
    s = re.sub(r"\b(fl|oz|lbs?|tsp|tbsp|tbs|qt|gal|ft|yds?|cm|mm|km|kgs?|ml|mg|hrs?|mins?|secs?)\.(?=\s|$)", r"\1", s,
               flags=re.I)
    prev = None
    while prev != s:
        prev = s
        s = _CLOSING.sub("", _POLITE.sub("", _OPENING.sub("", s))).strip()
    s = re.sub(r"[.?!]+$", "", s).strip()
    # A stop left between words means he said two things, and two things are the model's.
    if re.search(r"[?!;]|(?<!\d)\.|\.(?!\d)|(?<!\d):|:(?!\d)", s):
        return ""
    s = s.lower()
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)
    s = s.replace(",", " ")
    s = re.sub(r"°\s*([fc])\b", r" degrees \1", s).replace("°", " degrees ")
    s = re.sub(r"(?<=[a-z])-(?=[a-z])|(?<=\d)-(?=[a-z])|(?<=[a-z])-(?=\d)", " ", s)
    s = s.replace("-", " - ")
    for pattern, said in _CONTRACTIONS:
        s = pattern.sub(said, s)
    return " ".join(s.split())


# --- numbers, heard and said ------------------------------------------------------------

_SMALL = {w: i for i, w in enumerate(spoken.ONES)}
_TENS = {w: 10 * i for i, w in enumerate(spoken.TENS) if w != "_"}
_SCALES = {"thousand": 10 ** 3, "million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12}
_DIGIT = {"zero": 0, "oh": 0, "o": 0, **{spoken.ONES[i]: i for i in range(1, 10)}}
_FIGURE = re.compile(r"^\d+(?:\.\d+)?$")
# first .. thirty-first, as words ("twenty fifth") and as figures ("25th").
_ORDINALS = {spoken.ordinal(n).replace("-", " "): n for n in range(1, 32)}
_ORDINALS.update({f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}": n
                  for n in range(1, 32)})


def _number(toks: list, i: int):
    """A number said or written starting at toks[i] ("a hundred and twenty", "three point one four",
    "1.5 million", "250"): (value as a Fraction, the index after it), or None."""
    n = len(toks)
    total, group = Fraction(0), Fraction(0)
    last, said, cap = None, False, None
    while i < n:
        t = toks[i]
        if _FIGURE.match(t):
            if last is not None:
                break
            group, last, said = Fraction(t), ("decimal" if "." in t else "figure"), True
        elif t in ("a", "an") and last is None and i + 1 < n and (toks[i + 1] == "hundred" or toks[i + 1] in _SCALES):
            group, last = Fraction(1), "a"
        elif t in _SMALL:
            v = _SMALL[t]
            if last in (None, "hundred", "scale", "and"):
                group += v
            elif last == "tens" and 0 < v < 10:
                group += v
            else:
                break
            last, said = ("unit" if v < 10 else "teen"), True
            if v == 0 and last == "unit" and group == 0 and total == 0:
                last = "zero"
        elif t in _TENS:
            if last not in (None, "hundred", "scale", "and"):
                break
            group, last, said = group + _TENS[t], "tens", True
        elif t == "hundred":
            if last not in ("unit", "teen", "tens", "a", "figure") or not 0 < group < 100 or group.denominator != 1:
                break
            group, last, said = group * 100, "hundred", True
        elif t in _SCALES:
            scale = _SCALES[t]
            if last not in ("unit", "teen", "tens", "a", "figure", "decimal", "hundred", "point") or group <= 0:
                break
            if cap is not None and scale >= cap:
                break
            total, group, last, cap, said = total + group * scale, Fraction(0), "scale", scale, True
        elif t == "and":
            if last not in ("hundred", "scale") or i + 1 >= n or not (toks[i + 1] in _SMALL or toks[i + 1] in _TENS):
                break
            last = "and"
        elif t == "point":
            if last not in ("unit", "teen", "tens", "hundred", "figure", "zero") or i + 1 >= n:
                break
            j, digits = i + 1, ""
            while j < n and toks[j] in _DIGIT:
                digits += str(_DIGIT[toks[j]])
                j += 1
            if not digits and j < n and toks[j].isdigit():
                digits, j = toks[j], j + 1
            if not digits:
                break
            group += Fraction(int(digits), 10 ** len(digits))
            last, i = "point", j
            continue
        else:
            break
        i += 1
    if not said or last in ("a", "and"):
        return None
    return total + group, i


def _rounded(x, places: int | None = None, sig: int | None = None):
    """(digits, exact): x rounded half up to `places` decimals, or to `sig` significant figures
    without ever rounding away a whole digit, written as a decimal with its trailing zeros dropped."""
    q = Fraction(x) if isinstance(x, float) else x
    if sig is not None:
        places = 0 if q == 0 else max(0, sig - 1 - math.floor(math.log10(abs(float(q)))))
    scale = 10 ** places
    r = math.floor(abs(q) * scale + Fraction(1, 2))
    exact = Fraction(r, scale) == abs(q)
    digits = str(r).rjust(places + 1, "0")
    whole, frac = (digits[:-places], digits[-places:].rstrip("0")) if places else (digits, "")
    sign = "-" if q < 0 and r else ""
    return sign + whole + ("." + frac if frac else ""), exact


def _said(digits: str) -> str:
    """A decimal in words: -22.36 -> negative twenty-two point three six."""
    sign = "negative " if digits.startswith("-") else ""
    whole, _, frac = digits.lstrip("-").partition(".")
    out = spoken.words(int(whole))
    return sign + out + (" point " + " ".join(spoken.ONES[int(d)] for d in frac) if frac else "")


def _whole(x) -> str:
    """A reading, to the nearest whole number, in digits."""
    return _rounded(Fraction(x).limit_denominator(1000), 0)[0]


def _whole_said(x) -> str:
    """A reading, to the nearest whole number, in words."""
    return _said(_whole(x))


def _clock(h: int, m: int, ampm: bool = False) -> str:
    """A time the way it is said: eight forty-four, seven oh five, ten o'clock, noon, midnight."""
    if m == 0 and h in (0, 12):
        return "midnight" if h == 0 else "noon"
    said = spoken.words(h % 12 or 12)
    if m == 0:
        said += "" if ampm else " o'clock"
    else:
        said += (" oh " if m < 10 else " ") + spoken.words(m)
    if ampm:
        said += " p.m." if h >= 12 else " a.m."
    return said


def _day_said(d: date, today: date) -> str:
    """Thursday, November twelfth; with the year when it is not this one."""
    out = f"{WEEKDAYS[d.weekday()]}, {MONTHS[d.month - 1]} {spoken.ordinal(d.day)}"
    return out + (", " + spoken.year(d.year) if d.year != today.year else "")
