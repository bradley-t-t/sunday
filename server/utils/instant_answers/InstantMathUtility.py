"""Arithmetic and units, worked out and said: the parts of InstantAnswerService.py that do sums and conversions."""
import math
import re
from fractions import Fraction

from utils.instant_answers.instantAnswerHelpers import _ORDINALS, _number, _rounded, _said, spoken

# --- arithmetic -----------------------------------------------------------------------

# Spoken operators, longest first, each turned into one symbol the parser reads.
_OPERATORS = [
    ("raised to the power of", "^"), ("to the power of", "^"), ("raised to the", "^"), ("raised to", "^"),
    ("to the", "^"), ("the square root of", "sqrt"), ("square root of", "sqrt"), ("the square root", "sqrt"),
    ("square root", "sqrt"), ("the cube root of", "cbrt"), ("cube root of", "cbrt"), ("multiplied by", "*"),
    ("divided by", "/"), ("divide by", "/"), ("percent of", "% *"), ("% of", "% *"), ("times", "*"), ("x", "*"),
    ("over", "/"), ("plus", "+"), ("minus", "-"), ("negative", "neg"), ("squared", "sq"), ("cubed", "cu"),
    ("percent", "%"),
]
_OP_PATTERN = re.compile(r"(?<![\w])(?:" + "|".join(re.escape(a) for a, _ in _OPERATORS) + r")(?![\w])")
_OP_SAID = dict(_OPERATORS)
_ASK_MATH = re.compile(r"^(?:what is|what does|how much is|calculate|compute|solve|what do you get for|"
                       r"what would be|what is the answer to)? ?(?P<e>.+?)(?: equal| equals| come to| make)?$")


class _Bad(Exception):
    """Not arithmetic this parser can answer for certain."""


def _math_tokens(expr: str) -> list:
    expr = expr.replace("×", " * ").replace("÷", " / ").replace("%", " percent ")
    expr = " ".join(re.sub(r"(?<=\d)\s*x\s*(?=\d)", " * ", expr).split())
    expr = _OP_PATTERN.sub(lambda m: " " + _OP_SAID[m.group(0)] + " ", expr)
    expr = re.sub(r"([-+*/^()%])", r" \1 ", expr)
    return expr.split()


class _Sum:
    """Recursive descent over the symbols: + and - below * and /, below a sign and a root, below
    a power, below squared, cubed and percent. Exact with fractions wherever the answer is."""

    def __init__(self, toks):
        self.toks, self.i, self.ops = toks, 0, 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def run(self):
        # "fifteen percent of eighty plus five" is ambiguous, so a percent is only taken alone.
        if "%" in self.toks and sum(t in ("+", "-", "*", "/", "^", "sqrt", "cbrt", "sq", "cu") for t in self.toks) > 1:
            raise _Bad
        value = self.expr()
        if self.i != len(self.toks) or not self.ops:
            raise _Bad
        return value

    def expr(self):
        value = self.term()
        while self.peek() in ("+", "-"):
            op, self.ops = self.take(), self.ops + 1
            right = self.term()
            value = value + right if op == "+" else value - right
        return value

    def term(self):
        value = self.unary()
        while self.peek() in ("*", "/"):
            op, self.ops = self.take(), self.ops + 1
            right = self.unary()
            if op == "*":
                value = value * right
            else:
                if right == 0:
                    raise _Bad
                value = value / right
        return value

    def unary(self):
        t = self.peek()
        if t in ("-", "neg"):
            self.take()
            return -self.unary()
        if t in ("sqrt", "cbrt"):
            self.take()
            self.ops += 1
            value = _root(self.unary(), 2 if t == "sqrt" else 3)
            # "the square root of nine plus sixteen": of nine, or of twenty-five? Only a root that
            # ends the sum, or its brackets, is certain.
            if self.peek() not in (None, ")"):
                raise _Bad
            return value
        return self.power()

    def power(self):
        base = self.postfix()
        if self.peek() == "^":
            self.take()
            self.ops += 1
            # to the tenth (power), to the 10th power, to the twenty first
            two = " ".join(self.toks[self.i:self.i + 2]) if self.i + 2 <= len(self.toks) else None
            if two in _ORDINALS or self.peek() in _ORDINALS:
                exponent = Fraction(_ORDINALS[two] if two in _ORDINALS else _ORDINALS[self.peek()])
                self.i += 2 if two in _ORDINALS else 1
                if self.peek() == "power":
                    self.take()
            else:
                exponent = self.unary()
            return _pow(base, exponent)
        return base

    def postfix(self):
        value = self.primary()
        while self.peek() in ("sq", "cu", "%"):
            t = self.take()
            self.ops += 1
            if t == "%":
                # A percent is only ever "of" something: "fifteen percent of eighty".
                if self.peek() != "*":
                    raise _Bad
                value = value / 100
            else:
                value = _pow(value, Fraction(2 if t == "sq" else 3))
        return value

    def primary(self):
        t = self.peek()
        if t == "(":
            self.take()
            value = self.expr()
            if self.take() != ")":
                raise _Bad
            return value
        got = _number(self.toks, self.i)
        if not got:
            raise _Bad
        self.i = got[1]
        return got[0]


