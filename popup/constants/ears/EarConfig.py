"""The Mac ear's settings, each read once from the environment when it starts."""
import os
import re
import socket

SERVER = os.environ.get("SUNDAY_EAR_SERVER", "ws://127.0.0.1:18794")   # Sunday.app's tunnel to the Pi
DEVICE = os.environ.get("SUNDAY_EAR_DEVICE", "mac")
# This Mac as its popup names it to the brain, which says which computers are playing sound.
MACHINE = os.environ.get("SUNDAY_EAR_MACHINE") or re.sub(r"\.local$", "", socket.gethostname())

RATE = 16000
FRAME_BYTES = 320            # 10 ms
OUT_RATE = 48000
WAKE_CUTOFF = float(os.environ.get("SUNDAY_EAR_CUTOFF", "0.6"))
# While a computer plays sound. No higher than the usual bar: the owner's own "Sunday" scores as low as
# 0.62, and the brain keeps silent on whatever the sound itself wakes until it hears words.
PLAYING_CUTOFF = float(os.environ.get("SUNDAY_EAR_PLAYING_CUTOFF", "0.6"))
SPEAKING_CUTOFF = float(os.environ.get("SUNDAY_EAR_SPEAKING_CUTOFF", "0.85"))  # while it plays a reply
SURE_WAKE = float(os.environ.get("SUNDAY_EAR_SURE", "0.95"))
PENDING_LIMIT = 4.0          # a reported wake with no verdict by then is dropped
DUCK_VOLUME = float(os.environ.get("SUNDAY_EAR_DUCK", "0.35"))   # its reply while the speaker talks over it
DUCK_LIMIT_S = 45            # ducked with no word from the brain this long after the speaker stopped: full volume again
PREROLL_S = 6.0              # held while a wake waits for its verdict
WAKE_WORD_S = 1.5            # the wake word itself, sent once cleared for the brain's check of whose voice it is
# Seconds of audio from before the wake fired, sent first: a quick "Sunday, what time is it" is
# already at "is it" by then, and the brain drops the first 0.2 s as a mic click.
LEAD_S = 0.8
EAR_HANG_S = 1.0             # the open ear stays open this long after a reply ends, for a sentence the speaker began over it
FOLLOWUP_WAIT_S = 6.0        # a listen still open when a reply ends: its follow-up window waits this long for it to close
# The plain microphone: a voice from across the room peaks about -40 dBFS, under what the
# brain's speech detector reliably calls speech.
PLAIN_GAIN = 10 ** (float(os.environ.get("SUNDAY_EAR_PLAIN_GAIN_DB", "12")) / 20)
PLAIN_CEILING = 0.5          # -6 dBFS: louder than this is turned down for the moment, not clipped
PLAIN_RELEASE = 10 ** (6 / 20 / 50)   # and back up at 6 dB a second
PLAIN_HANG_S = 1.0           # voice-processed until this long after a reply ends: the room's echo of it
PLAIN_STALE_S = 0.5          # no plain audio this long: the voice-processed one
# Its own ding reads as this Mac playing sound for about two seconds (the meter cannot leave out
# an afplay started after it), which would put the rest of what the speaker says through voice processing.
DING_HOLD_S = 3.0
# The wake model was trained on the cube's quiet, denoised feed, so the plain mic is turned down
# until the room sits this low. It is set from the room's level, so a new input volume moves both alike.
WAKE_ROOM_DB = float(os.environ.get("SUNDAY_EAR_WAKE_ROOM_DB", "-92"))
TRIGGER_WORDS = re.compile(r"\b(sunday|stop)\b")
