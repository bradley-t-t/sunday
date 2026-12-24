"""The phone answers still owed, kept on disk across a restart."""

import time

from constants.voices.VoiceConfig import DATA, log
from services.jobs import VoiceJobService as voice_jobs
from services.phones.PhoneJobService import phone_find
from utils.files.FileUtility import read_json, write_json

# Phone answers still owed, kept until sent or handed to a job, so a restart can't drop them.
PHONE_OPEN = DATA / "phone_open.json"
PHONE_OPEN_HOURS = 6        # older than this, a promise isn't picked back up


def _phone_open() -> dict:
    return read_json(PHONE_OPEN)


def _phone_open_put(open_: dict):
    try:
        write_json(PHONE_OPEN, open_)
    except OSError:
        log.exception("phone: the open questions could not be kept")


def phone_promise(qid: str, heard: str, asked: float):
    if qid:
        _phone_open_put({**_phone_open(), qid: {"heard": heard, "asked": asked}})


def phone_kept(qid: str):
    open_ = _phone_open()
    if qid and open_.pop(qid, None) is not None:
        _phone_open_put(open_)


def phone_pickup():
    """At start, hand each phone answer the last run still owed to a job, unless it already has one."""
    open_ = _phone_open()
    if not open_ or voice_jobs.job_runner is None:
        return
    for qid, q in list(open_.items()):
        heard, asked = str((q or {}).get("heard") or ""), float((q or {}).get("asked") or 0)
        if heard and time.time() - asked < PHONE_OPEN_HOURS * 3600 and not voice_jobs.job_runner.for_question(qid):
            if phone_find(heard, qid):
                log.info("phone: %r was cut off by a restart before its answer was sent: picked back up", heard[:80])
            else:
                continue            # no job could start: tried again at the next start
        open_.pop(qid, None)
    _phone_open_put(open_)
