#!/usr/bin/env python3
"""Whether he has finished talking, decided a moment after he stops.

A listen used to end only after 1.8 s of silence, because anything shorter cut him off while he
paused to think ("set a timer for... twenty minutes"). That wait comes before transcription, so
every answer started at least 1.8 s after his last word. This module lets the listen end sooner
when he plainly has finished, and keeps the 1.8 s wait for when he may not have.

It is asked again as the silence grows. Under 0.5 s it never ends the turn; at 1.8 s it always
does (the old behavior, kept as the ceiling). In between, the turn ends only when two things
agree:

  - the words read finished: the recognizer's punctuated transcript ends in ? . or ! and its
    last word is not one a sentence goes on from (and, but, the, to, of, my, um, if, that...),
    it is not his name alone ("Sunday."), and it does not close on a short new start
    ("Turn off the lights. And.");
  - he sounds finished: Smart Turn v3 (Pipecat's open end-of-turn model, a Whisper Tiny encoder
    with a classifier, 8 MB int8 ONNX) hears the falling, closing shape of a finished sentence
    in the last 8 s of audio, with probability at or above the threshold.

The words catch what the voice hides (a thought cut off at a natural-sounding pitch), and the
voice catches what the words hide (Parakeet puts a period on audio cut mid-sentence). Without
onnxruntime or the model file it decides on the words alone, and says so in "why".

The model's front end is the Whisper log-mel spectrogram, written here in numpy so nothing
needs torch or transformers: 80 mel bins, 25 ms Hann windows every 10 ms, over exactly 8 s
with zeros in front of shorter audio, the waveform first scaled to zero mean and unit variance.

    python3 turn_end.py fetch <models_dir>    # download the model into <models_dir>/smart-turn/
    python3 turn_end.py selftest [models_dir] # the rules, decide(), and the model if it is there
"""

import hashlib
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

RATE = 16000

# The most it ever waits, and the least: today's END_SILENCE, and the pause under which nobody
# can tell a breath from an ending.
CEILING_S = 1.8
EARLIEST_S = 0.5
# Smart Turn's own cut-off is 0.5. Here a word check has to agree as well, so the model only has
# to rule out the pauses the words cannot see.
THRESHOLD = 0.5
# Smart Turn runs in Pipecat 200 ms after the voice detector hears silence and was trained on
# clips that end about that long after the last word. However long he has been quiet, the model
# is shown only that much of the silence, so a longer wait does not look like a different clip.
KEEP_SILENCE_S = 0.2

MODEL_NAME = "smart-turn-v3.2-cpu.onnx"
# The repository's commit of 2026-01-07, so the file under this URL never changes underneath
# the hash.
MODEL_URL = ("https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/"
             "f766f81d3cfdf7737ac64aad813d91bbfd56bf93/" + MODEL_NAME)
MODEL_SHA256 = "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f"   # 8,679,182 bytes


def model_path(models_dir) -> Path:
    return Path(models_dir) / "smart-turn" / MODEL_NAME


# ---------------------------------------------------------------- the words

# Words a sentence goes on from. Parakeet closes audio cut mid-thought with a period as readily
# as a finished one ("Remind me to." for "remind me to... call Mom"), so the last word is the
# tell. Treating a real ending as unfinished only costs the wait up to the ceiling; the reverse
# cuts him off, so the lists lean long.
CONJUNCTIONS = {
    "and", "but", "or", "nor", "so", "because", "cause", "cuz", "coz", "although", "whereas",
    "unless", "until", "till", "til", "whether", "if", "than", "as", "while", "whilst", "plus",
    "minus", "versus", "vs",
}
PREPOSITIONS = {
    "to", "of", "for", "with", "from", "about", "into", "onto", "at", "by", "in", "on", "under",
    "after", "before", "between", "through", "without", "within", "near", "against", "during",
    "toward", "towards", "upon", "via", "per", "like", "across", "behind", "beside", "besides",
    "beyond", "despite", "except", "throughout", "underneath", "unlike", "among", "amongst",
    "regarding", "including",
}
ARTICLES = {"a", "an", "the"}
POSSESSIVES = {"my", "your", "our", "their", "its", "his", "whose", "every"}
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "ah", "ahh", "hmm", "hm", "mm", "mmm", "eh"}
RELATIVES = {"that", "which", "who", "whom"}
# A pronoun and its verb are never the end ("I'm.", "It's.", "Let's.").
CONTRACTIONS = {
    "i'm", "i'd", "i'll", "i've", "you're", "you'd", "you'll", "you've", "we're", "we'd", "we'll",
    "we've", "they're", "they'd", "they'll", "they've", "he's", "he'd", "he'll", "she's", "she'd",
    "she'll", "it's", "it'll", "it'd", "that's", "there's", "here's", "what's", "where's", "who's",
    "how's", "let's", "gonna", "wanna", "gotta", "kinda", "sorta", "lemme",
}
OTHER = {"just", "also", "very", "then"}
CONTINUES = CONJUNCTIONS | PREPOSITIONS | ARTICLES | POSSESSIVES | FILLERS | RELATIVES | CONTRACTIONS | OTHER

