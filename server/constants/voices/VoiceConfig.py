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
# The open ear: while a device talks it streams its mic with no wake word, and what the speaker says over
# it is heard here. Only an obvious stop stops it, only an explicit correction cuts it to answer,
# and words that start with its name are taken as a wake. Anything else is not for Sunday: it is
# never answered and it never interrupts.
OVER = env_flag("VOICE_OVER", True)
OVER_END_SILENCE = env_float("VOICE_OVER_END_SILENCE", 0.7)   # a pause this long ends what the speaker said
OVER_PAD = 0.3              # seconds kept before the detector's start, which it finds a little late
OVER_MAX = env_float("VOICE_OVER_MAX", 20)      # a stretch of speech longer than this is decided as it stands
OVER_KEEP = OVER_MAX + 5
OVER_WINDOW = (2.5, 0.5)    # what it was saying from this long before the speaker started to this long after they stopped
# Its own voice keeps the detector open for most of what it says, so a stop is caught from a
# running transcript of the last OVER_TAIL seconds rather than waiting for a pause. The window is
# short on purpose: given more of its own fluent speech around a short "stop", the recognizer
# folds the word into it ("store"). Not while Kokoro is making speech: the recognizer beside it
# slows Kokoro enough to leave a gap.
OVER_PARTIAL_EVERY = env_float("VOICE_OVER_PARTIAL_EVERY", 0.6)
OVER_TAIL = 1.2
OVER_AUDIO_GATE = "computer audio playing"
OVER_LOUD_HOLD = 2.5        # seconds a loud stretch keeps it turned down with nothing for Sunday in it
OVER_CUE_HOLD = 4.0         # and its name, while what follows is still being decided
# The speaker's voice over the cube's speech reaches the open ear under the level the detector reliably
# calls speech, so what it hears is turned up first, for the detector only. Its own residual
# voice then counts as speech too, which the running transcript sorts out.
OVER_VAD_GAIN = 10 ** (env_float("VOICE_OVER_VAD_GAIN_DB", 18) / 20)
# Speech this much louder than its own residual voice has been lately is the speaker, close enough
# to turn it down at once, so the rest is heard more clearly. If the running transcript finds
# nothing from the speaker soon after, the volume comes straight back.
OVER_DUCK_DB = env_float("VOICE_OVER_DUCK_DB", 8)
# While one of the owner's computers reports sound playing, its audio can wake the cube and be
# taken for the owner. Then: no follow-up window, and a transcript must name Sunday, or be at least
# GATE_MIN_WORDS words that the directed judge reads as said to the assistant.
AUDIO_GATE = env_flag("VOICE_AUDIO_GATE", True)
GATE_MIN_WORDS = env_int("VOICE_GATE_MIN_WORDS", 3)
GATE_CLASSIFY = env_flag("VOICE_GATE_CLASSIFY", True)
FILLER = set(env_str("VOICE_FILLER_WORDS", "so um uh uhm hmm hm mm mhm oh ah er huh like well and the a but").split())
# The Mac's ear defers to the cube, unless the speaker is at the Mac (AT_IT_NOW), when the cube defers to
# it the same way. A wake the Mac hears waits EAR_WAIT for the cube to report the same word
# before the Mac is told to go ahead (the cube's report of one "Sunday" lands well within it); a
# cube wake soon after the Mac was cleared is the same word heard late, and the cube stands down.
EAR_WAIT = env_float("VOICE_EAR_WAIT", 0.4)
EAR_CUBE_BEFORE = env_float("VOICE_EAR_CUBE_BEFORE", 1.5)   # a cube wake this long before the Mac's counts
EAR_LATE_CUBE = env_float("VOICE_EAR_LATE_CUBE", 1.5)
# A cube already listening to the speaker holds a Mac wake off however long ago it woke: a listen
# the speaker's words have cleared, or one its name opened less than this long ago and still
# waiting for them. What the Mac heard is the speaker going on, and the cube's open mic is taking it down too.
EAR_CUBE_LISTENING = env_float("VOICE_EAR_CUBE_LISTENING", 8.0)
# A Mac wake whose own second never held its name, and whose running transcripts have not turned
# it up since, was a television or the room talking: the mic closes this soon rather than staying
# open on that talk for a whole utterance, so the next "Sunday" finds it free.
UNNAMED_CLOSE_S = env_float("VOICE_UNNAMED_CLOSE", 4.0)
# A Mac listen that has heard its name and nothing after it ("Sunday." and a wait for the chime,
# which waits for the speaker's words) stays open this long after a pause, for the request.
NAME_WAIT_S = env_float("VOICE_NAME_WAIT", 8.0)
# While a home cube talks, its open ear hears the speaker and its wake word stays live. A Mac wake then
# stands down: the likeliest thing the Mac heard is the cube's own voice, which its voice
# processing cannot cancel. That holds through the cube's ear tail after playback, with a margin
# for its playback running behind the clock here.
CUBE_EAR_TAIL = env_float("VOICE_CUBE_EAR_TAIL", 1.5)
# A cube that reports when its speaker is heard in the room ("playing", from its loopback and the
# echo tail it measures) holds a Mac wake off only while its voice could have been the word:
# still audible, or audible until less than this long before the wake arrived. A wake word fires
# a fraction of a second after the word ends, so a word started once the cube has gone quiet
# arrives later than this, and is let through.
EAR_FIRE_LAG = env_float("VOICE_EAR_FIRE_LAG", 0.4)
# The wake word must be heard before anything chimes, lights or shows: the last second before the
# wake fired, which holds all of "Sunday".
WORD_CHECK_S = 1.0
# A transcript is checked for Sunday's own voice coming back (barge.own_voice) against what any
# device was playing while the speaker spoke, from this long before they started: the cube's playback runs
# behind the clock here by its jitter buffer, and its voice rings on briefly. No further back:
# speech that had finished by then cannot be in what the mic heard, and an answer to an offer it
# made a while ago repeats its words ("The wait can be shortened to five days" - "Shorten the wait
# to five days").
ECHO_LAG = env_float("VOICE_ECHO_LAG", 5)
# A device woken while it was quiet cannot hear what it had finished saying, beyond this tail of
# playback running behind the clock here.
OWN_TAIL = env_float("VOICE_OWN_TAIL", 1.0)
# Two devices in one room: speaking on one goes into the other's open mic and comes back
# transcribed as a question. An answer waits this long for another device to stop listening,
# then goes ahead rather than being swallowed by a stuck mic.
OTHER_MIC_WAIT = env_float("VOICE_OTHER_MIC_WAIT", 10)
# A late answer (a lookup's reply handed on by RelayService.py, or /say?answer=1) waits for a moment the
# listener can hear it: no mic open for them, nobody talking, their newer question answered, and
# then this much quiet. It plays on the device they last spoke to, if that was within LATE_HERE.
LATE_QUIET = env_float("VOICE_LATE_QUIET", 1.5)
LATE_TURN_WAIT = env_float("VOICE_LATE_TURN_WAIT", 180)   # the speaker's newer question is waited on this long
LATE_HERE = env_float("VOICE_LATE_HERE", 900)
# A computer whose ear reports typing or pointing counts as where the owner is for this long.
AT_COMPUTER = env_float("VOICE_AT_COMPUTER", 300)
# Typed or pointed at within this, at home: the owner is at that computer now (at_it_now). Its ear
# answers its own wake without waiting on the cube, a cube wake waits EAR_WAIT for it, and it is
# the one listening all the time. Short, since a minute later the owner can be across the house; each
# wake from an ear says how long it has been, so the reading is as fresh as the word.
AT_IT_NOW = env_float("VOICE_AT_IT_NOW", 60)
LATE_TRIES = env_int("VOICE_LATE_TRIES", 3)   # turned down or cut off this often, it is left unsaid
LATE_LISTEN_GRACE = 2.0     # a reply asks for a follow-up window, which opens once its playback ends
LATE_KEEP = 600             # a late answer is remembered this long, so a second copy of it is known
# Whose voice it is (SpeakerIDService.py). Every wake, follow-up window and stretch the open ear hears
# is scored against the owner's voiceprint and logged. In shadow mode nothing is blocked; enforcing, what
# is plainly not the owner is ignored without a sound, a borderline score is settled by whether the
# words were said to Sunday, and an obvious stop or mute over its speech acts whoever said it.
# Enforcing, the devices hold a wake's chime, ring and overlay until the brain says it is the owner
# ({"type":"verify","hold":true}): at once when the word itself scores as the owner, or once enough of
# what follows does.
SPEAKER = env_flag("VOICE_SPEAKER", True)
SPEAKER_EARLY_S = env_float("VOICE_SPEAKER_EARLY", 0.8)   # heard after the wake, scored before the chime
SPEAKER_BARGE_SLACK = 0.1     # over its own ducked voice the owner's score drops: reject only this far under the line
# Before anything chimes, lights, turns down or shows, the words that clear a listen must be the owner's:
# a voice scoring at least this is the owner's, and the words show at once (a television or the room
# scores well under it). Under it, the directed judge must read the words as said to Sunday,
# which takes a second or two: a short question is often over first, and is decided when it ends.
SPEAKER_HIS = env_float("VOICE_SPEAKER_HIS", 0.35)
# Under the line is not the same as not the owner: the owner's voice across the room, or through a computer's
# voice processing, scores under a line set from the cube. Only a voice under this is dropped for
# being someone else's; between it and the line the words decide (the directed judge), as for a
# borderline score. A wake nothing cleared is dropped when the speaker stops only when the judge reads the
# whole of it as overheard and the voice scores under this too. The action check still goes by
# the line (whose_voice).
SPEAKER_NOT_HIS = env_float("VOICE_SPEAKER_NOT_HIS", 0.25)
# At the computer in use now, only a voice under this is someone else's: the owner is a foot from
# its microphone, where the start of the words can score very low.
SPEAKER_AT_IT = env_float("VOICE_SPEAKER_AT_IT", 0.10)
FOLLOWED_UP = env_float("VOICE_SPEAKER_FOLLOWED_UP", 180)  # a turn followed this soon is the owner's
# The cube reports how much of what its mic heard at a wake its own speaker explains: its echo
# canceller's residual in the wake against the residual of the seconds before. A wake while it
# plays with no more residual than its own voice leaves, in a voice not plainly the owner's, is its own
# voice. Never on the residual alone: the owner's voice from across the room is no louder than that.
OWN_PLAYBACK_DB = env_float("VOICE_OWN_PLAYBACK_DB", 3)
# Asked once (GET /enroll from this machine), when there is too little of the owner's voice to go on.
ENROLL_ASK = ("To make sure I only answer you, and not the TV or your phone, I need to learn your voice. "
              "When I stop talking, tell me in a few sentences about your day.")
THREADS = env_int("VOICE_THREADS", 3)   # questions that can be worked on at once
RATE = 16000
GATE_RETRIES = env_int("VOICE_GATE_RETRIES", 2)   # a broken answer is sent back this many times
OUT_RATE = 48000             # the cube's speaker runs at 48 kHz; resample here, where CPU is cheap
# The cube's link. A ping every PING_INTERVAL gives the cube something to hear while idle (it
# reconnects after 15 s of silence); PING_TIMEOUT without a pong gives the link up, so a Wi-Fi
# hiccup of a few seconds never kills a reply. Speech sent while the link is down waits in the
# connection's outbox, and a cube that comes back within RESUME_WAIT is sent it again from the
# first sentence it did not get whole, in the audio already made for it.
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