def _root(x, k: int):
    if isinstance(x, Fraction):
        if x < 0 and k == 2:
            raise _Bad
        num, den = abs(x.numerator), x.denominator
        rn, rd = round(num ** (1 / k)), round(den ** (1 / k))
        for a in (rn - 1, rn, rn + 1):
            for b in (rd - 1, rd, rd + 1):
                if a >= 0 and b > 0 and a ** k == num and b ** k == den:
                    return Fraction(a, b) * (-1 if x < 0 else 1)
        x = float(x)
    if x < 0:
        if k == 2:
            raise _Bad
        return -((-x) ** (1 / k))
    return x ** (1 / k)


def _pow(base, exponent):
    if isinstance(base, Fraction) and isinstance(exponent, Fraction) and exponent.denominator == 1:
        e = int(exponent)
        if base == 0 and e < 0:
            raise _Bad
        # Anything this large is not a number anyone says aloud.
        if abs(e) > 200 or (abs(base) > 1 and abs(e) * math.log10(abs(float(base))) > 15):
            raise _Bad
        return base ** e
    b, e = float(base), float(exponent)
    if b < 0 or (b == 0 and e < 0) or (b > 1 and e * math.log10(b) > 15):
        raise _Bad
    return b ** e


def _math(text: str, now: float, data_dir) -> dict | None:
    m = _ASK_MATH.match(text)
    # "1/4" on its own is a fraction he said, not a sum he asked for.
    if not m or re.fullmatch(r"\d+/\d+", text):
        return None
    try:
        value = _Sum(_math_tokens(m.group("e"))).run()
    except (_Bad, ZeroDivisionError, OverflowError, ValueError):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    size = abs(float(value))
    if size >= 1e15:
        return None
    # Whole numbers exactly; otherwise two decimals, two significant figures below one, and
    # none at all past a thousand, where the decimals are noise to the ear.
    digits, exact = _rounded(value, places=0) if size >= 1000 else _rounded(value, places=2) if size >= 1 \
        else _rounded(value, sig=2)
    if not exact and float(Fraction(digits)) == 0:
        return None
    said = _said(digits)
    return {"say": spoken.cap(said if exact else "about " + said) + ".", "kind": "math"}


# --- units ----------------------------------------------------------------------------

