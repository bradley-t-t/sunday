"""An answer's words cut into the pieces the streaming shortcut plays one at a time."""
import re

PIECE_MIN = 60          # a sentence shorter than this goes with the next, so short ones aren't a gap each

ABBREVIATION = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|etc|No|Mt|Ft|Ave|Inc|Co|approx|e\.g|i\.e|[A-Z])\.$")
SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")


def pieces(text):
    """text cut where its sentences end, a short sentence kept with the one after it, so each
    piece is a sentence or more. The first piece is the first sentence alone, so it plays soonest."""
    sentences = []
    for x in SENTENCE_END.split(" ".join(text.split())):
        if sentences and ABBREVIATION.search(sentences[-1]):
            sentences[-1] += " " + x.strip()
        elif x.strip():
            sentences.append(x.strip())
    if not sentences:
        return [""]
    out = [sentences[0]]
    cur = ""
    for x in sentences[1:]:
        cur = (cur + " " + x).strip()
        if len(cur) >= PIECE_MIN:
            out.append(cur)
            cur = ""
    if cur:
        if len(out) > 1:
            out[-1] += " " + cur
        else:
            out.append(cur)
    return out
