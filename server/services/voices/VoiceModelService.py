"""The local speech models: what was heard as text, and text as speech."""

import threading
import numpy as np
import sherpa_onnx
import soxr
from services.utterances import NonspeechService as nonspeech
from services.speakers import SpeakerIDService as speaker_id
from services.modes import TalkModeService as talk
from utils.environments.EnvironmentUtility import env_flag, env_float
from constants.voices.VoiceConfig import (
    DATA, END_SILENCE, KOKORO, log, MAX_UTTERANCE, MODELS, OUT_RATE, RATE, TTS_THREADS, VAD_THRESHOLD, VOICE,
    VOICE_SID, VOICE_SPEED)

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