PRONOUNS = {
    "it", "that", "this", "them", "you", "me", "him", "her", "us", "we", "they", "i", "these",
    "those", "one", "ones", "everything", "something", "anything", "nothing", "everyone",
    "someone", "anyone", "all",
}
WH = {"what", "who", "whom", "where", "which", "how", "why", "when", "whose"}
# A subject with no verb after it, unless it is the question itself ("Did he?").
SUBJECTS = {"i", "he", "she", "we", "they"}

# "Is that so?", "I think so." and "an hour or so." end on "so" and are over.
SO_ENDS = {"think", "hope", "guess", "believe", "suppose", "said", "say", "says", "told", "do",
           "not", "is", "if", "even", "or", "more", "just", "why", "really", "seems", "seem",
           "imagine", "expect", "reckon", "that"}
# "That" ends a sentence as the thing itself: "what's that?", "stop that.", "look at that."
# After "think", "know", "said" it is more often the start of a clause, so those wait.
THAT_ENDS = {"what's", "what", "whats", "who's", "how's", "why's", "is", "was", "isn't", "wasn't",
             "like", "do", "did", "does", "done", "try", "stop", "undo", "cancel", "repeat", "hear",
             "heard", "love", "hate", "fix", "change", "delete", "remove", "forget", "remember",
             "play", "skip", "save", "ignore", "all"} | PREPOSITIONS
# Things that are switched on or let in, so "lights on." and "come in." are over while
# "what's the weather in." is not.
ON_IN_ENDS = PRONOUNS | {
    "light", "lights", "lamp", "lamps", "tv", "television", "fan", "fans", "heat", "heater", "ac",
    "music", "radio", "volume", "sound", "alarm", "alarms", "timer", "wifi", "computer", "pc",
    "monitor", "screen", "come", "hold", "go", "carry", "move", "log", "logged", "sign", "signed",
    "check", "checked", "plug", "plugged", "hang", "kick", "kicked", "tuned", "back",
}
# "The thing is." is the start of what he means.
IS_OPENERS = {"thing", "question", "problem", "point", "issue", "reason", "idea", "plan", "truth",
              "deal", "answer", "catch", "fact", "goal", "worry", "concern", "difference", "trick",
              "hope", "thought", "part"}
# A sentence of nothing but these is him starting, not stopping.
OPENERS = {"well", "look", "listen", "see", "actually", "basically", "honestly", "anyway",
           "anyways", "also", "okay", "ok", "alright", "so", "and", "now"} | FILLERS
# A one-word sentence after another one, or a two-word one that opens on a word a sentence goes
# on from, is usually the start of the next thought ("What time is it? For ten."), except these.
STANDALONE = {
    "please", "thanks", "thank you", "thank you sunday", "thanks sunday", "okay", "ok", "okay thanks",
    "yes", "yeah", "yep", "yes please", "no", "nope", "no thanks", "now", "right now", "right",
    "again", "too", "tomorrow", "today", "tonight", "quickly", "cool", "great", "perfect", "awesome",
    "nice", "sure", "never mind", "go ahead", "do it", "stop", "cancel", "nothing", "anything",
    "why", "what", "really", "seriously", "wait", "hello", "good", "fine", "done", "both",
    "neither", "either", "none", "all of them", "that's it", "that's all",
}
# The wake word as the recognizer writes it (as in nonspeech.py).
NAME = re.compile(r"^(?:sunday|sundays|sunday's|sundae|sundaes|someday|sonday|sundy)$")
GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo", "oh", "so", "and", "well", "alright",
             "excuse", "me", "good", "morning", "afternoon", "evening", "there", "um", "uh"} | FILLERS
