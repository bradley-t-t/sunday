"""Sunday's own voice coming back through the mic: which of the words heard are its own, by the words it
said and by how they sound, and which are left as the speaker's."""

import difflib
import os
import re

from utils.barge_ins.BargeInPhraseUtility import PLAIN_STOP, REDIRECT, STOP
from utils.spoken_forms.ComparedWordUtility import ORDINAL_MARK, _streams, _tokens, canon, compared_words
from utils.texts.TextUtility import sentences

ECHO_RUN = 3          # this many words in a row that Sunday is saying are its own voice, not the speaker's
ECHO_LEFT = 2         # fewer of the speaker's words than this left over: the whole thing was echo
# A transcript with more than this share of its words in runs of Sunday's recent speech (2+ words in
# order), or under ECHO_FRAGMENT words left that it all said, is dropped unanswered.
ECHO_SHARE = 0.5
ECHO_FRAGMENT = 4


def _runs(toks: list, said: list, whole: bool = True) -> list:
    """Token positions of each run of heard words that matches what Sunday said, in order. whole: a
    raw word counts only if all of it matched, so a number is never cut in half."""
    flat, owner = [], []
    for i, (_, words, _, _) in enumerate(toks):
        flat += words
        owner += [i] * len(words)
    if not said or not flat:
        return []
    runs = []
    for b in difflib.SequenceMatcher(None, flat, said, autojunk=False).get_matching_blocks():
        if not b.size:
            continue
        span = range(b.a, b.a + b.size)
        if whole:
            full = {i for i in {owner[k] for k in span} if all(k in span for k, o in enumerate(owner) if o == i)}
            run = [k for k in span if owner[k] in full]
        else:
            run = list(span)
        if run:
            runs.append(run)
    return runs


def _run_length(run: list, toks: list) -> int:
    """How many words a run is, counting each number once however many digits it has."""
    flat = [(w, n, i) for i, (_, ws, ns, _) in enumerate(toks) for w, n in zip(ws, ns)]
    seen, length = set(), 0
    for k in run:
        w, n, i = flat[k]
        if n is None:
            length += 1
        elif (i, n) not in seen:
            seen.add((i, n))
            length += 1
    return length


def strip_echo(heard: str, saying: str) -> tuple[str, int]:
    """The heard words with any run of Sunday's own words taken out, and how many tokens that was.
    Compared in one form, so "28" is "twenty eight" and "7 o'clock" is "seven o clock"."""
    toks = _tokens(heard)
    owner = [i for i, (_, ws, _, _) in enumerate(toks) for _ in ws]
    gone = {owner[k] for run in _runs(toks, canon(saying)) if _run_length(run, toks) >= ECHO_RUN for k in run}
    gone |= {i for i, t in enumerate(toks) if t[3] in gone}
    if not gone:
        return heard, 0
    keep = [raw for i, (raw, ws, _, lead) in enumerate(toks) if i not in gone and (ws or lead is not None)]
    return " ".join(keep), sum(len(toks[i][1]) for i in gone)


# A short answer that is only "yes" or "no" is the speaker's, whatever Sunday said; so is a mute or unmute.
_YES_NO = re.compile(r"^(?:yes|yeah|yep|yup|no|nope|nah)\b[\s,.!?]*(?:(?:sunday|please|thanks)[.!?]?)?$", re.I)
_MUTE = re.compile(r"\b(?:un-?)?mute[ds]?\b", re.I)


def own_voice(heard: str, recent: str) -> dict | None:
    """Why this transcript is Sunday's own recent speech (on any device) coming back, or None if it is
    the speaker's. A stop, a correction, a mute and a bare yes or no are never dropped."""
    text = " ".join((heard or "").split())
    said = canon(recent)
    toks = _tokens(text)
    flat = [(w, n) for _, ws, ns, _ in toks for w, n in zip(ws, ns)]
    words = [w for w, _ in flat]
    if not words or not said:
        return None
    rest, _ = strip_echo(text, recent)
    if any(STOP.match(x) or PLAIN_STOP.match(x) for x in sentences(text) + sentences(rest) + [rest]) \
            or REDIRECT.search(text) or _YES_NO.match(text) or _MUTE.search(text):
        return None
    vocab = {w for w in said if not w.isdigit()}
    streams = _streams(said)

    def known(w, n):
        # A number is one it said when its digits run together somewhere in what it said.
        return any(n in st for st in streams) if w.isdigit() else w in vocab

    runs = [r for r in _runs(toks, said, whole=False) if len(r) >= 2 and any(words[k] not in _COMMON for k in r)]
    content = [k for k, w in enumerate(words) if w not in _COMMON]
    inside = {k for r in runs for k in r}
    mine = sum(1 for k in content if k in inside)
    if content and mine / len(content) > ECHO_SHARE:
        new = [words[k] for k in content if k not in inside and not known(*flat[k])]
        if len(runs) >= 2 or not new:
            return {"why": f"{mine} of its {len(content)} telling words are what it just said", "matched": mine,
                    "words": len(content), "rest": ""}
    left = [t for t in _tokens(rest) if t[1] or t[3] is not None]
    if left and len(left) < ECHO_FRAGMENT and all(known(w, n) for _, ws, ns, _ in left for w, n in zip(ws, ns)):
        return {"why": f"what is left, {rest!r}, is only words it just said",
                "matched": len(words) - sum(len(t[1]) for t in left), "words": len(words), "rest": rest}
    return None


