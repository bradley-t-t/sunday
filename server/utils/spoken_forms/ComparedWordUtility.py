"""One spoken form for what was heard and what Sunday said, so the two can be compared word by word:
"28" is "twenty eight", "7 o'clock" is "seven o clock", "3:47" is "three forty seven"."""

import re

# Sunday says numbers as words, but the recognizer writes them back as digits, often run together
# ("one twenty eight" as "128"). So both sides become digit tokens before they are compared.

_UNITS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine".split())}
_TEENS = {w: n + 10 for n, w in enumerate(
    "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: (n + 2) * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALES = {"thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
             "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
             "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19,
             "twentieth": 20, "thirtieth": 30, "fortieth": 40, "fiftieth": 50, "sixtieth": 60, "seventieth": 70,
             "eightieth": 80, "ninetieth": 90, "hundredth": 100, "thousandth": 1000}
_NUMBER_WORDS = set(_UNITS) | set(_TEENS) | set(_TENS) | set(_SCALES) | {"hundred"} | set(_ORDINALS)
_CONTRACTIONS = [(re.compile(p, re.I), r) for p, r in (
    (r"\bwon't\b", "will not"), (r"\bcan't\b", "can not"), (r"\bcannot\b", "can not"), (r"\bshan't\b", "shall not"),
    (r"\bain't\b", "is not"), (r"\blet's\b", "let us"), (r"\by'all\b", "you all"),
    (r"n't\b", " not"), (r"'re\b", " are"), (r"'ve\b", " have"), (r"'ll\b", " will"), (r"'m\b", " am"),
    (r"'d\b", " would"), (r"'s\b", " is"))]
# One raw word as the recognizer or Sunday wrote it; "o clock" written as two is one.
_RAW = re.compile(r"\bo['’]?\s?clock\b\S*|\S+", re.I)
_PIECE = re.compile(r"\$?\d+(?:[,.:]\d+)*(?:st|nd|rd|th)?%?|[a-z]+")
ORDINAL_MARK = "th"   # the token after an ordinal's digits: "28th" and "twenty eighth" are 2 8 th


def _digit_piece(piece: str) -> list:
    """A number as written ("28", "3:47", "1,200", "28th", "$5.50", "50%") as its tokens."""
    money, percent = piece.startswith("$"), piece.endswith("%")
    core = piece.strip("$%")
    ordinal = bool(re.search(r"\d(?:st|nd|rd|th)$", core))
    core = re.sub(r"(?:st|nd|rd|th)$", "", core)
    if re.fullmatch(r"\d+\.\d+", core) and not money:
        whole, frac = core.split(".")
        out = list(whole) + ["point"] + list(frac)
    elif money and "." in core:
        whole, frac = core.split(".", 1)
        out = list(whole.replace(",", "")) + ["dollars"] + list(frac)
        money = False
    else:
        out = list(re.sub(r"\D", "", core))
    return out + ([ORDINAL_MARK] if ordinal else []) + (["dollars"] if money else []) + (["percent"] if percent else [])


def _pieces(raw: str) -> list:
    """The words of one raw word, lower case, contractions spelled out, numbers as digits."""
    w = raw.lower().replace("’", "'").replace("&", " and ")
    if re.fullmatch(r"\W*o'?\s?clock\W*", w):
        return ["oclock"]
    for pat, rep in _CONTRACTIONS:
        w = pat.sub(rep, w)
    w = w.replace("'", "")
    out = []
    for piece in _PIECE.findall(re.sub(r"[-/_]", " ", w)):
        out += _digit_piece(piece) if piece[0] in "$0123456789" else [piece]
    return out


def _read_numbers(words: list, k: int) -> tuple:
    """Number words from words[k] on ("three forty seven" is 3 and 47, "two thousand twenty six" is
    2026). Returns (index after them, [(digits, ordinal)])."""
    numbers, total, chunk, last = [], 0, 0, None

    def close(ordinal=False):
        nonlocal total, chunk, last
        if last is not None:
            numbers.append((str(total + chunk), ordinal))
        total, chunk, last = 0, 0, None

    i = k
    while i < len(words):
        w = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if w == "and" and last in ("hundred", "scale") and nxt in _NUMBER_WORDS:
            i += 1
            continue
        if w == "oh" and last is not None and nxt in _UNITS:
            close()
            numbers.append(("0", False))
            i += 1
            continue
        if w == "a" and nxt in ("hundred", "thousand", "million") and last is None:
            i += 1
            continue
        ordinal = w in _ORDINALS
        if ordinal:
            n = _ORDINALS[w]
            kind = "unit" if n < 10 else "teen" if n < 20 else "tens" if n < 100 else "hundred" if n == 100 else "scale"
        elif w in _UNITS:
            n, kind = _UNITS[w], "unit"
        elif w in _TEENS:
            n, kind = _TEENS[w], "teen"
        elif w in _TENS:
            n, kind = _TENS[w], "tens"
        elif w == "hundred":
            n, kind = 100, "hundred"
        elif w in _SCALES:
            n, kind = _SCALES[w], "scale"
        else:
            break
        joins = (kind == "unit" and (last == "tens" and chunk % 10 == 0 or last in ("hundred", "scale"))) or \
                (kind in ("teen", "tens") and last in ("hundred", "scale")) or \
                (kind == "hundred" and last in ("unit", "teen", "tens") and chunk < 100) or \
                (kind == "scale" and last in ("unit", "teen", "tens", "hundred"))
        if not joins:
            close()
        if kind == "hundred":
            chunk = (chunk or 1) * 100 if joins or not ordinal else 100
        elif kind == "scale":
            total, chunk = total + (chunk or 1) * n, 0
        else:
            chunk += n
        last = kind
        i += 1
        if ordinal:
            close(True)
    close()
    return i, numbers


def _tokens(text: str) -> list:
    """(raw word, its tokens, number of each token or None, lead) per word. A number said in several
    words ("twenty eight") gives its tokens to the first; the rest have none and name it as lead."""
    raws = _RAW.findall(text or "")
    flat = [(p, i) for i, raw in enumerate(raws) for p in _pieces(raw)]
    toks = [[] for _ in raws]
    nums = [[] for _ in raws]
    lead = [None] * len(raws)
    k = 0
    while k < len(flat):
        w, i = flat[k]
        if w in _NUMBER_WORDS and not (w == "second" and k + 1 < len(flat) and flat[k + 1][0] == "of"):
            j, numbers = _read_numbers([x for x, _ in flat], k)
            if j > k:
                members = sorted({flat[x][1] for x in range(k, j)})
                for digits, ordinal in numbers:
                    toks[members[0]] += list(digits) + ([ORDINAL_MARK] if ordinal else [])
                    nums[members[0]] += [digits] * len(digits) + ([None] if ordinal else [])
                for m in members[1:]:
                    lead[m] = members[0]
                k = j
                continue
        toks[i].append(w)
        nums[i].append(None)
        k += 1
    for i in range(len(raws)):
        # Digits as written are one number per raw word: "3:47" is 347, "28" is 28.
        digits = "".join(t for t, n in zip(toks[i], nums[i]) if t.isdigit() and n is None)
        nums[i] = [n if n is not None else (digits if t.isdigit() else None) for t, n in zip(toks[i], nums[i])]
    return [(raw, toks[i], nums[i], lead[i]) for i, raw in enumerate(raws)]


def canon(text: str) -> list:
    """The tokens of a whole text in the form both sides are compared in."""
    return [w for _, ws, _, _ in _tokens(text) for w in ws]


def compared_words(text: str) -> list:
    """The words of a text in the compared form, each number as one word however it was
    written or said ("3:47" and "three forty seven" are both 347), ordinal marks left out."""
    out = []
    for _, ws, _, _ in _tokens(text):
        run = ""
        for w in ws:
            if w.isdigit():
                run += w
                continue
            if run:
                out.append(run)
                run = ""
            if w != ORDINAL_MARK:
                out.append(w)
        if run:
            out.append(run)
    return out


def word_count(text: str) -> int:
    """Words as written, a number said in several words counting as one."""
    return sum(1 for _, ws, _, lead in _tokens(text) if ws and lead is None)


def _streams(words: list) -> list:
    """Runs of consecutive digits: "three forty seven" and "3:47" are both "347"."""
    out, cur = [], ""
    for w in words + [""]:
        if w.isdigit():
            cur += w
        elif cur:
            out.append(cur)
            cur = ""
    return out