# A sentence of only these ("Huh?", "Uh-huh.", "Okay.") is a reaction before what he says, not a
# sentence the next one could be a fragment of.
INTERJECTIONS = GREETINGS | {"huh", "uh-huh", "mm-hmm", "mhm", "yeah", "yes", "no", "nope", "wait",
                             "hmm", "right", "sorry", "please", "thanks"}

_WORD = re.compile(r"[a-z0-9]+(?:['-][a-z0-9]+)*")
_CLOSED = re.compile(r"[.?!][\"')\]]*$")
_TRAILING_OFF = re.compile(r"(?:\.\.\.|…)[\"')\]]*$")
# A sentence ends at . ? ! followed by a space or the end, so "3.5" and "a.m." stay whole;
# titles are not sentence ends.
_SENTENCE = re.compile(r"(?<!\bmr)(?<!\bmrs)(?<!\bms)(?<!\bdr)(?<!\bst)(?<!\bvs)(?<!\bjr)(?<!\bsr)[.?!]+[\"')\]]*(?=\s|$)")


def _words(s: str) -> list:
    return _WORD.findall(s.lower().replace("’", "'"))


def _sentences(text: str) -> list:
    out, start = [], 0
    low = text.lower()
    for m in _SENTENCE.finditer(low):
        out.append(text[start:m.end()].strip())
        start = m.end()
    rest = text[start:].strip()
    if rest:
        out.append(rest)
    return [s for s in out if _words(s)]


def _name_only(words: list) -> bool:
    return any(NAME.match(w) for w in words) and all(NAME.match(w) or w in GREETINGS for w in words)


def _last_word_ends(words: list, question: bool) -> tuple:
    """(whether the sentence can end on its last word, why). `words` is the last sentence."""
    last = words[-1]
    prev = words[-2] if len(words) > 1 else ""
    wh = any(w.split("'")[0] in WH for w in words)       # "what's" counts as "what"
    if last not in CONTINUES and last not in SUBJECTS and last not in {"is", "was", "are"}:
        return True, ""
    if last in {"is", "was", "are"}:
        return (prev not in IS_OPENERS, f'"{prev} {last}" is the start of what he means')
    if last in SUBJECTS:
        return question, f'"{last}" with nothing after it'     # but "Did he?", "Can I?"
    if last == "so" and prev in SO_ENDS:
        return True, ""
    if last == "that" and (prev in THAT_ENDS or len(words) == 1):
        return True, ""
    if last in {"who", "whom", "which"} and question:
        return True, ""
    if last == "like" and question and wh:
        return True, ""          # "What's the weather like?"
    if last == "like" and prev in {"you", "you'd"} and any(w in {"if", "whatever", "whenever", "anything", "however"} for w in words):
        return True, ""          # "whatever you like."
    if last in {"on", "in"} and prev in ON_IN_ENDS:
        return True, ""          # "Turn the lights on.", "Come in."
    if last in PREPOSITIONS and question and wh and (
            prev in PRONOUNS or prev in {"what", "who", "where", "made"} or prev.endswith(("ing", "ed"))):
        return True, ""          # "What's that for?", "What are you looking at?"
    if last == "then" and prev not in {"and", "but", "so", "or"}:
        return True, ""          # "Okay then." but "And then."
    kind = ("a conjunction" if last in CONJUNCTIONS else "a preposition" if last in PREPOSITIONS
            else "an article" if last in ARTICLES else "a possessive" if last in POSSESSIVES
            else "a filler" if last in FILLERS else "a pronoun and its verb" if last in CONTRACTIONS
            else "a word a clause starts from" if last in RELATIVES else "a word that leads on")
    return False, f'it ends on "{last}", {kind}'


