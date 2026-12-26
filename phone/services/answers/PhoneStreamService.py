"""The streaming shortcut's answers, each voiced a piece at a time and kept until its last piece is played."""
import threading
import time
import traceback

from services.answers.PhoneAnswerService import NO_ANSWER, answer_text, remember_answer
from services.voices.PhoneVoiceService import speak
from utils.answers.AnswerPieceUtility import pieces
from services.files.CarFileService import log
from utils.trucks.TruckIntentUtility import truck_intent

STREAM_KEEP_S = 600     # how long an unfinished streaming answer is kept for its next pieces
STREAM_RATE = 24000     # the pieces' rate: both voices are made at 24 kHz, so nothing is lost
# A truck command waits on the truck's own confirmation (often 15 s), so a line saying what is
# under way is played first, while the command runs.
TRUCK_LEADS = {"start": "Starting the truck.", "stop": "Shutting the truck off.", "lock": "Locking the truck.",
               "unlock": "Unlocking the truck.", "horn": "Sounding the horn.", "status": "Checking the truck."}
# Any other answer not in by this many seconds gets a waiting line first, so the phone hears something
# within 3 s of the question while the lookup goes on.
WAIT_LINE_AFTER_S = 1.8
WAIT_LINE = "One moment."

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
        lead = TRUCK_LEADS.get(truck_intent(heard))
        if lead:
            with job["cond"]:
                job["wavs"], job["said"] = [None], lead
            voice(0, lead)
        got = {}

        def asked():
            try:
                got["how"], got["said"] = answer_text(heard)
            except Exception as e:
                log("stream failed: %s: %s\n%s" % (type(e).__name__, e, traceback.format_exc()))
                got["how"], got["said"] = "failed", NO_ANSWER
        asking = threading.Thread(target=asked, daemon=True)
        asking.start()
        if not lead:
            asking.join(WAIT_LINE_AFTER_S)
            if asking.is_alive():
                lead = WAIT_LINE
                with job["cond"]:
                    job["wavs"], job["said"] = [None], lead
                voice(0, lead)
        asking.join()
        how, said = got["how"], got["said"]
        job["said"], job["how"] = (lead + " " + said if lead else said), how
        remember_answer(heard, said, how)
        parts = pieces(said)
        first = 1 if lead else 0
        with job["cond"]:
            job["wavs"] = job["wavs"][:first] + [None] * len(parts)
            job["count"] = first + len(parts)
        threads = [threading.Thread(target=voice, args=(first + i, t), daemon=True) for i, t in enumerate(parts)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with job["cond"]:
            job["done"] = True
            job["cond"].notify_all()
        log("stream %r -> %s%s in %.1fs, %d piece(s), first sound in %.1fs"
            % (heard[:80], how, mark, time.time() - started, len(parts), job.get("first_at", time.time()) - started))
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
            if i < len(job["wavs"]) and job["wavs"][i] is not None:
                job["sent"] += 1
                if job["wavs"][i]:
                    job.setdefault("first_at", time.time())
                    return job["wavs"][i]
                continue
            left = end - time.time()
            if left <= 0:
                return None
            job["cond"].wait(left)
