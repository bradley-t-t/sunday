"""The voice server's settings, its log, and the background tasks it starts."""

import asyncio
import logging
import time
from pathlib import Path
from constants.servers.ServerConstants import HAIKU, HAIKU_DATED, SONNET, VOICE_PORT_DEFAULT
from utils.environments.EnvironmentUtility import env_flag, env_float, env_int, env_str

HERE = Path(__file__).resolve().parents[2]  # the top of server/
MODELS = HERE / "models"
DATA = Path(env_str("VOICE_DATA", str(HERE / "data")))
DATA.mkdir(parents=True, exist_ok=True)

MODEL = env_str("VOICE_MODEL", SONNET)
NOTES_MODEL = env_str("VOICE_NOTES_MODEL", HAIKU)
VOICE = env_str("VOICE_TTS", "vits-piper-en_US-hfc_female-medium")
VOICE_SID = env_int("VOICE_TTS_SPEAKER", 0)
VOICE_SPEED = env_float("VOICE_TTS_SPEED", 1.0)
KOKORO = VOICE.startswith("kokoro")   # a sherpa-onnx Kokoro release; anything else is a Piper voice
TTS_THREADS = env_int("VOICE_TTS_THREADS", 4)
# Kokoro runs slower than real time on the Pi, so a long sentence is spoken a clause at a time:
# the first clause plays while the rest is still being made.
TTS_CLAUSES = env_flag("VOICE_TTS_CLAUSES", KOKORO)
HOST = env_str("VOICE_HOST", "0.0.0.0")
PORT = env_int("VOICE_PORT", VOICE_PORT_DEFAULT)
# Trailing silence that ends a turn for certain: long enough that a pause to think mid-sentence
# never cuts the speaker off.
END_SILENCE = env_float("VOICE_END_SILENCE", 1.8)
VAD_THRESHOLD = env_float("VOICE_VAD_THRESHOLD", 0.5)
NO_SPEECH_RETRY_DB = env_float("VOICE_NO_SPEECH_RETRY_DB", -38)   # sound this loud is transcribed even if the detector missed it
NO_SPEECH_TIMEOUT = env_float("VOICE_NO_SPEECH_TIMEOUT", 6)
PARTIAL_EVERY = env_float("VOICE_PARTIAL_EVERY", 0.6)
SPOKEN_WORD_CAP = env_int("VOICE_SPOKEN_WORD_CAP", 60)
DIRECTED_MODEL = env_str("VOICE_ACK_MODEL", HAIKU)   # the directed judge (Gatekeeper)
FILLER_AFTER = env_float("VOICE_FILLER_AFTER", 1.2)
# Seconds after the question ends by which an answer not yet begun starts its waiting line (heard within 3 s).
WAIT_LINE_BY = env_float("VOICE_WAIT_LINE_BY", 2.2)
# A spoken turn answers without thinking first; anything that needs thinking goes to a job.
VOICE_THINKING = env_str("VOICE_THINKING_TOKENS", "0")
# The quick voice (fast.Responder) races the agent on questions that need no lookup.
RESPONDER = env_flag("VOICE_RESPONDER", True)
QUICK_MODEL = env_str("VOICE_QUICK_MODEL", HAIKU_DATED)
# The end of a turn: checked after this much silence (TurnEndService.py), and certain at END_SILENCE.
TURN_CHECK = env_float("VOICE_TURN_CHECK", 0.5)
# Words that read finished in a voice that sounded mid-thought: certain at this much silence.
WORDS_DONE_S = env_float("VOICE_WORDS_DONE_S", 1.1)
MIC_SETTLE = int(16000 * 0.2)   # skip the mic-open click
MAX_UTTERANCE = env_float("VOICE_MAX_UTTERANCE", 45)
SESSION_IDLE = env_float("VOICE_SESSION_IDLE", 1800)
FOLLOWUP = env_flag("VOICE_FOLLOWUP", True)
FOLLOWUP_WINDOW = env_float("VOICE_FOLLOWUP_WINDOW", 5.5)   # seconds to start talking after a reply
# Open ear: a talking device streams its mic with no wake word. Only a clear stop, a correction or
# its name acts on that speech; anything else is never answered and never interrupts.
OVER = env_flag("VOICE_OVER", True)
OVER_END_SILENCE = env_float("VOICE_OVER_END_SILENCE", 0.7)   # a pause this long ends what the speaker said
OVER_PAD = 0.3              # seconds kept before the detector's start, which it finds a little late
OVER_MAX = env_float("VOICE_OVER_MAX", 20)      # a stretch of speech longer than this is decided as it stands
OVER_KEEP = OVER_MAX + 5
OVER_WINDOW = (2.5, 0.5)    # what it was saying from this long before the speaker started to this long after they stopped
# Its own voice holds the detector open, so a stop is caught from a running transcript of the last
# OVER_TAIL seconds; longer folds "stop" into its speech. Off while Kokoro speaks: it slows Kokoro.
OVER_PARTIAL_EVERY = env_float("VOICE_OVER_PARTIAL_EVERY", 0.6)
OVER_TAIL = 1.2
OVER_AUDIO_GATE = "computer audio playing"
OVER_LOUD_HOLD = 2.5        # seconds a loud stretch keeps it turned down with nothing for Sunday in it
OVER_CUE_HOLD = 4.0         # and its name, while what follows is still being decided
# A voice over the cube's speech arrives below the detector's speech level, so it is boosted for the
# detector only; the running transcript then sorts out the cube's own residual voice.
OVER_VAD_GAIN = 10 ** (env_float("VOICE_OVER_VAD_GAIN_DB", 18) / 20)
# Speech this many dB over its recent residual voice is the speaker: duck at once to hear the rest.
# The volume comes back if the running transcript finds nothing from the speaker.
OVER_DUCK_DB = env_float("VOICE_OVER_DUCK_DB", 8)
# While a computer plays sound, that audio can wake the cube: no follow-up window, and a transcript
# must name Sunday or be GATE_MIN_WORDS words the directed judge reads as said to the assistant.
AUDIO_GATE = env_flag("VOICE_AUDIO_GATE", True)
GATE_MIN_WORDS = env_int("VOICE_GATE_MIN_WORDS", 3)
GATE_CLASSIFY = env_flag("VOICE_GATE_CLASSIFY", True)
# A bare acknowledgement ("okay", "thanks", "got it") asks nothing: in a follow-up or always-listening
# listen it is dropped unless Sunday's last words were a question.
ACKS = set(env_str("VOICE_ACK_WORDS", "okay ok k alright right cool thanks thank you got it sure yeah yep yes "
                   "no nope nah fine good great perfect awesome nice").split())
