#!/usr/bin/env python3
"""The spoken form: a line rewritten the way a person says it, before a voice reads it.

A voice reads exactly what is written. Kokoro's front end (espeak-ng) says "Oct 2" as
"oct two", "CDT" as three letters, "$792.30" as "dollar seven hundred ninety two point
three zero" and "00:00" as four zeros, and ElevenLabs Flash, a small model, does not
normalize numbers reliably either. So dates, times, money, units, symbols and the
written shorthand are turned into words here, the way someone would say them across
the room. This goes to the voice alone: the popup, the logs and the speech gate see the
line as written, and pronounce.py respells the result for each engine after this.

It never adds a fact. A year is dropped only when it is this year, a time zone only
when it follows a clock time, and a written aside in brackets becomes a spoken one
between commas.

The answer to a yes or no question is said as the word and a few words at most (brief):
"Yes, every two hours." What else was written goes to his screen and is never read out; he
asks if he wants it. An answer to anything else, and an announcement, is said whole.

Machine text - a shell's error line, a stack trace, an exit code, a path - is never said
(machine): the speech gate refuses a reply that holds it, and /say an announcement.

    python3 spoken.py check              # the tables against their expected outputs
    python3 spoken.py say "Oct 1 2026 00:00 CDT"
    python3 spoken.py brief "Is it live?" "Yes, it's live, and the letters go out at seven."
    python3 spoken.py machine "That one failed on me: zsh:cd:1: no such file or directory"
"""
import re
import sys
import time

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
           "nine": "ninth", "twelve": "twelfth"}


def words(n: int) -> str:
    """A whole number in words: 1204 -> one thousand two hundred four."""
    if n < 0:
        return "minus " + words(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + words(n % 100) if n % 100 else "")
    for size, name in ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            return words(n // size) + " " + name + (" " + words(n % size) if n % size else "")
    return str(n)


def ordinal(n: int) -> str:
    """first, second, twenty-third."""
    w = words(n)
    head, sep, last = w.rpartition("-") if "-" in w.split(" ")[-1] else w.rpartition(" ")
    if last in ORDINAL:
        last = ORDINAL[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return head + sep + last


def year(y: int) -> str:
    """2026 -> twenty twenty-six, 2005 -> two thousand five, 1999 -> nineteen ninety-nine."""
    if 2000 <= y < 2010:
        return "two thousand" + (" " + words(y % 100) if y % 100 else "")
    hi, lo = divmod(y, 100)
    if lo == 0:
        return words(hi) + " hundred"
    return words(hi) + " " + ("oh " + words(lo) if lo < 10 else words(lo))


def decimal(text: str) -> str:
    """12.5 -> twelve point five; 1,204 -> one thousand two hundred four."""
    whole, _, frac = text.replace(",", "").partition(".")
    out = words(int(whole or "0"))
    return out + (" point " + " ".join(ONES[int(d)] for d in frac) if frac else "")


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
MONTH = {m.lower(): i + 1 for i, m in enumerate(MONTHS)}
MONTH.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
              "oct": 10, "nov": 11, "dec": 12})
