"""One line said aloud, or about to be, and whether it says what an earlier one did: the rules of
RepeatGuardService.py that need no model."""
import difflib
import itertools
import time
from collections import Counter

from utils.spoken_forms.ComparedWordUtility import ORDINAL_MARK, compared_words

NEAR_EXTRA = 0.25                   # near: the longer line may add this share of meaningful words
NEAR_ORDER = 0.6                    # and the two must line up this well, word for word
CONTAINED = 0.85                    # contained: this share of the line, in runs of 2+ words, inside an earlier one
CONTAINED_MIN = 4                   # meaningful words a line needs before containment alone condemns it


# Words that carry no meaning of their own. "not", "no" and "never" are not among them:
# "the site is live" and "the site is not live" are different news.
_STOP = set("""a an the is are was were be been being am to of in on at for and or but it its this that
these those i you he she we they me him her us them my your his our their so do does did as by with from
will would shall have has had just then there here up out about into over than also very really can could
should may might must get got gets getting go goes going one ones all any some there's oh well okay ok yes
yeah sure right now""".split()) | {ORDINAL_MARK}


def _stem(w: str) -> str:
    """Enough to make "sites" and "site", "built" and "builds" one word on both sides."""
    if w.isdigit() or len(w) <= 3:
        return w
    for end, keep in (("ing", 4), ("ies", 3), ("ed", 3), ("es", 3), ("s", 3)):
        if w.endswith(end) and len(w) - len(end) >= keep and not w.endswith("ss"):
            return w[: -len(end)] + ("y" if end == "ies" else "")
    return w


# The words of a line in one form: lower case, contractions spelled out, punctuation gone, and
# each number as one token however it was written or said, the same reading OwnVoiceUtility.strip_echo uses.
words = compared_words


# Words too general to tell one piece of news from another. Only coverage skips them; the exact,
# near and contained rules still compare every meaningful word.
_GENERIC_WORDS = """only every each when before after through already more most less much many still again even
too what which who whom how why where because if while until since both other another such same own around
anything anywhere nothing something someone anyone everything everywhere somewhere thing things way lot lots
see saw seen said say says tell told know knew think make made need want like let keep put take come came back
off under"""


class Line:
    """One thing said aloud, or about to be."""
    _ids = itertools.count(1)
    __slots__ = ("id", "at", "text", "words", "content", "nums", "telling", "qid", "device", "kind", "source")

    def __init__(self, text: str, at: float = 0.0, qid=None, device=None, kind: str = "content", source: str = ""):
        self.id = next(Line._ids)
        self.at = at or time.time()
        self.text = " ".join((text or "").split())
        self.words = words(self.text)
        self.nums = Counter(w for w in self.words if w.isdigit())
        self.content = Counter(_stem(w) for w in self.words if not w.isdigit() and w not in _STOP)
        # What it tells: its meaningful words less the general ones, and its numbers.
        self.telling = {w for w in self.content if w not in _GENERIC} | set(self.nums)
        self.qid, self.device, self.kind, self.source = qid, device, kind, source

    def __repr__(self):
        return f"Line({self.text!r}, {self.kind}, {self.qid})"


def _contained(short: Line, long: Line) -> bool:
    """Whether every meaningful word of short is in long and most of it lines up in runs of 2+ words.
    One word swapped ("Dallas" for "Austin") is not containment."""
    if sum(short.content.values()) < CONTAINED_MIN or short.nums - long.nums or short.content - long.content \
            or len(short.words) > len(long.words):
        return False
    blocks = difflib.SequenceMatcher(None, short.words, long.words, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size >= 2) >= CONTAINED * len(short.words)


def compare(new: Line, old: Line) -> str:
    """"exact", "near", "contained" or "" for a new line against one said earlier."""
    if new.words and new.words == old.words:
        return "exact"
    if new.nums == old.nums and (new.content or old.content):
        short, long = sorted((new.content, old.content), key=lambda c: sum(c.values()))
        extra = sum((long - short).values())
        if not (short - long) and extra <= int(NEAR_EXTRA * sum(long.values())) and \
                difflib.SequenceMatcher(None, new.words, old.words, autojunk=False).ratio() >= NEAR_ORDER:
            return "near"
    if _contained(new, old):
        return "contained"
    return ""


_GENERIC = {_stem(w) for w in _GENERIC_WORDS.split()}


def covered(new: Line, earlier: list) -> float:
    """The share of the new line's telling words the earlier lines hold between them; a line can only
    restate what was said when this is most of it. No telling words: never covered."""
    if not new.telling:
        return 0.0
    have = set().union(*(x.telling for x in earlier)) if earlier else set()
    return len(new.telling & have) / len(new.telling)