# Always listening: once the judge has read ROOM_TALK_LINES lines in ROOM_TALK_WITHIN seconds as said
# to someone else, the newest of them under ROOM_TALK_GAP seconds ago, the speaker is on a call or talking to
# someone in the room, and lines without its name are part of that talk.
ROOM_TALK_LINES = env_int("VOICE_ROOM_TALK_LINES", 2)
ROOM_TALK_WITHIN = env_float("VOICE_ROOM_TALK_WITHIN", 60)
ROOM_TALK_GAP = env_float("VOICE_ROOM_TALK_GAP", 30)
FILLER = set(env_str("VOICE_FILLER_WORDS", "so um uh uhm hmm hm mm mhm oh ah er huh like well and the a but").split())
# The Mac's ear waits EAR_WAIT for the cube to report the same word and defers to it, unless the
# speaker is at the Mac (AT_IT_NOW); a cube wake just after the Mac was cleared stands down.
EAR_WAIT = env_float("VOICE_EAR_WAIT", 0.4)
EAR_CUBE_BEFORE = env_float("VOICE_EAR_CUBE_BEFORE", 1.5)   # a cube wake this long before the Mac's counts
EAR_LATE_CUBE = env_float("VOICE_EAR_LATE_CUBE", 1.5)
# A cube already listening (cleared by words, or opened by its name less than this long ago) holds
# off a Mac wake: the Mac heard the same speech the cube's mic is taking down.
EAR_CUBE_LISTENING = env_float("VOICE_EAR_CUBE_LISTENING", 8.0)
# A Mac wake whose transcripts never held its name was the TV or the room: close the mic this soon
# so the next "Sunday" finds it free.
UNNAMED_CLOSE_S = env_float("VOICE_UNNAMED_CLOSE", 4.0)
# A Mac listen that heard only its name ("Sunday." then a pause) stays open this long for the request.
NAME_WAIT_S = env_float("VOICE_NAME_WAIT", 8.0)
# A Mac wake while a home cube talks (and this long after, for its playback lag) stands down: the Mac
# most likely heard the cube's voice, which its echo cancelling cannot remove.
CUBE_EAR_TAIL = env_float("VOICE_CUBE_EAR_TAIL", 1.5)
# A cube that reports "playing" holds a Mac wake off only while its own voice could have been the
# word: still audible, or audible until less than this long before the wake arrived.
EAR_FIRE_LAG = env_float("VOICE_EAR_FIRE_LAG", 0.4)
# The wake word must be heard before anything chimes, lights or shows: the last second before the
# wake fired, which holds all of "Sunday".
WORD_CHECK_S = 1.0
# How far back a transcript is checked for Sunday's own voice (barge.own_voice): enough for the cube's
# playback lag. No further, or an answer that repeats an older offer's words is dropped as echo.
ECHO_LAG = env_float("VOICE_ECHO_LAG", 5)
# A device woken while it was quiet cannot hear what it had finished saying, beyond this tail of
# playback running behind the clock here.
OWN_TAIL = env_float("VOICE_OWN_TAIL", 1.0)
# Speech on one device comes back through another's open mic as a question, so an answer waits this
# long for other mics to close, then plays anyway in case a mic is stuck.
OTHER_MIC_WAIT = env_float("VOICE_OTHER_MIC_WAIT", 10)
# A late answer (RelayService.py, or /say?answer=1) waits for no open mic, no talk, the newer question
# answered, then this much quiet; it plays where the listener last spoke, if within LATE_HERE.
LATE_QUIET = env_float("VOICE_LATE_QUIET", 1.5)
LATE_TURN_WAIT = env_float("VOICE_LATE_TURN_WAIT", 180)   # the speaker's newer question is waited on this long
LATE_HERE = env_float("VOICE_LATE_HERE", 900)
# A computer whose ear reports typing or pointing counts as where the owner is for this long.
AT_COMPUTER = env_float("VOICE_AT_COMPUTER", 300)
# Used within this many seconds at home, a computer is the one in use now (at_it_now): its ear wins
# over the cube's. Short, since a minute later the owner can be across the house.
AT_IT_NOW = env_float("VOICE_AT_IT_NOW", 60)
LATE_TRIES = env_int("VOICE_LATE_TRIES", 3)   # turned down or cut off this often, it is left unsaid
LATE_LISTEN_GRACE = 2.0     # a reply asks for a follow-up window, which opens once its playback ends
LATE_KEEP = 600             # a late answer is remembered this long, so a second copy of it is known
# Score every wake against the owner's voiceprint (SpeakerIDService.py). Shadow mode blocks nothing;
# enforcing ignores a plainly other voice and holds the chime until the voice is cleared.
SPEAKER = env_flag("VOICE_SPEAKER", True)
SPEAKER_EARLY_S = env_float("VOICE_SPEAKER_EARLY", 0.8)   # heard after the wake, scored before the chime
SPEAKER_BARGE_SLACK = 0.1     # over its own ducked voice the owner's score drops: reject only this far under the line
# A voice scoring at least this is the owner's and clears a listen at once (TV and room score well
# under); below it the directed judge decides, which takes a second or two.
SPEAKER_HIS = env_float("VOICE_SPEAKER_HIS", 0.35)
# The owner across the room scores under the line, so only a voice under this is dropped as someone
# else's; between this and the line the directed judge decides. The action check still uses the line.
SPEAKER_NOT_HIS = env_float("VOICE_SPEAKER_NOT_HIS", 0.25)
# At the computer in use now, only a voice under this is someone else's: the owner is a foot from
# its microphone, where the start of the words can score very low.
SPEAKER_AT_IT = env_float("VOICE_SPEAKER_AT_IT", 0.10)
FOLLOWED_UP = env_float("VOICE_SPEAKER_FOLLOWED_UP", 180)  # a turn followed this soon is the owner's
# A wake during playback whose echo residual is within this many dB of the cube's own, in a voice not
# plainly the owner's, is its own voice. Never on residual alone: the owner across the room is as quiet.
OWN_PLAYBACK_DB = env_float("VOICE_OWN_PLAYBACK_DB", 3)
# Asked once (GET /enroll from this machine), when there is too little of the owner's voice to go on.
ENROLL_ASK = ("To make sure I only answer you, and not the TV or your phone, I need to learn your voice. "
              "When I stop talking, tell me in a few sentences about your day.")