DAYS = {"mon": "Monday", "tue": "Tuesday", "tues": "Tuesday", "wed": "Wednesday", "thu": "Thursday",
        "thur": "Thursday", "thurs": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
ZONES = {"C": "Central", "E": "Eastern", "P": "Pacific", "M": "Mountain"}

# Months are matched with their capital, so "may" the verb and "mar" the word stay as they are.
_MON = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|" \
       r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)"
_ZONE = r"(?:[CEPM][SD]?T|AK[SD]T|HST|UTC|GMT|Z)"
# A clock time: 10:52, 9:05 p.m., 13:45:10 CDT, 10 AM. The minutes are required unless a.m. or p.m. follows.
_TIME = (r"(?:(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?::[0-5]\d(?:\.\d+)?)?"
         r"|(?P<h2>1[0-2]|0?[1-9])(?=\s?[AaPp]\.?[Mm]\b))"
         r"(?:\s?(?P<ap>[AaPp])(?:\.[Mm]\.?|[Mm])(?![A-Za-z]))?"
         rf"(?:\s?(?P<tz>{_ZONE})\b)?")


def clock(h: int, m: int, ap: str | None) -> str:
    """A time the way it is said: ten fifty-two p.m., ten o'clock, midnight, noon."""
    if ap is None and h > 12:
        h, ap = h - 12, "p"
    elif ap is None and h == 0:
        if m == 0:
            return "midnight"
        h, ap = 12, "a"
    if ap is not None and h == 12 and m == 0:
        return "noon" if ap.lower() == "p" else "midnight"
    if ap is not None and h == 0:
        h = 12
    said = words(h) + (" oh " + words(m) if 0 < m < 10 else " " + words(m) if m else "")
    if ap is not None:
        return said + (" p.m." if ap.lower() == "p" else " a.m.")
    return said if m else said + " o'clock"


def _time(match, prefix="") -> str:
    g = match.groupdict()
    if g.get(prefix + "h2"):
        return clock(int(g[prefix + "h2"]), 0, g[prefix + "ap"])
    return clock(int(g[prefix + "h"]), int(g[prefix + "m"]), g[prefix + "ap"])


def _date(month: int, day: int | None, yr: int | None, this_year: int) -> str:
    out = MONTHS[month - 1] + (" " + ordinal(day) if day else "")
    if yr and yr != this_year:
        out += (", " if day else " ") + year(yr)
    return out


def _dated(text: str, this_year: int) -> str:
    timed = _TIME.replace("?P<", "?P<t_")
    after = rf"(?:,?\s+(?:at\s+)?(?:{timed}))?"

    def with_time(m, said):
        if m.group("t_h") or m.group("t_h2"):
            said += " at " + _time(m, "t_")
        return said

    # 2026-10-15, 2026-10-15T10:52:00Z
    def iso(m):
        said = _date(int(m.group("mo")), int(m.group("d")), int(m.group("y")), this_year)
        if m.group("hh"):
            said += " at " + clock(int(m.group("hh")), int(m.group("mm")), None)
        return said
    text = re.sub(r"\b(?P<y>(?:19|20)\d\d)-(?P<mo>0[1-9]|1[0-2])-(?P<d>0[1-9]|[12]\d|3[01])"
                  r"(?:[T ](?P<hh>[01]\d|2[0-3]):(?P<mm>[0-5]\d)(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?\b",
                  iso, text)

    # Thu, Oct 15 -> Thursday, October fifteenth
    text = re.sub(r"\b(Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun)\b\.?(?=,?\s+(?:" + _MON + r"\b|\d))",
                  lambda m: DAYS[m.group(1).lower()], text)

    # Oct 1 2026 00:00 CDT, October 2nd, Oct. 15, 2026 at 3 PM
    def month_first(m):
        day = int(m.group("d"))
        if not 1 <= day <= 31:
            return m.group(0)
        yr = int(m.group("y")) if m.group("y") else None
        return with_time(m, _date(MONTH[m.group("mon").lower()], day, yr, this_year))
    text = re.sub(rf"\b(?P<mon>{_MON})\.?\s+(?P<d>[0-3]?\d)(?:st|nd|rd|th)?\b(?!:)"
                  rf"(?:,?\s+(?P<y>(?:19|20)\d\d)\b)?{after}", month_first, text)

    # 15 Oct 2026, 1st of October
    def day_first(m):
        day = int(m.group("d"))
        if not 1 <= day <= 31:
            return m.group(0)
        yr = int(m.group("y")) if m.group("y") else None
        return with_time(m, _date(MONTH[m.group("mon").lower()], day, yr, this_year))
    text = re.sub(rf"\b(?P<d>[0-3]?\d)(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>{_MON})\b\.?"
                  rf"(?:,?\s+(?P<y>(?:19|20)\d\d)\b)?{after}", day_first, text)

    # October 2026, Oct. -> October
    text = re.sub(rf"\b(?P<mon>{_MON})\.?\s+(?P<y>(?:19|20)\d\d)\b",
                  lambda m: _date(MONTH[m.group("mon").lower()], None, int(m.group("y")), this_year)
                  if int(m.group("y")) != this_year else MONTHS[MONTH[m.group("mon").lower()] - 1], text)
    text = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.(?=\s)",
                  lambda m: MONTHS[MONTH[m.group(1).lower()] - 1], text)

    # 10/15/2026, 10/15/26, and 10/15 after "on"
    def slashed(m):
        mo, day = int(m.group("mo")), int(m.group("d"))
        yr = m.group("y")
        yr = (int(yr) + (2000 if len(yr) == 2 else 0)) if yr else None
        return _date(mo, day, yr, this_year)
    text = re.sub(r"\b(?P<mo>1[0-2]|0?[1-9])/(?P<d>3[01]|[12]\d|0?[1-9])/(?P<y>(?:19|20)?\d\d)\b", slashed, text)
    text = re.sub(r"(?<=\bon )(?P<mo>1[0-2]|0?[1-9])/(?P<d>3[01]|[12]\d|0?[1-9])(?P<y>)\b(?!/)", slashed, text)
    return text