_TSP = Fraction("4.92892159375")        # milliliters in a US teaspoon, exactly
_INCH = Fraction("0.0254")              # meters, exactly
_OUNCE = Fraction("28.349523125")       # grams in an avoirdupois ounce, exactly
# Each unit: its dimension, its size in that dimension's base unit, and how it is said, one and many.
UNITS = {
    "teaspoon": ("volume", _TSP, "teaspoon", "teaspoons"),
    "tablespoon": ("volume", 3 * _TSP, "tablespoon", "tablespoons"),
    "fluid ounce": ("volume", 6 * _TSP, "fluid ounce", "fluid ounces"),
    "cup": ("volume", 48 * _TSP, "cup", "cups"),
    "pint": ("volume", 96 * _TSP, "pint", "pints"),
    "quart": ("volume", 192 * _TSP, "quart", "quarts"),
    "gallon": ("volume", 768 * _TSP, "gallon", "gallons"),
    "milliliter": ("volume", Fraction(1), "milliliter", "milliliters"),
    "liter": ("volume", Fraction(1000), "liter", "liters"),
    "inch": ("length", _INCH, "inch", "inches"),
    "foot": ("length", 12 * _INCH, "foot", "feet"),
    "yard": ("length", 36 * _INCH, "yard", "yards"),
    "mile": ("length", 63360 * _INCH, "mile", "miles"),
    "millimeter": ("length", Fraction(1, 1000), "millimeter", "millimeters"),
    "centimeter": ("length", Fraction(1, 100), "centimeter", "centimeters"),
    "meter": ("length", Fraction(1), "meter", "meters"),
    "kilometer": ("length", Fraction(1000), "kilometer", "kilometers"),
    "ounce": ("weight", _OUNCE, "ounce", "ounces"),
    "pound": ("weight", 16 * _OUNCE, "pound", "pounds"),
    "milligram": ("weight", Fraction(1, 1000), "milligram", "milligrams"),
    "gram": ("weight", Fraction(1), "gram", "grams"),
    "kilogram": ("weight", Fraction(1000), "kilogram", "kilograms"),
    "second": ("time", Fraction(1), "second", "seconds"),
    "minute": ("time", Fraction(60), "minute", "minutes"),
    "hour": ("time", Fraction(3600), "hour", "hours"),
    "day": ("time", Fraction(86400), "day", "days"),
    "week": ("time", Fraction(604800), "week", "weeks"),
    "fahrenheit": ("temperature", None, "degree Fahrenheit", "degrees Fahrenheit"),
    "celsius": ("temperature", None, "degree Celsius", "degrees Celsius"),
}
# How each is heard. "ounce?" is an ounce of either kind until the other unit says which, and
# "degree?" a degree on whichever scale the other unit is not.
_ALIASES = {
    "teaspoon": ["teaspoon", "teaspoons", "tsp", "tsps", "tea spoon", "tea spoons"],
    "tablespoon": ["tablespoon", "tablespoons", "tbsp", "tbsps", "tbs", "table spoon", "table spoons"],
    "fluid ounce": ["fluid ounce", "fluid ounces", "fl oz", "fluid oz"],
    "ounce?": ["ounce", "ounces", "oz"],
    "cup": ["cup", "cups"], "pint": ["pint", "pints"], "quart": ["quart", "quarts", "qt", "qts"],
    "gallon": ["gallon", "gallons", "gal"],
    "milliliter": ["milliliter", "milliliters", "millilitre", "millilitres", "ml", "mls"],
    "liter": ["liter", "liters", "litre", "litres"],
    "inch": ["inch", "inches"], "foot": ["foot", "feet", "ft"], "yard": ["yard", "yards", "yd", "yds"],
    "mile": ["mile", "miles"],
    "millimeter": ["millimeter", "millimeters", "millimetre", "millimetres", "mm"],
    "centimeter": ["centimeter", "centimeters", "centimetre", "centimetres", "cm"],
    "meter": ["meter", "meters", "metre", "metres"],
    "kilometer": ["kilometer", "kilometers", "kilometre", "kilometres", "km", "kms"],
    "pound": ["pound", "pounds", "lb", "lbs"],
    "milligram": ["milligram", "milligrams", "mg"], "gram": ["gram", "grams"],
    "kilogram": ["kilogram", "kilograms", "kilo", "kilos", "kg", "kgs"],
    "second": ["second", "seconds", "sec", "secs"], "minute": ["minute", "minutes", "min", "mins"],
    "hour": ["hour", "hours", "hr", "hrs"], "day": ["day", "days"], "week": ["week", "weeks"],
    "fahrenheit": ["fahrenheit", "degrees fahrenheit", "degree fahrenheit", "f", "degrees f", "degree f"],
    "celsius": ["celsius", "degrees celsius", "degree celsius", "centigrade", "degrees centigrade", "c", "degrees c",
                "degree c"],
    "degree?": ["degrees", "degree"],
}
_UNIT = {alias: key for key, names in _ALIASES.items() for alias in names}
_FRACTION_WORDS = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fourth": 4,
                   "fourths": 4, "fifth": 5, "fifths": 5, "sixth": 6, "sixths": 6, "eighth": 8, "eighths": 8}
