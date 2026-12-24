"""The job list's settings, and the words that mark a job unfinished, over the limit or without a session."""

import logging
import re

from constants.servers.ServerConstants import HAIKU_DATED, SONNET, VOICE_PORT_DEFAULT
from utils.files.FileUtility import prompt_text
from utils.environments.EnvironmentUtility import env_float, env_int, env_str

log = logging.getLogger("jobs")
PORT = env_int("VOICE_PORT", VOICE_PORT_DEFAULT)

JOB_MODEL = env_str("VOICE_JOB_MODEL", SONNET)
JOB_HOURS = env_float("VOICE_JOB_HOURS", 4)          # a Pi or headless job is stopped after this
MAC_HOURS = env_float("VOICE_JOB_MAC_HOURS", 4)      # how long the desk's answer is waited on
# A Mac job whose Mac doesn't answer (asleep, off the network) waits for it and starts the
# moment it does, trying every MAC_RETRY_S for MAC_WAIT_HOURS.
MAC_WAIT_HOURS = env_float("VOICE_JOB_MAC_WAIT_HOURS", 12)
MAC_RETRY_S = env_float("VOICE_JOB_MAC_RETRY_S", 60)
MAC_WAITING = "waiting for your Mac to answer"
RECENT = 2 * 3600          # finished jobs status() and describe() still mention
REUSE_AFTER = 24 * 3600    # a job's id is free to be used again this long after it ended
TURN_REFRESH = 300         # how often a running job's turn file is made fresh again
CHANGE_GRACE = 30.0        # after a result, how long a change not yet taken in is waited for
# A job cut off partway (restart, dead session) resumes on its own session up to this many times
# before it counts as failed.
RESUMES = env_int("VOICE_JOB_RESUMES", 3)
RESUME_DELAY = env_float("VOICE_JOB_RESUME_DELAY", 20)   # before a session that died is tried again
LIMIT_RETRY_S = env_float("VOICE_JOB_LIMIT_RETRY_S", 1800)  # a job the usage limit stopped is tried again this often
LIMIT_HOURS = env_float("VOICE_JOB_LIMIT_HOURS", 12)      # ... for this long after it was asked
LIMIT_WAITING = "waiting for the usage limit to reset"
ACTIVE = ("queued", "running")
FINAL = ("done", "failed", "stopped")
# Last words that end a turn on a wait of its own, such as waiting on a deploy. Nothing wakes an ended
# session, so it is told to finish instead, up to NUDGES times.
UNFINISHED = re.compile(r"\bI(?:'m| am) (?:still )?waiting (?:for|on|until)\b"
                        r"|\bI'?ll (?:check|confirm|verify|report|let you know|tell you|follow up)\b[^.]{0,80}?"
                        r"\b(?:once|when|after|as soon as)\b", re.I)
NUDGES = 2
# A quick model checks each job's report against the request before it is said; if part is undone,
# the same session is told what is left, up to CHECKS times.
JUDGE_MODEL = env_str("VOICE_JOB_JUDGE_MODEL", HAIKU_DATED)
CHECKS = 2
JUDGE_PROMPT = prompt_text("job_judge_prompt.txt")
# Claude Code's answer to --resume of a session it has no record of.
NO_SESSION = re.compile(r"no conversation found|session[^.]{0,60}not found|could not (?:find|load) (?:the )?session",
                        re.I)
CLAUDE_LIMIT = re.compile(r"hit your (?:[\w-]+ ){0,2}limit|usage limit (?:reached|hit|exceeded)"
                          r"|reached your (?:[\w-]+ ){0,2}(?:usage )?limit|out of (?:extra )?usage", re.I)