def explain(text: str) -> tuple:
    """(whether the transcript reads as a finished turn, why), from Parakeet's punctuated text."""
    text = " ".join((text or "").split())
    if not _words(text):
        return False, "no words yet"
    if _TRAILING_OFF.search(text):
        return False, "it trails off (...)"
    if not _CLOSED.search(text):
        return False, f'no closing . ? or ! ("{text[-1]}")'
    sentences = _sentences(text)
    # His name, a hello or a "huh?" leads into what he wants: it is not a sentence of its own.
    while len(sentences) > 1 and (_name_only(_words(sentences[0])) or
                                  all(NAME.match(w) or w in INTERJECTIONS for w in _words(sentences[0]))):
        sentences = sentences[1:]
    last = sentences[-1]
    words = _words(last)
    if _name_only(_words(" ".join(sentences))):
        return False, "only his name so far"
    if all(w in OPENERS for w in words) and " ".join(words) not in STANDALONE - {"now"}:
        return False, f'"{last}" is how he starts, not how he stops'
    ok, why = _last_word_ends(words, last.rstrip("\"')]").endswith("?"))
    if not ok:
        return False, why
    if len(sentences) > 1 and " ".join(words) not in STANDALONE and (
            len(words) == 1 or (len(words) == 2 and words[0] in CONTINUES)):
        return False, f'it closes on a short new start ("{last}")'
    return True, "it reads finished"


def text_complete(text: str) -> bool:
    """Whether Parakeet's punctuated transcript reads as a finished turn."""
    return explain(text)[0]


# ---------------------------------------------------------------- the voice

N_FFT, HOP, N_MELS, SECONDS = 400, 160, 80, 8
N_SAMPLES = SECONDS * RATE


def _mel_filters() -> np.ndarray:
    """The Slaney-style mel filter bank Whisper uses (librosa's default), 201 x 80."""
    def to_mel(f):
        f = np.asarray(f, dtype=np.float64)
        return np.where(f >= 1000.0, 15.0 + np.log(np.maximum(f, 1e-10) / 1000.0) * (27.0 / np.log(6.4)),
                        3.0 * f / 200.0)

    def to_hz(m):
        return np.where(m >= 15.0, 1000.0 * np.exp(np.log(6.4) / 27.0 * (m - 15.0)), 200.0 * m / 3.0)

    fft_hz = np.linspace(0, RATE // 2, N_FFT // 2 + 1)
    edges = to_hz(np.linspace(to_mel(0.0), to_mel(RATE / 2), N_MELS + 2))
    slopes = edges[None, :] - fft_hz[:, None]
    down = -slopes[:, :-2] / np.diff(edges)[:-1]
    up = slopes[:, 2:] / np.diff(edges)[1:]
    bank = np.maximum(0.0, np.minimum(down, up))
    return bank * (2.0 / (edges[2:N_MELS + 2] - edges[:N_MELS]))     # equal area per band


_MEL = _mel_filters()
_WINDOW = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)  # periodic Hann, as torch and transformers


