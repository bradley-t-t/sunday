"""The voice server's job runner. Read it as VoiceJobService.job_runner: start_jobs replaces the value."""

from constants.voices.VoiceConfig import DATA, HERE, log, PORT
from services.startups.OptionalPartService import jobs

job_runner = None


def start_jobs(report):
    """The background jobs: real work asked for runs here, several at once, while the talk
    goes on; each says what it did when it ends."""
    global job_runner
    try:
        job_runner = jobs.JobRunner(DATA, report, here=HERE, port=PORT)
    except Exception:
        log.exception("the job runner could not start")
        job_runner = None