def _money(m) -> str:
    sign = "minus " if m.group("neg") else ""
    whole, cents, scale = m.group("n").replace(",", ""), m.group("c"), m.group("scale")
    if scale:
        size = {"k": "thousand", "m": "million", "mm": "million", "b": "billion", "bn": "billion"}.get(
            scale.lower(), scale.lower())
        return sign + decimal(whole + ("." + cents if cents else "")) + " " + size + " dollars"
    dollars = int(whole)
    c = int((cents or "0").ljust(2, "0"))
    parts = []
    if dollars or not c:
        parts.append(words(dollars) + (" dollar" if dollars == 1 else " dollars"))
    if c:
        parts.append(words(c) + (" cent" if c == 1 else " cents"))
    return sign + " and ".join(parts)


UNITS = [("ms", "millisecond"), ("msec", "millisecond"), ("secs?", "second"), ("mins?", "minute"),
         ("hrs?", "hour"), ("GB", "gigabyte"), ("MB", "megabyte"), ("KB", "kilobyte"), ("TB", "terabyte"),
         ("GHz", "gigahertz"), ("MHz", "megahertz"), ("kHz", "kilohertz"), ("Mbps", "megabit per second"),
         ("Gbps", "gigabit per second"), ("kbps", "kilobit per second"), ("fps", "frame per second"),
         ("px", "pixel"), ("kg", "kilogram"), ("km", "kilometer"), ("lbs?", "pound"), ("ft", "foot")]

SHORTHAND = [
    (r"\be\.g\.,?", "for example,"), (r"\bi\.e\.,?", "that is,"), (r"\betc\.", "and so on."),
    (r"\betc\b", "and so on"), (r"\bvs\.?(?=\s)", "versus"), (r"\bapprox\.?(?=\s)", "about"),
    (r"\bincl\.(?=\s)", "including"), (r"\bN/A\b", "not available"), (r"\bw/o\b", "without"),
    (r"\bw/(?=\s|\w)", "with "), (r"\band/or\b", "and or"), (r"\b24/7\b", "twenty-four seven"),
]


