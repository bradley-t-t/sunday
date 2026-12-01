#!/usr/bin/env python3
"""The hard rule, enforced in code on every path (voice on any device, the app's chats):
a reply is English and at most four sentences. system_prompt.md asks the model for this;
enforce() is what guarantees it before anything is spoken or shown.

  enforce(text)  -> at most MAX_SENTENCES sentences; text that is not English is replaced by
                    NOT_ENGLISH (a model rewrite would block the speaking path).
    brevity.py selftest
"""
import re
import sys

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


def selftest() -> int:
    five = "One. Two. Three. Four. Five."
    cases = [
        (enforce(five), "One. Two. Three. Four."),
        (enforce("It's 3.5 percent. Dr. Smith agreed at 5 p.m. today. Fine. Good. Bad."),
         "It's 3.5 percent. Dr. Smith agreed at 5 p.m. today. Fine. Good."),
        (enforce("Yes, every two hours."), "Yes, every two hours."),
        (enforce("Hola, ¿cómo estás? Todo está bien con el servidor y los correos de hoy."), NOT_ENGLISH),
        (enforce("今日はいい天気ですね。"), NOT_ENGLISH),
        (enforce(""), ""),
        (enforce("Alex, Sam, Ana, Priya."), "Alex, Sam, Ana, Priya."),
    ]
    bad = [(got, want) for got, want in cases if got != want]
    for got, want in bad:
        print("FAIL", repr(got), "!=", repr(want))
    print("ok" if not bad else f"{len(bad)} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(selftest() if sys.argv[1:] == ["selftest"] else 2)
