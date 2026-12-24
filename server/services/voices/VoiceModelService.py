"""The local speech models, the long-term notes, and how an answer is cut into what is said."""

import re
import threading
import numpy as np
import sherpa_onnx
import soxr
from services.memories import MemoryService as memory
from services.utterances import NonspeechService as nonspeech
from services.speakers import SpeakerIDService as speaker_id
from services.modes import TalkModeService as talk
from utils.environments.EnvironmentUtility import env_flag, env_float
from constants.voices.VoiceConfig import (
    DATA, END_SILENCE, KOKORO, log, MAX_UTTERANCE, MODELS, NOTES_MODEL, OUT_RATE, RATE, TTS_CLAUSES, TTS_THREADS,
    VAD_THRESHOLD, VOICE, VOICE_SID, VOICE_SPEED)

# OptionalPartService has already tried this one and logged it if it is missing: here it is read, or left out.
try:
    from services.utterances import TurnEndService as turn_end
except Exception:
    turn_end = None


def load_asr():
    d = MODELS / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(d / "encoder.int8.onnx"),
        decoder=str(d / "decoder.int8.onnx"),
        joiner=str(d / "joiner.int8.onnx"),
        tokens=str(d / "tokens.txt"),
        model_type="nemo_transducer",
        num_threads=4,
    )


def load_tts():
    d = MODELS / VOICE
    onnx = next(d.glob("*.onnx"))
    if KOKORO:
        model = sherpa_onnx.OfflineTtsModelConfig(
            kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                model=str(onnx), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
                data_dir=str(d / "espeak-ng-data"), lexicon=str(d / "lexicon-us-en.txt"), lang="en-us",
            ),
            num_threads=TTS_THREADS,
        )
    else:
        model = sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=str(onnx), tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")
            ),
            num_threads=TTS_THREADS,
        )
    return sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))


def new_vad(silence: float = END_SILENCE, longest: float = MAX_UTTERANCE):
    cfg = sherpa_onnx.VadModelConfig()
    cfg.silero_vad.model = str(MODELS / "silero_vad.onnx")
    # A lower bar keeps a soft trailing word counted as speech rather than silence.
    cfg.silero_vad.threshold = VAD_THRESHOLD
    cfg.silero_vad.min_silence_duration = silence
    cfg.silero_vad.min_speech_duration = 0.15
    # Past this the detector would split the utterance itself and end the turn early;
    # the mic watchdog owns the time limit instead.
    cfg.silero_vad.max_speech_duration = longest + 30
    cfg.sample_rate = RATE
    return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=longest + 35)


asr = load_asr()
tts = load_tts()
TTS_RATE = tts.sample_rate
# Whether the speaker has finished, read at a short pause (TurnEndService.py). Without it every listen waits
# the full END_SILENCE.
turn_ender = None
if turn_end is not None and env_flag("VOICE_TURN_END", True):
    try:
        turn_ender = turn_end.TurnEnd(MODELS)
    except Exception:
        log.exception("the end-of-turn check could not start; every listen waits the full pause")
voiceprint = speaker_id.SpeakerCheck(DATA / "voiceprint", MODELS / "speaker" / "nemo_en_titanet_small.onnx")


# The recognizer and the voiceprint take the Pi's cores one at a time: side by side, each runs
# about twice as slowly as alone, their threads spinning on the same cores.
HEAVY = threading.Lock()


def level(samples: np.ndarray) -> np.ndarray:
    """The cube sends its mic level as-is: speech brought up to a steady level."""
    samples = samples - samples.mean()
    return samples * min(0.8 / (float(np.abs(samples).max()) or 1.0), 30.0)


keep_heard_warned = False


def keep_heard(samples: np.ndarray):
    global keep_heard_warned
    try:
        import soundfile
        soundfile.write(DATA / "last_heard.wav", samples, RATE)
    except (ImportError, OSError, RuntimeError) as e:
        if not keep_heard_warned:
            keep_heard_warned = True
            log.warning("the last audio heard could not be saved: %s: %s", type(e).__name__, e)
    except Exception:
        log.exception("the last audio heard could not be saved")


def decode(samples: np.ndarray):
    with HEAVY:
        s = asr.create_stream()
        s.accept_waveform(RATE, samples)
        asr.decode_stream(s)
    return s.result


