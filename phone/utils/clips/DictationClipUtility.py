"""A dictated clip's sound, read from the WAV it came in."""
import io
import wave

CLIP_RATE = 16000


def clip_pcm(body):
    """The samples of a dictated clip. Raises ValueError unless it is 16 kHz mono 16-bit WAV."""
    try:
        with wave.open(io.BytesIO(body)) as w:
            form = (w.getframerate(), w.getnchannels(), w.getsampwidth())
            pcm = w.readframes(w.getnframes())
    except (wave.Error, EOFError, RuntimeError) as e:      # RuntimeError: a chunk's size is wrong
        raise ValueError("not a WAV") from e
    if form != (CLIP_RATE, 1, 2) or not pcm or len(pcm) % 2:
        raise ValueError("not 16 kHz mono 16-bit")
    return pcm