def form(text: str, this_year: int | None = None) -> str:
    """The line as it is said."""
    if not text or not text.strip():
        return text
    this_year = this_year or time.localtime().tm_year
    t = text

    # The written reply's layout: its labels are for the eye.
    t = re.sub(r"(?:(?<=^)|(?<=[.!?]\s))(?:Why|What|Touched|Proof|Note|Summary|Status|Result)\s*:\s+", "", t)
    # A web address is said as its domain; an email address with "at".
    t = re.sub(r"\bhttps?://(?:www\.)?([\w-]+(?:\.[\w-]+)+)[^\s,;)]*", r"\1", t)
    t = re.sub(r"\bwww\.([\w-]+(?:\.[\w-]+)+)[^\s,;)]*", r"\1", t)
    t = re.sub(r"\b([\w.+-]+)@([\w-]+(?:\.[\w-]+)+)\b", r"\1 at \2", t)

    t = _dated(t, this_year)
    # Clock times left over, with any time zone after them dropped.
    t = re.sub(r"\b" + _TIME + r"(?![\d:])", lambda m: _time(m), t)
    # A time zone on its own: "between 7 and 5 CST" -> Central time.
    t = re.sub(r"\b([CEPM])[SD]T\b", lambda m: ZONES[m.group(1)] + " time", t)

    t = re.sub(r"(?P<neg>[-−]\s?)?\$(?P<n>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<c>\d{1,2}))?"
               r"(?:\s?(?P<scale>[kKmMbB]n?|MM|thousand|million|billion)\b)?", _money, t)
    t = re.sub(r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b", lambda m: decimal(m.group(0)), t)

    for short, unit in UNITS:
        def unit_word(m, unit=unit):
            n = m.group(1)
            one = n in ("1", "1.0")
            if " per " in unit:
                head, _, tail = unit.partition(" per ")
                return f"{n} {head}{'' if one else 's'} per {tail}"
            return f"{n} {unit if one else 'feet' if unit == 'foot' else unit + 's'}"
        t = re.sub(rf"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:{short})\b", unit_word, t)
    t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)[kK]\b", r"\1 thousand", t)
    t = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s?°\s?([FC])\b",
               lambda m: m.group(1) + " degrees" + (" Fahrenheit" if m.group(2) == "F" else " Celsius"), t)
    t = t.replace("°", " degrees")

    for written, said in SHORTHAND:
        t = re.sub(written, said, t, flags=re.I)

    # Symbols between numbers and words.
    t = re.sub(r"(?<=\d)\s?[x×](?=[\s.,;:!?]|$)", " times", t)
    t = re.sub(r"(?<=[\d\w)])\s?×\s?(?=[\d\w(])", " times ", t)
    t = re.sub(r"(?<=[\d)])\s*\+\s*(?=[\d($])|\s\+\s", " plus ", t)
    t = re.sub(r"(?<=[\d)])\s*[−]\s*(?=[\d($])|\s[−]\s", " minus ", t)
    t = re.sub(r"(?<=[\d)])\s*=\s*(?=[\d($a-z])|\s=\s", " equals ", t)
    t = re.sub(r"\s?(?:→|->|=>)\s?", " to ", t)
    t = re.sub(r"[~≈]\s?(?=[\d$])", "about ", t)
    t = re.sub(r"#(?=\d)", "number ", t)
    t = re.sub(r"\s?&\s?", " and ", t)
    # Ranges: 9-5, 2-3 days, 10–15.
    t = re.sub(r"(?<![\d-])(\d{1,4})\s?[–—]\s?(\d{1,4})(?![\d-])", r"\1 to \2", t)
    t = re.sub(r"(?<![\d.\-/])(\d{1,3})-(\d{1,3})(?![\d\-/])", r"\1 to \2", t)
    t = re.sub(r"(?<=[A-Za-z])–(?=[A-Za-z])", " to ", t)
    # Two words with a slash between them: Mac/PC -> Mac or PC.
    t = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z])", " or ", t)

    # A written aside in brackets is said between commas.
    t = re.sub(r"\s*\(([^()]{1,240})\)", r", \1,", t)
    t = re.sub(r"[\[\]{}<>]", "", t)

    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r",\s*(?=[,.;:!?])", "", t)
    t = re.sub(r"^,\s*", "", t)
    t = re.sub(r"(?<=[ap]\.m\.)\.(?!\.)", "", t)
    t = re.sub(r",$", ".", t)
    # A sentence that opened on a figure opens on its word.
    if t and text.lstrip()[:1] in "$0123456789":
        t = t[:1].upper() + t[1:]
    return t