# Words too common to tell the speaker's voice from its own.
_COMMON = set("a an the is are was were be been to of in on at for and or but it its this that these those i you he "
              "she we they me my your our so do does did not no as by with from".split()) | {ORDINAL_MARK}

# Catches Sunday's own sentence heard back as sound-alike words ("client" for "plant"), which
# own_voice misses. A match only stops that line from cutting Sunday off; it never drops a question.

FUZZY_ECHO = float(os.environ.get("VOICE_FUZZY_ECHO", "0.6"))   # this share lined up is its own voice
FUZZY_MIN = 5          # under this many words, too short to tell
FUZZY_DROP_MIN = 6     # a statement this long that lines up is dropped unanswered; shorter ones only never cut


def _skeleton(w: str) -> str:
    return w[:1] + re.sub(r"[aeiouy]", "", w[1:]) if len(w) > 2 else w


def _alike(a: str, b: str) -> bool:
    if a == b:
        return True
    if a.isdigit() or b.isdigit():
        return a.isdigit() and b.isdigit() and len(a) == len(b) >= 2 and sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) < 3 or len(b) < 3 or a in _COMMON or b in _COMMON:
        return False      # short and common words only count when they are the same word
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if len(a) >= 4 and len(b) >= 4:
        r = max(r, difflib.SequenceMatcher(None, _skeleton(a), _skeleton(b)).ratio())
    return r >= 0.6


def _aligned(alike: list, a: int, b: int) -> int:
    """How many heard words line up, in order, with words a..b of what was said that sound
    like them. alike[k][j]: heard word k sounds like said word j."""
    prev = [0] * (b - a + 1)
    for row in alike:
        cur = [0] * (b - a + 1)
        for j in range(1, b - a + 1):
            cur[j] = max(prev[j], cur[j - 1], prev[j - 1] + row[a + j - 1])
        prev = cur
    return prev[-1]


def sounds_like_said(heard: str, saying: str) -> tuple[float, str]:
    """(share of what was heard that lines up with some stretch of what Sunday was saying no
    longer than 1.4 times it, that stretch). 0 when too short to tell."""
    h, s = compared_words(heard)[:40], compared_words(saying)[-400:]
    n = len(h)
    if n < FUZZY_MIN or not s:
        return 0.0, ""
    cache: dict = {}
    alike = [[cache.setdefault((x, y), _alike(x, y)) if (x, y) not in cache else cache[(x, y)] for y in s] for x in h]
    longest = int(n * 1.4) + 1
    best, where = 0.0, ""
    for i in range(len(s)):
        j = min(len(s), i + longest)
        if i and j - i < max(2, int(n * 0.7)):
            break
        share = _aligned(alike, i, j) / n
        if share > best:
            best, where = share, " ".join(s[i:j])
    return round(best, 2), where


def _root(w: str) -> str:
    return w.split("'")[0]


def his_words(heard: str, around: str) -> list:
    """Heard words that are not Sunday's own. Matched loosely, since the recognizer writes its residual
    voice back approximately ("fitting" as "fitted"); common words never count as the speaker's."""
    pool = sorted({_root(w) for w in canon(around)})
    return [w for w in (_root(w) for w in canon(heard)) if w and w not in _COMMON and not _said(w, pool)]


def _said(w: str, pool: list) -> bool:
    if w in pool:
        return True
    # Loose only for longer words: a short one ("stop") is never its own because it sounds
    # like one it said ("top").
    if len(w) >= 5 and difflib.get_close_matches(w, pool, n=1, cutoff=0.8):
        return True
    return len(w) >= 6 and any(len(os.path.commonprefix([w, p])) >= 4 and len(p) >= 6 for p in pool)


def his_tail(sentence: str, around: str) -> str:
    """The words at the end of a sentence that are the speaker's, back to the last one that is its own:
    the recognizer runs a short "stop" into the sentence of its own voice around it."""
    pool = sorted({_root(w) for w in canon(around)})
    toks = [(raw, ws) for raw, ws, _, lead in _tokens(re.sub(r"[^\w\s'\u2019$%:.,-]", " ", sentence))
            if ws or lead is not None]
    i = len(toks)
    while i > 0:
        if any(w not in _COMMON and _said(w, pool) for w in toks[i - 1][1]):
            break
        i -= 1
    tail = toks[i:]
    return " ".join(raw.strip(",.!?;:") for raw, _ in tail) \
        if any(w not in _COMMON for _, words in tail for w in words) else ""
