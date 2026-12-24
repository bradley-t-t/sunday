"""How an answer is cut into what is said: the spoken rules, the pieces and the pauses between them."""

import re
from constants.voices.VoiceConfig import TTS_CLAUSES
from utils.environments.EnvironmentUtility import env_float

SENTENCE_END = re.compile(r"[.!?;:](?:[\"')\]]*)\s+")


def take_speakable(buf: str, first: bool) -> tuple[str, str]:
    """Split off text that is safe to speak now. The first chunk goes out at the
    earliest clause, because time to first audio is the latency people hear."""
    buf = re.sub(r"([.!?])(?=[A-Z])", r"\1 ", buf)
    m = SENTENCE_END.search(buf)
    if m and (first or m.end() >= 30):
        return buf[: m.end()], buf[m.end():]
    if first and len(buf) > 50:
        cut = buf.rfind(", ")
        if cut > 15:
            return buf[: cut + 2], buf[cut + 2:]
    return "", buf


ACK_OPENER = re.compile(
    r"^\s*(?:got it|understood|will do|sure(?: thing)?|okay|ok|alright|all right|no problem|of course|"
    r"absolutely|great|perfect|on it|sounds good|you bet)\b[\s,.!:;\u2014-]*", re.I)
NARRATION = re.compile(
    r"^\s*(?:let me|let's|i'll (?:now |just |go |quickly )?(?:check|look|search|try|update|find|pull|run|grab|"
    r"see|ask|start|get|open|dig|read|fix|retry|verify|confirm)|i'm (?:going to|gonna|now |just )?(?:check|look|"
    r"search|updat|tr[yi]|pull|run|fetch|grab|ask|start|dig|read|fix|verif|confirm)\w*|now,? (?:i'll|let me|i'm|"
    r"\w+ing)|first,? (?:i'll|let me)|next,? (?:i'll|let me)|(?:checking|looking|searching|updating|retrying|"
    r"trying|pulling|running|fetching|grabbing|asking|starting|digging|reading|fixing|verifying|confirming)\b)", re.I)
STARTED_CHAT = re.compile(
    r"[^.!?]*\bI(?:'ve| have| just)? (?:started|opened|kicked off|spun up|created|launched|begun|set up) "
    r"(?:a |an |up a )?(?:new |fresh |separate )?(?:chat|session|conversation|thread)\b[^.!?]*[.!?]?", re.I)
SESSION_LINE = "I'm on it, and I'll let you know."
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


# Written to be read, never said: a canvas block or fenced code, whether or not its end made it.
WRITTEN = re.compile(r"<canvas\b.*?(?:</canvas\s*>|\Z)|(```|~~~).*?(?:\1|\Z)|</canvas\s*>", re.S | re.I)


def sayable(text: str) -> str:
    """The text without its canvas blocks and fenced code. Cut from the whole of it, before it is split
    into sentences: a line inside a block can't be told from speech on its own."""
    return WRITTEN.sub("\n", text).strip()


def voice_rules(text: str, first: bool) -> str:
    """The spoken rules, enforced in code rather than trusted to the prompt: no opening "okay", no
    narration, and nothing that only makes sense written down."""
    text = sayable(text)
    # SKIP is a word for the code, never for the listener: on its own it means say nothing.
    text = re.sub(r"(?:^|(?<=[.!?\s]))\W*\bSKIP\b\W*(?=\s|$)", " ", text).strip()
    if not text:
        return ""
    text = re.sub(r"https?://(?:www\.)?([^/\s]+)\S*|www\.([^/\s]+)\S*",
                  lambda m: (m.group(1) or m.group(2)).rstrip(".,"), text)             # a link becomes its site
    text = re.sub(r"(?<![\w.])(?:~|\.{1,2})?/(?:[\w.@-]+/)*[\w.@-]+|`[^`]*`", "\x00", text)  # paths, code
    text = re.sub(r"^\s*(?:[-*+\u2022]|\d+[.)])\s+(.*?)[.!?]?\s*$", r"\1.", text, flags=re.M)  # list -> sentences
    text = re.sub(r"\*\*|__|##+", "", text)
    text = EMOJI.sub("", text)
    text = re.sub(r"([.!?])(?=[A-Z])", r"\1 ", text)                              # "there.Now" -> "there. Now"
    text = STARTED_CHAT.sub(" " + SESSION_LINE + " ", text)
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        if first and not kept:
            while True:
                stripped = ACK_OPENER.sub("", sentence, count=1)
                if stripped == sentence:
                    break
                sentence = stripped[:1].upper() + stripped[1:]
        if "\x00" in sentence:
            # A path or code fragment can't be said; keep the sentence only if it stands without it.
            rest = re.sub(r"\s*\x00\s*", " ", sentence)
            if len(re.findall(r"[A-Za-z']+", rest)) < 7 or re.search(r"\b(?:in|at|to|for|and|from|see|run)\s*[.!?,]", rest):
                continue
            sentence = rest
        sentence = re.sub(r"\s+([.!?,])", r"\1", sentence)
        if not sentence.strip() or NARRATION.match(sentence):
            continue
        if sentence.strip() == SESSION_LINE and SESSION_LINE in " ".join(kept):
            continue
        kept.append(sentence)
    return speakable(" ".join(kept))


def speakable(text: str) -> str:
    text = re.sub(r"[*_#`>|]+", "", text)
    text = re.sub(r"\[[^\]]*\]\([^)]*\)", "", text)
    return " ".join(text.split())


# Pauses in seconds at a comma, a colon or dash, and between sentences. A clip already ends on some
# silence, so that is measured and only the rest is added.
PAUSE_COMMA = env_float("VOICE_PAUSE_COMMA", 0.2)
PAUSE_CLAUSE = env_float("VOICE_PAUSE_CLAUSE", 0.3)
PAUSE_SENTENCE = env_float("VOICE_PAUSE_SENTENCE", 0.45)


def pause_between(piece: str, following: str) -> float:
    """The pause between two pieces of one sentence."""
    if re.match(r"[-\u2013\u2014]", following.lstrip()) or piece.rstrip().endswith((";", ":", "\u2026", "...")):
        return PAUSE_CLAUSE
    return PAUSE_COMMA


def clauses(text: str) -> list[str]:
    """Split a sentence at commas, semicolons, colons and dashes into pieces of at
    least three words, so a slow voice can start on the first one sooner."""
    if not TTS_CLAUSES:
        return [text]
    pieces = [p for p in re.split(r"(?<=[,;:])\s+|\s+(?=[-–—]\s)", text) if p.strip()]
    out: list[str] = []
    for p in pieces:
        if out and (len(out[-1].split()) < 3 or len(p.split()) < 3):
            out[-1] += " " + p
        else:
            out.append(p)
    return out or [text]
