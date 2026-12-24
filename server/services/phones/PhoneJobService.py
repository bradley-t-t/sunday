"""A phone question that came to no answer, handed to a job that finds one."""

from constants.voices.VoiceConfig import log
from services.jobs import VoiceJobService as voice_jobs
from services.speech_gates import SpeechGateService as speech_gate
from services.voices.VoiceModelService import voice_rules

# began: when the recalled question was asked, so an older one never takes its place.
phone_recall: dict = {"work": None, "said": "", "job": None, "began": 0.0}
# A phone question whose answer failed or broke the gate's rules goes to a job, whose report goes
# to the phone as the follow-up.
PHONE_JOB = ("A question asked on {his} phone, still waiting on its answer: \"%s\". The quick answer couldn't "
             "find it, so find the real answer now. Check live sources (the web, status pages, the services "
             "themselves) rather than going by memory. End with the answer itself in one to three plain "
             "sentences, as you'd tell {him}: what you found, or plainly that it isn't known yet and what you "
             "checked. No promises of more work.")
PHONE_FIND_LABEL = "finding that answer"
phone_jobs: dict = {}       # job id -> the phone question it answers, so its report goes to the phone


def phone_unanswered(said: str) -> bool:
    """The answer path came to nothing: no answer, or the gate's line for when every answer broke its rules."""
    flat = " ".join((said or "").split()).lower()
    return not flat or flat in {speech_gate.fallback_line().lower(), voice_rules(speech_gate.fallback_line(), True).lower()}


def phone_find(heard: str, qid: str, latest: bool = True) -> bool:
    """Start a job that finds the answer to a phone question; its report goes to the phone
    (job_report). False when none could be started. latest: this is the question the phone recalls, so
    its job is too."""
    if voice_jobs.job_runner is None:
        return False
    try:
        rec = voice_jobs.job_runner.start(PHONE_JOB % heard.replace('"', "'"), asked=heard, qid=qid, label=PHONE_FIND_LABEL,
                               source="phone")
    except Exception:
        log.exception("phone: no job could be started to answer %r", heard[:80])
        return False
    phone_jobs[rec["id"]] = heard
    if latest:
        phone_recall["job"] = rec["id"]
    log.info("phone: %r came to no answer; job %s is finding it", heard[:80], rec["id"])
    return True
