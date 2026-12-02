#!/usr/bin/env python3
"""Whether what the microphones heard holds any words.

A cough, a throat clear, a click, a sneeze or a dish set down can set the wake word off, and
the follow-up window and the open ear hear them too. The recognizer turns a sound like that
into nothing, a filler ("Uh", "Hmm"), an annotation ("[cough]", "(coughs)"), a phrase it makes
up from noise ("Thank you."), or a short word it is not sure of (a cough as "Yeah." or
"Okay."). None of that is said to Sunday: it never reaches Claude, chimes, lights the ring or
shows on the popup.

The test is deterministic. Lowercase the transcript, take out bracketed and parenthesized
annotations, punctuation and filler sounds, and at least one real word must be left. A lone
sound word ("cough"), a lone function word ("the") and the phrases a recognizer makes up from
noise do not count. Given how sure the recognizer was of each word, at least one real word must
also be one it was sure of, except a stop or a mute, which always counts. Single words that
matter survive: "stop", "yes", "no", "mute", "Sunday" and numbers.
"""

import re
import sys
from pathlib import Path

RATE = 16000
# A word the recognizer was sure of: its least certain piece at a log probability of at least
# this. Real speech sits near 0 to -0.4; words it makes up from a cough sit near -1.4 to -2.1.
SURE = -1.0

FILLER_SOUNDS = {
    "uh", "uhh", "uhm", "um", "umm", "erm", "er", "err", "ah", "ahh", "aah", "eh", "hm", "hmm", "hmmm",
    "mm", "mmm", "mhm", "mmhmm", "mmhm", "hmph", "huh", "oh", "ooh", "ohh", "aw", "ow", "ugh", "ha", "hah",
    "haha", "hahaha", "heh", "pfft", "psst", "shh", "tsk", "achoo", "ahem", "whew", "phew",
}
# Words that only name a sound. With nothing else, the transcript is the sound.
SOUND_WORDS = {
    "cough", "coughs", "coughing", "sneeze", "sneezes", "sneezing", "laugh", "laughs", "laughing",
    "laughter", "sigh", "sighs", "sniff", "sniffs", "sniffing", "throat", "clears", "clearing", "music",
    "noise", "noises", "applause", "silence", "static", "inaudible", "blank", "audio", "background",
    "breath", "breathing", "click", "clicks", "clicking", "clatter", "clattering", "beep", "beeps",
}
# Not a request by itself.
LONE = {"a", "an", "the", "and", "but", "or", "so", "i", "it", "is", "to", "of", "in", "on", "at",
        "for", "with", "that", "this", "like", "well", "just"}
# Whole transcripts a recognizer makes up from noise.
MADE_UP = {
    "you", "thank you", "thank you so much", "thank you very much", "thanks", "thanks a lot",
    "thanks for watching", "thank you for watching", "thanks for listening", "thank you for listening",
    "please subscribe", "subscribe", "like and subscribe", "bye", "bye bye", "see you", "see you next time",
    "the end",
}
# Words that always count, sure or not: a plain stop or mute always acts.
COMMANDS = {"stop", "mute", "unmute", "quiet", "cancel", "pause"}
# The wake word as the recognizer writes it.
SUNDAY_LIKE = re.compile(r"^(?:sunday|sundays|sunday's|sundae|sundaes|someday|sonday|sundy)$")

_ANNOTATION = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|<[^>]*>|\*[^*]*\*")
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def words(text: str) -> list:
    """The words of a transcript: lowercased, with annotations and punctuation gone."""
    return _WORD.findall(_ANNOTATION.sub(" ", (text or "").lower()).replace("’", "'"))


def real_words(text: str) -> list:
    """The words left once filler sounds are out, or [] when none of them is a real word."""
    ws = [w for w in words(text) if w not in FILLER_SOUNDS]
    if not ws or all(w in SOUND_WORDS for w in ws) or all(w in LONE for w in ws):
        return []
    if " ".join(ws) in MADE_UP or " ".join(dict.fromkeys(ws)) in MADE_UP:
        return []
    return ws


