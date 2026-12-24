"""The streaming shortcut's answers, each voiced a piece at a time and kept until its last piece is played."""
import threading
import time
import traceback

from services.answers.PhoneAnswerService import NO_ANSWER, answer_text, remember_answer
from services.voices.PhoneVoiceService import speak
from utils.answers.AnswerPieceUtility import pieces
from utils.cars.CarUtility import log

STREAM_KEEP_S = 600     # how long an unfinished streaming answer is kept for its next pieces
STREAM_RATE = 24000     # the pieces' rate: both voices are made at 24 kHz, so nothing is lost

lock = threading.Lock()
streams: dict = {}      # sid -> the streaming answer: {"cond", "wavs", "count", "sent", "done", "at", "said"}


def stream_start(sid, heard, mark=""):
    """Start answering `heard` for the streaming shortcut, one WAV piece at a time in order."""
    job = {"cond": threading.Condition(), "wavs": [], "sent": 0, "done": False, "at": time.time()}
    with lock:
        for old in [k for k, v in streams.items() if time.time() - v["at"] > STREAM_KEEP_S]:
            streams.pop(old, None)
        streams[sid] = job

    def voice(i, text):
        try:
            wav = speak(text, STREAM_RATE)
        except Exception as e:
            log("stream %s: piece %d not voiced: %s\n%s" % (sid, i, e, traceback.format_exc()))
            wav = b""
        with job["cond"]:
            job["wavs"][i] = wav
            job["cond"].notify_all()

    def work():
        started = time.time()
        try:
            how, said = answer_text(heard)
        except Exception as e:
            log("stream failed: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
            how, said = "failed", NO_ANSWER
        job["said"], job["how"] = said, how
        remember_answer(heard, said, how)
        parts = pieces(said)
        with job["cond"]:
            job["wavs"] = [None] * len(parts)
            job["count"] = len(parts)
        threads = [threading.Thread(target=voice, args=(i, t), daemon=True) for i, t in enumerate(parts)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with job["cond"]:
            job["done"] = True
            job["cond"].notify_all()
        log("stream %r -> %s%s in %.1fs, %d piece(s)"
            % (heard[:80], how, mark, time.time() - started, len(parts)))
    threading.Thread(target=work, daemon=True).start()
    return job


def stream_piece(job, wait):
    """The next unplayed piece's WAV once it is ready, or None when the answer has none left.
    A piece that failed to voice is skipped."""
    end = time.time() + wait
    with job["cond"]:
        while True:
            i = job["sent"]
            count = job.get("count")
            if count is not None and i >= count:
                return None
            if count is not None and i < len(job["wavs"]) and job["wavs"][i] is not None:
                job["sent"] += 1
                if job["wavs"][i]:
                    return job["wavs"][i]
                continue
            left = end - time.time()
            if left <= 0:
                return None
            job["cond"].wait(left)