_PLUS_FRACTION = {("and", "a", "half"): Fraction(1, 2), ("and", "a", "quarter"): Fraction(1, 4),
                  ("and", "three", "quarters"): Fraction(3, 4), ("and", "a", "third"): Fraction(1, 3)}


def _skip_of(toks: list, j: int) -> int:
    """Past "of a", "of an" or "of": a quarter of a cup."""
    if toks[j:j + 2] in (["of", "a"], ["of", "an"]):
        return j + 2
    return j + 1 if toks[j:j + 1] == ["of"] else j


def _amount(toks: list, i: int, signed: bool = False):
    """An amount at toks[i]: "a", "half a", "a quarter of a", "three quarters", "two and a half",
    "1/4", "2.5", "seventy". (Fraction, index after it), or None."""
    n = len(toks)
    if i >= n:
        return None
    sign = 1
    if signed and toks[i] in ("minus", "negative", "-"):
        sign, i = -1, i + 1
    if i >= n:
        return None
    t = toks[i]
    if t == "half":
        j = i + 1
        j = j + 1 if j < n and toks[j] in ("a", "an") else _skip_of(toks, j)
        return sign * Fraction(1, 2), j
    if t in ("a", "an", "one") and i + 1 < n and toks[i + 1] in ("half", "third", "quarter", "fourth", "fifth",
                                                                  "sixth", "eighth"):
        return sign * Fraction(1, _FRACTION_WORDS[toks[i + 1]]), _skip_of(toks, i + 2)
    m = re.match(r"^(\d+)/(\d+)$", t)
    if m and int(m.group(2)):
        return sign * Fraction(int(m.group(1)), int(m.group(2))), _skip_of(toks, i + 1)
    got = _number(toks, i)
    if got:
        value, j = got
        if j < n and toks[j] in _FRACTION_WORDS and value.denominator == 1 and 1 <= value < 10:
            return sign * value / _FRACTION_WORDS[toks[j]], _skip_of(toks, j + 1)
        extra = _PLUS_FRACTION.get(tuple(toks[j:j + 3]))
        if extra is not None:
            value, j = value + extra, j + 3
        return sign * value, j
    if t in ("a", "an"):
        return Fraction(sign), i + 1
    return None


def _plus_fraction(toks: list, i: int, value: Fraction):
    """A whole amount with the fraction said after its unit added ("a cup and a half"): (Fraction,
    index after it), or both as they were."""
    extra = _PLUS_FRACTION.get(tuple(toks[i:i + 3]))
    if extra is not None and value.denominator == 1:
        return value + extra, i + 3
    return value, i


def _unit_at(toks: list, i: int):
    """The unit named at toks[i], the longest name first: (key, index after it), or None."""
    for size in (3, 2, 1):
        name = " ".join(toks[i:i + size])
        if len(toks) >= i + size and name in _UNIT:
            return _UNIT[name], i + size
    return None


def _quantity(toks: list, default_one: bool = False):
    """An amount and a unit that are the whole of toks ("a quarter cup", "a cup and a half",
    "minus forty celsius"): (Fraction, unit key), or None."""
    got = _amount(toks, 0, signed=True)
    if got:
        value, j = got
    elif default_one:
        value, j = Fraction(1), 0
    else:
        return None
    unit = _unit_at(toks, j)
    if not unit:
        return None
    key, j = unit
    value, j = _plus_fraction(toks, j, value)
    if j != len(toks):
        return None
    if value < 0 and key not in ("fahrenheit", "celsius", "degree?"):
        return None
    return value, key