def scored_words(tokens, logprobs) -> list:
    """(word, how sure) for each word of a recognizer result: its pieces are joined, and a word
    is as sure as its least certain piece. Punctuation pieces say nothing about the word."""
    out, cur, worst = [], "", None
    for tok, lp in zip(tokens or [], logprobs or []):
        if tok.startswith(" ") and cur:
            out.append((cur, worst))
            cur, worst = "", None
        cur += tok.strip() if not cur else tok
        if re.search(r"[A-Za-z0-9]", tok):
            worst = lp if worst is None else min(worst, lp)
    if cur:
        out.append((cur, worst))
    return [(w, c) for word, c in out for w in words(word) if c is not None]


def junk(text: str, scored: list | None = None) -> str:
    """Why this transcript holds no words said to Sunday, or "" when it does."""
    if not (text or "").strip():
        return "nothing heard"
    ws = words(text)
    if not ws:
        return "only annotations or punctuation"
    real = real_words(text)
    if not real:
        rest = [w for w in ws if w not in FILLER_SOUNDS]
        if not rest:
            return "only filler sounds"
        if all(w in SOUND_WORDS for w in rest):
            return "only the name of a sound"
        if all(w in LONE for w in rest):
            return "no word that asks for anything"
        return "a phrase the recognizer makes up from noise"
    if any(w in COMMANDS for w in real):
        return ""
    if scored:
        keep = set(real)
        if not any(c >= SURE for w, c in scored if w in keep):
            return "no word the recognizer was sure of (" + ", ".join(f"{w} {c:.1f}" for w, c in scored) + ")"
    return ""


def _joined(pairs: list) -> list:
    """(word, how sure) with "some day" and "sun day" made one word, as sure as its less
    certain half: from across a room the recognizer can write "Sunday" as "Some day."."""
    out, i = [], 0
    while i < len(pairs):
        if i + 1 < len(pairs) and pairs[i][0] in ("some", "sun") and pairs[i + 1][0] == "day":
            a, b = pairs[i][1], pairs[i + 1][1]
            out.append((pairs[i][0] + "day", None if a is None else min(a, b)))
            i += 2
        else:
            out.append(pairs[i])
            i += 1
    return out


def opens_with_name(text: str) -> bool:
    """The speaker's words open with Sunday's name, as the recognizer writes it ("Someday, you told me
    differently"): said to Sunday, in a follow-up window or anywhere else."""
    ws = words(text)
    return bool(ws) and bool(SUNDAY_LIKE.match(ws[0]))


def wake_word_heard(text: str, scored: list | None = None) -> bool:
    """The wake word itself is in this audio, and the recognizer was sure of it: a real
    "Sunday", not a cough the wake word took for one."""
    if scored:
        return any(SUNDAY_LIKE.match(w) and c >= SURE for w, c in _joined(scored))
    return any(SUNDAY_LIKE.match(w) for w, _ in _joined([(w, None) for w in words(text)]))


def recognize(asr, samples) -> tuple:
    """(text, scored words) for these samples, levelled the way every transcript here is."""
    import numpy as np
    samples = np.asarray(samples, dtype=np.float32)
    if not len(samples):
        return "", []
    samples = samples - samples.mean()
    samples = samples * min(0.8 / (float(np.abs(samples).max()) or 1.0), 30.0)
    s = asr.create_stream()
    s.accept_waveform(RATE, samples)
    asr.decode_stream(s)
    r = s.result
    return r.text.strip(), scored_words(r.tokens, list(getattr(r, "ys_log_probs", []) or []))


def _read_wav(path: Path):
    import wave
    from services.modes.TalkModeService import pcm_float
    with wave.open(str(path)) as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        return pcm_float(w.readframes(w.getnframes()))


if __name__ == "__main__":
    for line in sys.argv[1:]:
        print(f"{line!r}: {junk(line) or 'kept'}")
