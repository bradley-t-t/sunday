#!/usr/bin/env python3
"""Every reply on every path is English and at most four sentences, enforced here. Non-English text is
replaced with NOT_ENGLISH, not rewritten, since a model rewrite would hold up speech."""
import re

MAX_SENTENCES = 4
NOT_ENGLISH = "Sorry, let me say that in English. Ask me again and I'll answer."

_ABBREV = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|vs|etc|e\.g|i\.e|No|Jr|Sr)|\b[ap]\.m|\b[A-Z])\.$", re.I)
_BOUNDARY = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")
_STOP = set("""the a an and or but if so of to in on at for with from by is are was were be been am do does did
done have has had it its this that these those i you he she we they me my your his her our their there here
not no yes can could will would should may might what when where who why how which as just now then than
also all any some more most very too up out about into over after before again still one two""".split())

_FOREIGN = set("""el la los las un una es son está están con por para que del al y o pero muy bien todo hoy como
le les des est sont avec pour dans pas je tu nous vous ce cette et ou mais très aujourd'hui der die das und ist
sind mit für nicht ich du wir sie ein eine heute o os uma não são com para você hoje il lo gli di che è sono
per non ho oggi""".split())


def sentences(text: str) -> list:
    """Split into sentences, not splitting after an abbreviation, initial or a decimal."""
    out, start = [], 0
    for m in _BOUNDARY.finditer(text):
        piece = text[start:m.start()]
        if _ABBREV.search(piece.rstrip("\"')]")):
            continue
        out.append(text[start:m.end()].strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def is_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    if sum(1 for c in letters if ord(c) > 0x24F) / len(letters) > 0.3:      # another script
        return False
    words = [w.lower().strip("'") for w in re.findall(r"[A-Za-z\u00C0-\u024F']+", text)]
    english = sum(w in _STOP for w in words)
    foreign = sum(w in _FOREIGN for w in words) + sum(1 for c in letters if c in "¿¡ñßãõç")
    return not (foreign >= 3 and foreign > english)


def enforce(text: str, most: int = MAX_SENTENCES) -> str:
    """The reply in English and in at most `most` sentences; anything else is replaced or cut."""
    if not text or not text.strip():
        return text
    if not is_english(text):
        return NOT_ENGLISH
    parts = sentences(text.strip())
    if len(parts) <= most:
        return text
    return " ".join(parts[:most])