def _resolve(a: str, b: str):
    """Both units with the vague ones made definite by each other, or None when they can't be."""
    def dim(k):
        return {"ounce?": None, "degree?": "temperature"}.get(k, UNITS.get(k, (None,))[0])
    if a == "ounce?" and b == "ounce?" or a == "degree?" and b == "degree?":
        return None
    ounces = {"volume": "fluid ounce", "weight": "ounce"}
    other_scale = {"fahrenheit": "celsius", "celsius": "fahrenheit"}
    if a == "ounce?":
        a = ounces.get(dim(b))
    if b == "ounce?":
        b = ounces.get(dim(a))
    if a == "degree?":
        a = other_scale.get(b)
    if b == "degree?":
        b = other_scale.get(a)
    if not a or not b or a == b or UNITS[a][0] != UNITS[b][0]:
        return None
    return a, b


def _converted(value: Fraction, a: str, b: str):
    if a == "fahrenheit":
        return (value - 32) * Fraction(5, 9)
    if a == "celsius":
        return value * Fraction(9, 5) + 32
    return value * UNITS[a][1] / UNITS[b][1]


def _measure(value: Fraction, key: str, about: bool = True) -> str:
    """An amount of a unit, said: about eight point zero five kilometers, sixteen cups."""
    if UNITS[key][0] == "temperature":
        digits, exact = _rounded(value, places=1)
    elif abs(value) >= 1000:
        digits, exact = _rounded(value, places=0)
    else:
        digits, exact = _rounded(value, sig=3)
    if not exact and float(Fraction(digits)) == 0:
        return ""
    one = exact and Fraction(digits) == 1
    said = _said(digits) + " " + (UNITS[key][2] if one else UNITS[key][3])
    return said if exact or not about else "about " + said


_HOW_MANY_LINK = {"in", "per", "to", "make", "makes", "equal", "equals", "into"}


def _convert(text: str, now: float, data_dir) -> dict | None:
    toks = text.split()
    # how many tablespoons (are there) in a quarter cup / how many cups is a gallon
    if toks[:2] == ["how", "many"]:
        unit = _unit_at(toks, 2)
        if not unit:
            return None
        j, linked = unit[1], False
        if toks[j:j + 1] in (["are"], ["is"]):
            j, linked = j + 1, True
            if toks[j:j + 1] == ["there"]:
                j += 1
        if toks[j:j + 2] in (["go", "into"], ["go", "in"], ["fit", "in"], ["fit", "into"], ["make", "up"]):
            j, linked = j + 2, True
        elif toks[j:j + 1] and toks[j] in _HOW_MANY_LINK:
            j, linked = j + 1, True
        got = _quantity(toks[j:], default_one=True) if linked else None
        pair = got and _resolve(got[1], unit[0])
        if not pair:
            return None
        said = _measure(_converted(got[0], *pair), pair[1])
        return {"say": spoken.cap(said) + ".", "kind": "convert"} if said else None

    # convert seventy degrees fahrenheit to celsius / what is 5 miles in kilometers / 5 miles is how many feet
    lead = re.match(r"^(?:convert|change|what is|how much is|what are|how many is)\s+", text)
    body = text[lead.end():] if lead else text
    toks = body.split()
    for k in range(1, len(toks) - 1):
        link, rest = None, None
        if toks[k] in ("to", "into", "in", "as"):
            link, rest = toks[k], toks[k + 1:]
            if toks[k] == "in" and rest[:1] == ["to"]:
                rest = rest[1:]
        elif toks[k] in ("is", "equals", "equal", "makes") and toks[k + 1:k + 3] == ["how", "many"]:
            link, rest = toks[k], toks[k + 3:]
        if not link or not rest:
            continue
        have = _quantity(toks[:k])
        want = _unit_at(rest, 0)
        if not have or not want or want[1] != len(rest):
            continue
        value, a = have
        pair = _resolve(a, want[0])
        if not pair:
            return None
        said = _measure(_converted(value, *pair), pair[1])
        if not said:
            return None
        if value.denominator == 1:
            return {"say": spoken.cap(_measure(value, pair[0], about=False)) + " is " + said + ".", "kind": "convert"}
        return {"say": spoken.cap(said) + ".", "kind": "convert"}
    return None