def features(audio: np.ndarray) -> np.ndarray:
    """Smart Turn's input for this audio, (1, 80, 800): Whisper's log-mel spectrogram of the last
    8 s, with zeros in front of anything shorter, exactly as WhisperFeatureExtractor(chunk_length=8)
    makes it with do_normalize=True."""
    x = np.asarray(audio, dtype=np.float64).reshape(-1)[-N_SAMPLES:]
    if len(x) < N_SAMPLES:
        x = np.concatenate([np.zeros(N_SAMPLES - len(x)), x])
    # Over the padded 8 s, zeros included, as the extractor does once the clip is already 8 s.
    x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
    x = np.pad(x, N_FFT // 2, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(x, N_FFT)[::HOP] * _WINDOW
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    mel = np.log10(np.maximum(power @ _MEL, 1e-10)).T[:, :-1]      # Whisper drops the last frame
    mel = np.maximum(mel, mel.max() - 8.0)
    return ((mel + 4.0) / 4.0).astype(np.float32)[None]


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class TurnEnd:
    """Decides, a moment after he stops, whether he has finished. Built once; decide() is safe
    to call from an executor thread."""

    def __init__(self, models_dir=None, path=None, threshold: float = THRESHOLD, threads: int = 1,
                 earliest_s: float = EARLIEST_S, ceiling_s: float = CEILING_S,
                 keep_silence_s: float = KEEP_SILENCE_S):
        self.threshold, self.earliest_s, self.ceiling_s = threshold, earliest_s, ceiling_s
        self.keep_silence_s = keep_silence_s
        self.session, self.load_ms = None, 0
        self._cache = {}
        self._cache_lock = threading.Lock()
        self.path = Path(path) if path else model_path(models_dir) if models_dir else None
        self.model_why = self._load(threads)

    def _load(self, threads: int) -> str:
        if self.path is None:
            return "no model asked for"
        if not self.path.exists():
            return f"no model file at {self.path} (python3 turn_end.py fetch <models_dir>)"
        try:
            import onnxruntime as ort
        except Exception as e:
            return f"onnxruntime is not installed ({type(e).__name__})"
        t0 = time.perf_counter()
        if self.path.name == MODEL_NAME and sha256(self.path) != MODEL_SHA256:
            return f"{self.path} is not the file that was pinned (sha256 differs)"
        try:
            so = ort.SessionOptions()
            # One thread: the recognizer runs beside it on the other cores. On the Pi 5 one call
            # takes about 150 ms on one thread and still about 135 ms on two, so more buy little.
            so.intra_op_num_threads = threads
            so.inter_op_num_threads = 1
            so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            so.log_severity_level = 3
            session = ort.InferenceSession(str(self.path), sess_options=so, providers=["CPUExecutionProvider"])
            self.input = session.get_inputs()[0].name
            # The first run sets up buffers and is several times slower; take it now, not on him.
            session.run(None, {self.input: features(np.zeros(RATE, dtype=np.float32))})
        except Exception as e:
            return f"the model did not load ({type(e).__name__}: {e})"
        self.session = session
        self.load_ms = int((time.perf_counter() - t0) * 1000)
        return ""

    @property
    def has_model(self) -> bool:
        return self.session is not None

    def probability(self, audio: np.ndarray, silence_s: float = 0.0) -> float:
        """Smart Turn's probability that the turn is over, `silence_s` being the silence at the end
        of `audio`. Of that silence it is shown only keep_silence_s, the way it was trained, so the
        answer is the same at any silence past that: asked as soon as he has been quiet 0.2 s,
        beside the transcription, it is ready (and remembered) by the time decide() wants it."""
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        cut = int(round(max(0.0, silence_s - self.keep_silence_s) * RATE))
        if 0 < cut < len(audio):
            audio = audio[:-cut]
        # The same clip twice: its length and its last half second identify it.
        key = (len(audio), hashlib.blake2b(audio[-RATE // 2:].tobytes(), digest_size=16).digest())
        with self._cache_lock:
            if key in self._cache:
                return self._cache[key]
        p = float(self.session.run(None, {self.input: features(audio)})[0].reshape(-1)[0])
        with self._cache_lock:
            if len(self._cache) >= 8:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = p
        return p

    def text_complete(self, text: str) -> bool:
        return text_complete(text)

    def decide(self, audio: np.ndarray, text: str, silence_s: float, quiet_s: float | None = None) -> dict:
        """Whether the turn is over. `audio` is the utterance so far at 16 kHz, its trailing silence
        included; `text` is Parakeet's transcript of it; `silence_s` is how long he has been quiet.
        `quiet_s` is how much of that silence is at the end of `audio`, when the audio was taken
        earlier than now (a snapshot from the start of the pause); it defaults to silence_s.
        Returns {"done", "p" (the model's probability, or None when it was not asked), "why", "ms"}."""
        t0 = time.perf_counter()
        quiet_s = silence_s if quiet_s is None else quiet_s

        def verdict(done, p, why):
            return {"done": bool(done), "p": None if p is None else round(p, 3), "why": why,
                    "ms": int(round((time.perf_counter() - t0) * 1000))}

        if silence_s >= self.ceiling_s:
            return verdict(True, None, f"{silence_s:.1f} s of silence, the longest it waits")
        if silence_s < self.earliest_s:
            return verdict(False, None, f"{silence_s:.1f} s of silence, too soon to tell")
        ok, why = explain(text)
        if not ok:
            # The model is not asked: it could only agree to wait, and the cores are better
            # spent on the recognizer while he may be about to go on.
            return verdict(False, None, f"the words read unfinished: {why}")
        if self.session is None:
            return verdict(True, None, f"the words read finished; no audio model ({self.model_why}), so the words alone")
        try:
            p = self.probability(audio, quiet_s)
        except Exception as e:
            return verdict(True, None, f"the words read finished; the audio model failed "
                                       f"({type(e).__name__}: {e}), so the words alone")
        if p >= self.threshold:
            return verdict(True, p, f"the words read finished and he sounds finished (p {p:.2f})")
        return verdict(False, p, f"the words read finished but he sounds mid-thought (p {p:.2f} under {self.threshold:.2f})")


# ---------------------------------------------------------------- fetch

def fetch(models_dir) -> int:
    """Download the model into <models_dir>/smart-turn/ unless it is already there, and check it
    against the pinned hash. Exit status 0 when the right file is in place."""
    dest = model_path(models_dir)
    if dest.exists():
        if sha256(dest) == MODEL_SHA256:
            print(f"{dest}: already there, sha256 matches")
            return 0
        print(f"{dest}: sha256 differs from the pinned file; downloading it again")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "turn-end-fetch/1"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            while True:
                block = r.read(1 << 20)
                if not block:
                    break
                f.write(block)
        got = sha256(part)
        if got != MODEL_SHA256:
            part.unlink()
            print(f"downloaded {MODEL_URL} but its sha256 is {got}, not {MODEL_SHA256}: not kept")
            return 1
        os.replace(part, dest)      # whole or not at all: a half file never sits under the real name
    except Exception as e:
        if part.exists():
            part.unlink()
        print(f"could not download {MODEL_URL}: {type(e).__name__}: {e}")
        return 1
    print(f"{dest}: downloaded {dest.stat().st_size} bytes, sha256 matches")
    return 0


# ---------------------------------------------------------------- selftest

# (transcript, reads finished). Parakeet's own punctuation and capitals; the first block is his
# own requests from the speech log of 2026-11-12, as they were transcribed once he had stopped.
TEXT_CASES = [
    ("Sunday. What time is it?", True),
    ("Sunday, what's the square root of five hundred?", True),
    ("Sunday Sunday, what time is it?", True),
    ("What's up?", True),
    ("Really?", True),
    ("Shut up.", True),
    ("Wait.", True),
    ("Huh? No, I didn't.", True),
    ("Uh-huh. Nice booty.", True),
    ("Sunday. Stop talking.", True),
    ("I'm standing. Any news on the phone? Nothing.", True),
    ("Wait, wait, Er, how? How do I start?", True),
    ("How will you eat dominoes and not the good pizza? What do you want from dominoes?", True),
    ("Sunday, I don't think you answered me.", True),
    ("Turn off the lights.", True),
    ("Turn the lights on.", True),
    ("Turn it off.", True),
    ("Turn the volume up.", True),
    ("Set a timer for ten minutes.", True),
    ("Set a timer for 10 minutes.", True),
    ("Set an alarm for 7 a.m.", True),
    ("What's the weather like?", True),
    ("What's the weather tomorrow?", True),
    ("Call Mr. Smith.", True),
    ("It's 3.5 degrees out.", True),
    ("Stop.", True),
    ("Thanks.", True),
    ("Thank you, Sunday.", True),
    ("Turn off the lights, please.", True),
    ("Turn off the lights. Thanks.", True),
    ("Yes.", True),
    ("No.", True),
    ("Okay.", True),
    ("Okay then.", True),
    ("So yeah.", True),
    ("Never mind.", True),
    ("What's that?", True),
    ("Look at that.", True),
    ("Stop that.", True),
    ("I think so.", True),
    ("Is that so?", True),
    ("Give it an hour or so.", True),
    ("What's it for?", True),
    ("What are you looking at?", True),
    ("Who is it from?", True),
    ("Come in.", True),
    ("Hold on.", True),
    ("Can I?", True),
    ("Tell her.", True),
    ("What do you mean?", True),
    ("Play some music.", True),
    ("Remind me to call Mom at five.", True),
    ("What's on the calendar today?", True),
    ("Lock the front door!", True),
    # Not finished.
    ("", False),
    ("Sunday.", False),
    ("Sunday?", False),
    ("Hey, Sunday.", False),
    ("Okay Sunday, um.", False),
    ("Sunday. Sunday.", False),
    ("Set a timer for.", False),
    ("Remind me to.", False),
    ("Turn off the.", False),
    ("Turn on.", False),
    ("What's the weather in.", False),
    ("What's the weather in?", False),
    ("What's the capital of?", False),
    ("How about?", False),
    ("Turn off the lights and.", False),
    ("Can you play my.", False),
    ("I need to call, um.", False),
    ("What time is it? And.", False),
    ("Turn off the lights. Actually.", False),
    ("What time is it? Also.", False),
    ("Set a timer. For ten.", False),
    ("Does that make any sense to you? He says he.", False),
    ("Turn off the lights. Kitchen.", False),
    ("Did he?", True),
    ("Within a month, let's say. Two weeks.", True),
    ("I am the one. Alright, then.", True),
    ("So.", False),
    ("Well.", False),
    ("Uh.", False),
    ("I was wondering if.", False),
    ("The thing is.", False),
    ("I think that.", False),
    ("Play the one which.", False),
    ("Turn off the lights because.", False),
    ("I'm.", False),
    ("Let's.", False),
    ("And then.", False),
    ("Tell me about.", False),
    ("Add milk, eggs and.", False),
    ("Turn off the lights", False),
    ("Set a timer for ten minutes,", False),
    ("Remind me to call...", False),
    ("Sunday. I don't think", False),
    ("A month ago, Gus was trying", False),
]

# Whisper's features for a fixed test sound, from transformers 5.22.2's WhisperFeatureExtractor
# (chunk_length=8, do_normalize=True): (mean, std) and (mel bin, frame, value).
GOLDEN_STATS = (-0.104757, 0.306153)
GOLDEN_POINTS = [(8, 520, 0.39812), (14, 560, 0.01949), (25, 600, 1.44322), (33, 640, -0.13218),
                 (41, 680, -0.17837), (25, 745, 1.4433), (3, 799, -0.15876)]


def _test_sound() -> np.ndarray:
    """A 300 Hz to 3 kHz sweep with a 1 kHz tone over it, 2.5 s, then 0.5 s of a faint hum."""
    t = np.arange(int(2.5 * RATE)) / RATE
    x = 0.3 * np.sin(2 * np.pi * (300 * t + (2700 / 5.0) * t ** 2)) + 0.1 * np.sin(2 * np.pi * 1000 * t)
    return np.concatenate([x, 0.001 * np.sin(2 * np.pi * 50 * np.arange(RATE // 2) / RATE)]).astype(np.float32)


def _clip(name: str):
    path = Path(__file__).resolve().parent / "fixtures" / name
    if not path.exists():
        return None
    import wave
    with wave.open(str(path)) as w:
        if w.getframerate() != RATE or w.getsampwidth() != 2:
            return None
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, w.getnchannels())
    return pcm.mean(axis=1).astype(np.float32) / 32768


def selftest(models_dir=None) -> int:
    failed = []

    def check(ok, what):
        if not ok:
            failed.append(what)
            print("FAIL", what)

    for text, want in TEXT_CASES:
        got, why = explain(text)
        check(got == want and text_complete(text) == want, f"words {text!r}: {got} ({why}), want {want}")
    print(f"words: {len(TEXT_CASES)} cases, {sum(w for _, w in TEXT_CASES)} finished and "
          f"{sum(not w for _, w in TEXT_CASES)} not")

    f = features(_test_sound())
    check(f.shape == (1, 80, 800) and f.dtype == np.float32, f"features shape {f.shape} {f.dtype}")
    check(abs(float(f.mean()) - GOLDEN_STATS[0]) < 1e-4 and abs(float(f.std()) - GOLDEN_STATS[1]) < 1e-4,
          f"features mean/std {f.mean():.6f}/{f.std():.6f}, want {GOLDEN_STATS}")
    worst = max(abs(float(f[0, i, j]) - v) for i, j, v in GOLDEN_POINTS)
    check(worst < 1e-3, f"features differ from Whisper's by {worst:.2e}")
    long = features(np.tile(_test_sound(), 4))            # 12 s: only the last 8 s count
    check(long.shape == (1, 80, 800), "features of 12 s")
    print("features: Whisper's log-mel to within", f"{worst:.1e}")

    # The rules alone: no model asked for.
    words = TurnEnd()
    done_text, open_text = "Set a timer for ten minutes.", "Set a timer for."
    quiet = np.zeros(RATE * 2, dtype=np.float32)
    for s, text, want in [(0.3, done_text, False), (0.3, open_text, False), (0.5, done_text, True),
                          (0.5, open_text, False), (1.0, done_text, True), (1.0, open_text, False),
                          (1.8, done_text, True), (1.8, open_text, True), (1.8, "", True), (2.5, open_text, True)]:
        v = words.decide(quiet, text, s)
        check(v["done"] == want and v["p"] is None and isinstance(v["ms"], int) and v["why"],
              f"words alone at {s} s, {text!r}: {v}, want done={want}")
    v = words.decide(quiet, done_text, 0.5)
    check("words alone" in v["why"], f"words alone should say so: {v['why']!r}")
    missing = TurnEnd(path="/nonexistent/smart-turn.onnx")
    v = missing.decide(quiet, done_text, 0.6)
    check(not missing.has_model and v["done"] and "no model file" in v["why"], f"a missing model file: {v}")
    print("decide(), words alone: 0.3 / 0.5 / 1.0 / 1.8 s as expected")

    # The model, where its file is.
    path = model_path(models_dir if models_dir else Path(__file__).resolve().parent / "models")
    if not path.exists():
        print(f"model: skipped, no file at {path}")
    else:
        try:
            import onnxruntime  # noqa: F401
            have_ort = True
        except Exception:
            have_ort = False
        if not have_ort:
            te = TurnEnd(path=path)
            v = te.decide(quiet, done_text, 0.6)
            check(v["done"] and "onnxruntime" in v["why"], f"without onnxruntime: {v}")
            print("model: skipped, onnxruntime is not installed; the words decide alone, as they should")
        else:
            te = TurnEnd(path=path)
            check(te.has_model, f"the model did not load: {te.model_why}")
            # His own voice from the Mac's microphone (fixtures/): "Sunday. What time is it?" whole,
            # its speech ending 6.12 s in, and "Sunday. You're activating" cut off 2.62 s in, before
            # "if I cough", with the room's own sound after it.
            whole = _clip("mac-wakes/yeah-sunday-what-time.wav")
            cut_src = _clip("nonspeech/wake-222704-mac.wav")
            if te.has_model and whole is not None and cut_src is not None:
                room = cut_src[int(0.05 * RATE):int(0.45 * RATE)]
                for s in (0.3, 0.5, 1.0, 1.8):
                    done = whole[: int((6.12 + s) * RATE)]
                    cut = np.concatenate([cut_src[: int(2.62 * RATE)], np.resize(room, int(s * RATE))])
                    a = te.decide(done, "Sunday. What time is it?", s)
                    # The words are made to read finished so that only the voice can hold it open.
                    b = te.decide(cut, "Sunday. You're activating.", s)
                    if s < EARLIEST_S:
                        check(not a["done"] and not b["done"] and a["p"] is None, f"model at {s} s: {a} {b}")
                    elif s >= CEILING_S:
                        check(a["done"] and b["done"] and b["p"] is None, f"model at {s} s: {a} {b}")
                    else:
                        check(a["done"] and a["p"] >= te.threshold, f"whole sentence at {s} s: {a}")
                        check(not b["done"] and b["p"] < te.threshold, f"cut sentence at {s} s: {b}")
                        c = te.decide(cut, "Sunday. You're activating", s)
                        check(not c["done"] and c["p"] is None, f"unfinished words skip the model: {c}")
                # Asked early (0.25 s in, beside the transcription), the answer is remembered for 0.5 s.
                end = int(6.12 * RATE)
                te._cache.clear()
                t0 = time.perf_counter()
                p_early = te.probability(whole[: end + RATE // 4], 0.25)
                fresh_ms = (time.perf_counter() - t0) * 1000
                v = te.decide(whole[: end + RATE // 2], "Sunday. What time is it?", 0.5)
                check(v["done"] and v["p"] == round(p_early, 3) and v["ms"] < 20,
                      f"an early probability() is reused by decide(): {p_early:.3f} then {v}")
                # A snapshot taken at the start of the pause, decided once he has been quiet longer:
                # the model sees the same clip, and the clock's silence never trims his last word.
                snap = whole[: end + RATE // 2]
                late = te.decide(snap, "Sunday. What time is it?", 0.9, quiet_s=0.5)
                check(late["done"] and late["p"] == v["p"], f"decide() with quiet_s: {late}, want p {v['p']}")
                p_cut = te.probability(np.concatenate([cut_src[: int(2.62 * RATE)], np.resize(room, RATE // 2)]), 0.5)
                print(f"model: loaded in {te.load_ms} ms; whole p {p_early:.2f}, cut p {p_cut:.2f}; "
                      f"one call {fresh_ms:.0f} ms, decide() after an early call {v['ms']} ms")
            elif te.has_model:
                print("model: loaded, but the fixture clips are missing; inference not checked")

    print("selftest:", "FAILED " + str(len(failed)) if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"] and len(sys.argv) == 3:
        sys.exit(fetch(sys.argv[2]))
    if sys.argv[1:2] == ["selftest"]:
        sys.exit(selftest(sys.argv[2] if len(sys.argv) > 2 else None))
    print(__doc__)
    sys.exit(2)
