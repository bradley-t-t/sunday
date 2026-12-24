"""What a routine is called: its name from its comment or its script, its id, and its name in title case."""
import os
import re

from utils.spoken_forms.SpokenFormUtility import cap


def _flat(v):
    """A value as one line of text, "" for nothing."""
    return " ".join(str(v or "").split())


def _prose(lines):
    return _flat(" ".join(lines))


def _name_from(comment):
    """The routine's name from the first sentence of its comment, and the rest as what it does."""
    parts = re.split(r"((?<=[.!?])\s+|:\s)", comment, maxsplit=1)
    first, rest = parts[0], (parts[2] if len(parts) > 2 else "")
    if rest[:1].islower():
        rest = cap(rest)
    first = re.sub(r"\s*\([^)]*\)", "", first).strip().rstrip(".")
    first = re.sub(r"^(The|A|An)\s+", "", first)
    first = re.sub(r"\s+routine$", "", first, flags=re.I)
    if not first or len(first) > 48:
        return "", comment
    return cap(first), rest


def _pretty(stem):
    stem = re.sub(r"[-_](run|tick)$", "", stem)
    text = " ".join(w.upper() if len(w) <= 2 else w for w in re.split(r"[-_]", stem))
    return cap(text)


def _stem(path):
    return re.sub(r"\.(sh|py|mjs|js)$", "", os.path.basename(path))


def _rid(stem):
    return re.sub(r"[-_](run|tick)$", "", stem).replace("_", "-")


_SMALL = {"a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet", "to", "of", "in",
          "on", "at", "by", "as", "per", "via", "vs", "from", "into", "with"}


def title_case(name):
    """A routine's name in title case ("Site Uptime Checks for the Status Page"). Words with inner capitals (iPhone) stay
    as written; small joining words stay lower unless first or last."""
    words = str(name or "").split()
    out = []
    for i, w in enumerate(words):
        if any(c.isupper() for c in w[1:]) or not w[:1].isalpha() and not w[1:2].isalpha():
            out.append(w)
            continue
        parts = w.split("-")
        edge = i == 0 or i == len(words) - 1
        fixed = []
        for j, part in enumerate(parts):
            bare = part.lower().strip("\"'(),.:;!?")
            if bare in _SMALL and not (edge and (j == 0 if i == 0 else j == len(parts) - 1)):
                fixed.append(part.lower())
            else:
                k = next((n for n, c in enumerate(part) if c.isalpha()), None)
                fixed.append(part if k is None else part[:k] + part[k].upper() + part[k + 1:])
        out.append("-".join(fixed))
    return " ".join(out)