# A yes or no, said: the word and this many words at most.
BRIEF_WORDS = 10
_VERDICT = re.compile(r"\s*(?:yes|no|yeah|yep|nope|not yet)(?=[.,;:!\u2014\u2013-]|\s*$)", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")
# Where a sentence can stop early and still be one: before "and", "because", a dash.
_CLAUSE = re.compile(r"\s*(?:;|\s[\u2014\u2013-]\s|,?\s(?:and|but|so|because|since|which|while|though|although)\s)", re.I)


def _count(text: str) -> int:
    return len(re.findall(r"[\w'\u2019-]+", text))


def _opening(text: str) -> str:
    text = text.strip().lstrip(".,;:!\u2014\u2013- ")
    return text[:1].upper() + text[1:]


# What he asked, read for whether a yes or no answers it: a question that opens on a verb
# like "is", "did" or "can", or a statement asked as one ("You tried my accounts?"). A what,
# why or how anywhere in it asks for more than the word, and so does a request.
_ASKS_MORE = re.compile(r"\b(?:what|what's|whats|why|how|how's|when|where|where's|who|who's|whom|whose|which|"
                        r"explain|describe|tell me|walk me|talk me|show me)\b", re.I)
_AUXILIARY = re.compile(
    r"(?:is|isn't|are|aren't|was|wasn't|were|weren't|am|do|don't|does|doesn't|did|didn't|can|can't|could|"
    r"couldn't|will|won't|would|wouldn't|should|shouldn't|shall|has|hasn't|have|haven't|had|hadn't|may|might|"
    r"must)\b", re.I)
_ADDRESS = re.compile(r"^\W*(?:(?:sunday|someday|sundae|hey|okay|ok|so|and|but|well|then|now|alright|right)\W+)*",
                      re.I)


def yes_no(question: str) -> bool:
    """A yes or no answers this: he said "yes or no", or every question in it is one that a
    yes or no answers and none asks what, why or how."""
    q = " ".join((question or "").replace("’", "'").split())
    if re.search(r"\byes or no\b", q, re.I):
        return True
    if not q or _ASKS_MORE.search(q):
        return False
    parts = [p for p in re.split(r"(?<=[.!?])\s+", q) if p.strip()]
    asked = [p for p in parts if p.rstrip().endswith("?")]
    if asked:
        return True
    return bool(parts) and bool(_AUXILIARY.match(_ADDRESS.sub("", parts[-1])))


def brief(text: str, question: str = "", most: int = BRIEF_WORDS) -> tuple:
    """(said, unsaid): the answer to a yes or no question, cut to the word and a few words.

    Only when what he asked is a yes or no question (yes_no) and the answer opens with the
    word. Whole when it is that short already. Otherwise its first sentence, if that is short
    enough; otherwise that sentence up to its first clause ("Yes, the overlay is running
    on both machines" out of "... on both machines and the small bar matches"); and when
    no clause fits, the word alone. Anything else comes back whole, with nothing unsaid:
    "No. I didn't touch your accounts." answers "What are you talking about?" and is said whole."""
    text = text.strip()
    m = _VERDICT.match(text)
    if not m or _count(text) <= most or not yes_no(question):
        return text, ""
    parts = _SENTENCE.split(text, 1)
    first, rest = parts[0], (parts[1] if len(parts) > 1 else "")
    if _count(first) <= most:
        return first, rest
    word = _count(m.group(0))
    for c in _CLAUSE.finditer(first, m.end() + 1):
        said = first[:c.start()].rstrip(",;: ")
        if _count(said) > most:
            break
        if _count(said) - word >= 2:
            return said + ".", (_opening(first[c.end():]) + " " + rest).strip()
    verdict = m.group(0).strip()
    return verdict[:1].upper() + verdict[1:] + ".", _opening(text[m.end():])


# What he asked, the answer, and what of it is said aloud.
BRIEF_CASES = [
    ("Does the backup still run?", "Yes, every two hours.", "Yes, every two hours."),
    ("Is that commit still waiting?", "No. The release on Tuesday carried that commit.",
     "No. The release on Tuesday carried that commit."),
    ("Did anyone reply?", "No one replied to the letters yet, so I'm sending the second round tomorrow.",
     "No one replied to the letters yet, so I'm sending the second round tomorrow."),
    ("Is the overlay running?",
     "Yes, the overlay is running on both machines and the small bar now matches the caption design.",
     "Yes, the overlay is running on both machines."),
    ("Did the new server come up last night?",
     "No. The deploy stopped before the restart, so the old server kept running all night.", "No."),
    ("Sunday, are the sites live?", "Yes, they're live. I checked all eight on a phone and every form reached "
     "your inbox.", "Yes, they're live."),
    ("Are the letters out?", "Not yet, the letters are still going out and the last batch lands around nine "
     "tonight.", "Not yet, the letters are still going out."),
    ("Did the deploy work", "No, the deploy failed because the Pi ran out of disk space during the image build.",
     "No, the deploy failed."),
    ("It reached the previews?", "Yes, it reached every one of the thirteen previews that went out on the phone "
     "this morning.", "Yes."),
    ("Where are we on the letters?",
     "The site is live, and the letters go out at seven tomorrow morning with the new previews.",
     "The site is live, and the letters go out at seven tomorrow morning with the new previews."),
    # 2026-10-15 1:16 PM: a yes or no asked for in so many words.
    ("Sunday. Did you not hear me say you told me differently yesterday? Yes or no?",
     "Yes, I heard it, and I set it aside as not said to me, which was wrong.", "Yes, I heard it."),
    # 2026-10-15 1:27 PM: cut to "No." although he asked what it was talking about.
    ("Sunday, what are you talking about? You tried my accounts?",
     "No. I didn't touch your accounts. I read today's send records directly, and that's where the "
     "twenty-three came from.",
     "No. I didn't touch your accounts. I read today's send records directly, and that's where the "
     "twenty-three came from."),
    ("Sunday, how did you give me an old answer? Explain.",
     "No lookup worked, so I gave you the desk's answer from last Thursday without checking it.",
     "No lookup worked, so I gave you the desk's answer from last Thursday without checking it."),
    ("Send the letter to Alex.", "Yes, it's on its way to him now and should land in a minute or two.",
     "Yes, it's on its way to him now and should land in a minute or two."),
    # An announcement answers no question, so it is never cut.
    ("", "No, the backup didn't run last night, because the disk was full when it started.",
     "No, the backup didn't run last night, because the disk was full when it started."),
]


# Text a person never says: a shell's error line, a stack trace, an error number or class, an
# exit code, a file path. Nothing that holds one is spoken, whichever path it came by.
_MACHINE = re.compile(
    r"\b(?:zsh|bash|sh|fish|ssh|scp|rsync|curl|git|python3?|node|npm|sudo|systemctl|claude):\s*"
    r"(?:[\w.\-]+:\s*)?(?:\d+:|line \d+|[\w ]{0,40}(?:not found|denied|refused|no such|error|failed|fatal))|"
    r"\b[\w.\-]+:\d+:|Traceback \(most recent call last\)|\bline \d+, in \w|\[Errno \d+\]|\berrno\b|"
    r"(?-i:\b[A-Z]\w*(?:Error|Exception)\b)|\bno such file or directory\b|\bcommand not found\b|"
    r"\bpermission denied\b|\bconnection refused\b|\bexit (?:code|status) \d+|\bstderr\b|\bstdout\b|"
    r"(?<![\w.])(?:~|\.{1,2})?/(?:[\w.@-]+/)+[\w.@-]*", re.I)


def machine(text: str) -> str:
    """The first stretch of machine text in what would be said, or "" when there is none."""
    m = _MACHINE.search(text or "")
    return m.group(0).strip() if m else ""


# Each line, and whether it holds machine text.
MACHINE_CASES = [
    ("That one failed on me: zsh:cd:1: no such file or directory:", True),
    ("That one failed on me: zsh:cd:1: no such file or directory: /home/sunday/Development/sunday-voice", True),
    ("It stopped with a JSONDecodeError on the second line.", True),
    ("bash: line 1: sqlite3: command not found", True),
    ("Traceback (most recent call last): File relay.py", True),
    ("The script exited with exit code 1.", True),
    ("ssh: connect to host trenton-mac port 22: Connection refused", True),
    ("It's in ~/Development/sunday-voice now.", True),
    ("I couldn't start that one, because its folder isn't on your Mac.", False),
    ("The deploy failed because the Pi ran out of disk space.", False),
    ("Twenty-three previews have gone out today.", False),
    ("The error rate on the site is down to zero.", False),
    ("Mail hello at example.com today.", False),
    ("It's 1:15 now.", False),
]


# The written line, and what the voice is given. Each is checked by `spoken.py check` with this
# year fixed at 2026.
CASES = [
    ("The window is Oct 1 2026 00:00 CDT to Oct 15 10:52 CDT.",
     "The window is October first at midnight to October fifteenth at ten fifty-two."),
    ("We should only send between 7 and 5 p.m. CST.", "We should only send between 7 and five p.m."),
    ("It's 10:34 PM.", "It's ten thirty-four p.m."),
    ("It's 10:05 AM.", "It's ten oh five a.m."),
    ("The build finished at 10:13 with thirty nine previews.", "The build finished at ten thirteen with thirty nine previews."),
    ("It runs at 13:45.", "It runs at one forty-five p.m."),
    ("Meet at 12:00 PM.", "Meet at noon."),
    ("The call is at 9 AM on Friday.", "The call is at nine a.m. on Friday."),
    ("Your $147.57 payout lands Thursday.",
     "Your one hundred forty-seven dollars and fifty-seven cents payout lands Thursday."),
    ("You kept $243.79 net.", "You kept two hundred forty-three dollars and seventy-nine cents net."),
    ("That's $1,800 for the build.", "That's one thousand eight hundred dollars for the build."),
    ("Fees were $0.50.", "Fees were fifty cents."),
    ("Revenue hit $1.5M.", "Revenue hit one point five million dollars."),
    ("The numbers add up: 792.30 − 24.77 = 767.53.", "The numbers add up: 792.30 minus 24.77 equals 767.53."),
    ("It's due Oct 2.", "It's due October second."),
    ("It shipped on Thu, Oct 15.", "It shipped on Thursday, October fifteenth."),
    ("Renewal is on 2026-10-27.", "Renewal is on October twenty-seventh."),
    ("The cert expires 2027-01-03.", "The cert expires January third, twenty twenty-seven."),
    ("It renews on 11/3.", "It renews on November third."),
    ("It started 3/14/2025.", "It started March fourteenth, twenty twenty-five."),
    ("Copied 1,204 files.", "Copied one thousand two hundred four files."),
    ("It answered in 250 ms.", "It answered in 250 milliseconds."),
    ("The disk has 64 GB free.", "The disk has 64 gigabytes free."),
    ("Wait 5 min and try.", "Wait 5 minutes and try."),
    ("About 2-3 days.", "About 2 to 3 days."),
    ("Open 9–5 on weekdays.", "Open 9 to 5 on weekdays."),
    ("Either Mac/PC works.", "Either Mac or PC works."),
    ("Mail hello@example.com today.", "Mail hello at example.com today."),
    ("It's live at https://www.example.com/status now.", "It's live at example.com now."),
    ("The previews (all eight) went out.", "The previews, all eight, went out."),
    ("Fix the copy, e.g. the hero line.", "Fix the copy, for example, the hero line."),
    ("Re-checked. Why: The earlier total counted everything.", "Re-checked. The earlier total counted everything."),
    ("Ranked #1 in town.", "Ranked number 1 in town."),
    ("It's 3x faster.", "It's 3 times faster."),
    ("It's ~40% done.", "It's about 40% done."),
    ("Since Oct. it has grown.", "Since October it has grown."),
    ("In December 2025 it launched.", "In December twenty twenty-five it launched."),
    ("You may want to wait.", "You may want to wait."),
    ("The site is live now.", "The site is live now."),
    ("Done. Both resumes are in Documents.", "Done. Both resumes are in Documents."),
    ("(Nothing new remains)", "Nothing new remains."),
    ("1,249 businesses have had two emails.", "One thousand two hundred forty-nine businesses have had two emails."),
    ("$40 a month, billed on the 1st.", "Forty dollars a month, billed on the 1st."),
]


def check() -> int:
    bad = 0
    for written, want in CASES:
        got = form(written, 2026)
        if got != want:
            bad += 1
            print(f"FAIL  {written!r}\n      got  {got!r}\n      want {want!r}")
    for asked, written, want in BRIEF_CASES:
        got = brief(written, asked)[0]
        if got != want:
            bad += 1
            print(f"FAIL  brief {written!r} for {asked!r}\n      got  {got!r}\n      want {want!r}")
    for line, want in MACHINE_CASES:
        got = machine(line)
        if bool(got) != want:
            bad += 1
            print(f"FAIL  machine {line!r}: got {got!r}, want {'machine text' if want else 'none'}")
    total = len(CASES) + len(BRIEF_CASES) + len(MACHINE_CASES)
    print(f"{total - bad}/{total} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(check())
    if len(sys.argv) > 3 and sys.argv[1] == "brief":
        said, unsaid = brief(" ".join(sys.argv[3:]), sys.argv[2])
        print(f"said:   {said}\nunsaid: {unsaid}")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "machine":
        print(machine(" ".join(sys.argv[2:])) or "(none)")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "say":
        print(form(" ".join(sys.argv[2:])))
        sys.exit(0)
    print(__doc__)