THREADS = env_int("VOICE_THREADS", 3)   # questions that can be worked on at once
RATE = 16000
GATE_RETRIES = env_int("VOICE_GATE_RETRIES", 2)   # a broken answer is sent back this many times
# How long /ask waits for an answer, and the clock the gate's retries are held to: a retry that
# would not be judged before it is dropped for the line that claims nothing, so a question whose
# every answer breaks the rules comes back answered instead of not at all.
ASK_LIMIT = env_float("VOICE_ASK_LIMIT", 85)
# A spoken turn's own budget, from the speaker's last word - the clock the first sound is timed from. Past
# this the gate stops rewriting and says the line that claims nothing, because a rewrite lands in
# front of nothing but silence: the retry is not announced aloud, so no answer is heard at all
# while it runs. Twice the three-second goal.
SPEAK_LIMIT = env_float("VOICE_SPEAK_LIMIT", 6)
OUT_RATE = 48000             # the cube's speaker runs at 48 kHz; resample here, where CPU is cheap
# The cube reconnects after 15 s of silence, so pings keep the link busy. PING_TIMEOUT is long enough
# that a short Wi-Fi drop never kills a reply; speech waits in the outbox for RESUME_WAIT.
PING_INTERVAL = env_float("VOICE_PING_INTERVAL", 5)
PING_TIMEOUT = env_float("VOICE_PING_TIMEOUT", 30)
RESUME_WAIT = env_float("VOICE_RESUME_WAIT", 240)
WRITE_LIMIT = 1 << 22        # about 40 s of 48 kHz audio before a send waits on the network
BOOT = str(int(time.time()))

log = logging.getLogger("voice")
started_at = time.time()
last_turn = {"at": None, "latency_ms": None, "heard": None}


spawned: set = set()     # every task spawn started that has not ended, so none is collected mid-run


def spawn(coro) -> asyncio.Task:
    """Start a background task. One that ends on an error is logged, with its traceback."""
    t = asyncio.get_running_loop().create_task(coro)
    spawned.add(t)
    t.add_done_callback(_spawn_ended)
    return t


def _spawn_ended(t: asyncio.Task):
    spawned.discard(t)
    if not t.cancelled() and (e := t.exception()) is not None:
        log.error("a background task failed: %s", t.get_coro(), exc_info=e)