def transcribe(samples: np.ndarray, keep: bool = True) -> str:
    samples = level(samples)
    if keep:
        keep_heard(samples)
    return decode(samples).text.strip()


def transcribe_timed(samples: np.ndarray) -> tuple:
    """(text, [(sentence, start, end)]) with each sentence's place in seconds into the audio,
    so what the open ear heard can be checked against what was playing at that moment."""
    r = decode(level(samples))
    spans, cur, start = [], "", None
    for tok, t in zip(r.tokens, r.timestamps):
        start = t if start is None else start
        cur += tok
        if tok.rstrip().endswith((".", "?", "!")):
            spans.append((" ".join(cur.split()), start, t))
            cur, start = "", None
    if cur.strip():
        spans.append((" ".join(cur.split()), start, r.timestamps[-1] if r.timestamps else 0.0))
    return r.text.strip(), spans


def transcribe_scored(samples: np.ndarray, keep: bool = True) -> tuple:
    """(text, [(word, how sure)]): the transcript and how sure the recognizer was of each word,
    for telling words from a cough it wrote down as one (NonspeechService.py)."""
    if samples is None or not len(samples):
        return "", []
    samples = level(samples)
    if keep:
        keep_heard(samples)
    with HEAVY:
        return nonspeech.recognize(asr, samples)


# Kokoro speaks well under full scale, quiet beside anything else the speaker plays: turned up
# this much, never past TTS_PEAK.
TTS_GAIN = 10 ** (env_float("VOICE_TTS_GAIN_DB", 7) / 20)
TTS_PEAK = 0.94


def synthesize(text: str) -> bytes:
    audio = tts.generate(text, sid=VOICE_SID, speed=VOICE_SPEED)
    pcm = soxr.resample(np.asarray(audio.samples, dtype=np.float32), audio.sample_rate, OUT_RATE)
    peak = float(np.abs(pcm).max()) if len(pcm) else 0.0
    gain = min(TTS_GAIN, TTS_PEAK / peak) if peak > 0 else TTS_GAIN
    return talk.pcm16(pcm * gain)


notes = memory.Notes(DATA / "memory.sqlite3")


async def fold_notes():
    """Fold the turns of a retired session into the long-term notes."""
    await notes.fold(NOTES_MODEL, DATA)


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
QUIET = 10 ** (-50 / 20) * 32768      # under -50 dBFS is silence


def pause_between(piece: str, following: str) -> float:
    """The pause between two pieces of one sentence."""
    if re.match(r"[-\u2013\u2014]", following.lstrip()) or piece.rstrip().endswith((";", ":", "\u2026", "...")):
        return PAUSE_CLAUSE
    return PAUSE_COMMA


def quiet_tail(pcm: bytes, tail: float) -> float:
    """Seconds of silence at the end of a clip so far, given this chunk and the silence before it."""
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    step = OUT_RATE // 100
    n = len(x) // step
    if n:
        level = np.sqrt((x[:n * step].reshape(n, step) ** 2).mean(axis=1))
        loud = np.flatnonzero(level > QUIET)
        if len(loud):
            return (len(x) - (loud[-1] + 1) * step) / OUT_RATE
    return tail + len(x) / OUT_RATE


ENVELOPE_STEP = 0.05                  # seconds of sound each value stands for


def loudness(x: np.ndarray, quiet: float, loud: float) -> float:
    """How loud samples (-1 to 1) are: 0 at `quiet` dBFS or under, 1 at `loud` or over."""
    db = 10 * float(np.log10(np.square(x).mean() + 1e-12))
    return round(min(max((db - quiet) / (loud - quiet), 0.0), 1.0), 3)


def envelope(pcm: bytes) -> list:
    """How loud each ENVELOPE_STEP of speech (OUT_RATE s16le) is, 0 to 1."""
    x = np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
    step = int(OUT_RATE * ENVELOPE_STEP)
    return [loudness(x[i:i + step], -45, -12) for i in range(0, len(x), step)]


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


def go_on(reason: str) -> dict:
    """A barge-in decision made by code: what was being said goes on at full volume."""
    return {"decision": "continue", "reason": reason, "by": "code", "ms": 0}
