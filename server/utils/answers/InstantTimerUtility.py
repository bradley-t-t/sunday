"""A timer set or canceled, read from what was said: the part of InstantAnswerService.py that does."""
import re
from fractions import Fraction

from utils.answers.InstantAnswerUtility import _SMALL, _TENS, spoken
from utils.answers.InstantMathUtility import _amount, _plus_fraction

TIMER_MAX_S = 24 * 3600

_TIMER_UNITS = {"second": 1, "seconds": 1, "sec": 1, "secs": 1, "minute": 60, "minutes": 60, "min": 60, "mins": 60,
                "hour": 3600, "hours": 3600, "hr": 3600, "hrs": 3600}
_TIMER_VERB = r"(?:(?:set|start|make|create|put on|put|give me|run|get|begin|i need|i want|can i get|can i have|add)" \
              r"(?: me| up)? )?(?:a |an |the |another |one |my )?"
# Words before "timer" that describe it without naming it: "set a new timer for five minutes".
_PLAIN_TIMER = {"new", "another", "kitchen", "second", "quick", "separate", "countdown", "regular", "simple", "normal",
                "cooking"}
# A word that names a timer ("a pasta timer") is anything but these.
_NOT_LABEL = {"a", "an", "the", "my", "your", "new", "another", "quick", "short", "long", "kitchen", "is", "are",
              "was", "how", "what", "when", "where", "which", "much", "many", "time", "left", "on", "for", "of", "to",
              "in", "and", "with", "it", "this", "that", "me", "up", "set", "start", "stop", "cancel", "uh", "um",
              "count", "countdown", "down", "cooking", "simple", "regular", "normal", "half", "quarter", "like", "just",
              "real", "actually", "maybe", "please", "okay", "today", "tomorrow", "tonight", "now", "minute", "hour",
              "all", "both", "those", "these", "every", "any", "running", "current", "other", "first", "last"}


def _duration(toks: list):
    """(seconds, the single unit the speaker gave or None) for a duration that is the whole of toks:
    "five minutes", "an hour and a half", "one hour twenty minutes", "90 seconds"."""
    if not toks:
        return None
    total, i, units, last_size = Fraction(0), 0, [], None
    while i < len(toks):
        if units and toks[i] == "and":
            i += 1
        got = _amount(toks, i)
        if not got:
            return None
        value, i = got
        if i >= len(toks) or toks[i] not in _TIMER_UNITS:
            return None
        size = _TIMER_UNITS[toks[i]]
        if last_size is not None and size >= last_size:
            return None
        i += 1
        value, i = _plus_fraction(toks, i, value)
        if value <= 0:
            return None
        total += value * size
        units.append((value, size))
        last_size = size
    seconds = int(round(total))
    single = units[0] if len(units) == 1 and units[0][0].denominator == 1 else None
    return seconds, single


def _length_said(seconds: int, single) -> tuple:
    """(adjective, phrase): ("five-minute", None) for one whole unit as the speaker gave it, or
    (None, "an hour and a half") for anything else."""
    names = {1: "second", 60: "minute", 3600: "hour"}
    if single:
        value, size = single
        return spoken.words(int(value)) + "-" + names[size], None
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h and m == 30 and not s:
        return None, "an hour and a half" if h == 1 else f"{spoken.words(h)} and a half hours"
    if m and s == 30 and not h:
        return None, "a minute and a half" if m == 1 else f"{spoken.words(m)} and a half minutes"
    given = [(v, name) for v, name in ((h, "hour"), (m, "minute"), (s, "second")) if v]
    if len(given) == 1:
        v, name = given[0]
        return spoken.words(v) + "-" + name, None
    return None, " and ".join(f"{spoken.words(v)} {name}{'' if v == 1 else 's'}" for v, name in given)


def _label(words: str) -> str | None:
    """A one- or two-word name for a timer, or None when the words are not one."""
    w = words.split()
    if not 1 <= len(w) <= 2 or any(not x.isalpha() or len(x) < 3 or x in _NOT_LABEL or x in _TIMER_UNITS
                                   or x in _SMALL or x in _TENS for x in w):
        return None
    return " ".join(w)


def _timer(text: str, now: float, data_dir) -> dict | None:
    m = re.match(rf"^{_TIMER_VERB}(?P<pre>.*?)\btimer\b(?P<post>.*)$", text)
    if not m:
        return None
    pre = m.group("pre").split()
    while pre and pre[0] in _PLAIN_TIMER:
        pre = pre[1:]
    pre = " ".join(pre)
    post = re.sub(r"^(?:on )?(?:for|of) ", "", m.group("post").strip())
    label = None
    # "... for ten minutes for the pasta": the last words name it.
    named = re.match(r"^(?P<length>.+?) for (?:the |my )?(?P<label>[a-z]+)$", post)
    if named and _label(named.group("label")) and _duration(named.group("length").split()):
        label, post = _label(named.group("label")), named.group("length")
    if pre and post:
        # "a pasta timer for ten minutes"
        if label or not _label(pre):
            return None
        label, pre = _label(pre), ""
    if post:
        length = _duration(post.split())
    elif pre:
        # "a ten minute timer", "a twelve minute pizza timer"
        words = pre.split()
        length = _duration(words)
        for cut in (1, 2):
            if not length and len(words) > cut and _label(" ".join(words[-cut:])):
                length = _duration(words[:-cut])
                label = _label(" ".join(words[-cut:])) if length else None
    else:
        return None
    if not length:
        return None
    seconds, single = length
    if not 1 <= seconds <= TIMER_MAX_S:
        return None
    adjective, phrase = _length_said(seconds, single)
    if adjective:
        named = f"{adjective} {label} timer" if label else f"{adjective} timer"
        say, line = f"{spoken.cap(named)} started.", f"Your {label + ' timer' if label else named} is done."
    else:
        say = f"{spoken.cap(label + ' timer') if label else 'Timer'} started for {phrase}."
        line = f"Your {label} timer is done." if label else f"Your timer for {phrase} is done."
    timer = {"seconds": seconds, "line": line}
    if label:
        timer["label"] = label
    return {"say": say, "kind": "timer", "timer": timer}


_CANCEL = re.compile(r"^(?P<verb>cancel|stop|end|clear|delete|remove|turn off|kill|dismiss|shut off|get rid of|"
                     r"never mind|turn|shut)"
                     r"(?: (?P<all>all(?: of)?(?: the| my)?|the|my|that|this|both(?: of)?(?: the| my)?|those|these))?"
                     r"(?: (?P<label>[a-z]+(?: [a-z]+)?))?? (?P<n>timers?)(?P<off> off)?$")


def _cancel(text: str, now: float, data_dir) -> dict | None:
    m = _CANCEL.match(text)
    if not m or m.group("verb") in ("turn", "shut") and not m.group("off"):
        return None
    label = None
    if m.group("label"):
        label = _label(m.group("label"))
        if not label:
            return None
    many = m.group("n") == "timers" or (m.group("all") or "").startswith(("all", "both"))
    said = (label + " timer" if label else "timer") + ("s" if many else "")
    out = {"say": f"{spoken.cap(said)} canceled.",
           "kind": "cancel_timer", "cancel_timers": True,
           "say_if_none": "There's no timer running." if not label else f"There's no {label} timer running."}
    if label:
        out["label"] = label
    return out
