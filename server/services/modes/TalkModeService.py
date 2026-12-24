#!/usr/bin/env python3
"""Who holds the conversation, and how long a conversation stays open.

Three talk modes, switched by voice ("Sunday, switch to Grok", "go local", "use the ElevenLabs
agent"), by a popup on /events, or at /talk/<mode> on the voice server; kept in
data/talk_mode.json, local to begin with:

  local       Sunday's own answer path: Claude for every answer, said in its own voice
              (ElevenLabs or Kokoro, voice_mode.json).
  grok        xAI's speech-to-speech model (the Grok Voice Agent API) takes what he said as
              audio and answers in its own voice.
  elevenlabs  An ElevenLabs agent takes his words as text and answers in Sunday's ElevenLabs voice.

The voice server's checks (the wake word, which device answers, whose voice it is, the stop and
mute words, whether he was talking to Sunday) run first in every mode; only words that pass reach
the talk brain. The talk brain has two tools: `sunday`, which hands a request to Claude through
the same answer path a spoken question takes (VoiceServer's ask_text), and says what comes back
in its own words, and `end_conversation`, which it calls when he is done talking. A talk brain that
can't be had (no key, no credit, no answer in time) leaves the turn to Sunday's own answer path,
and the log says why.

Grok runs push-to-talk (turn_detection null): Sunday decides when he has finished, sends that
audio and asks for one answer, so xAI bills only the audio sent and received. The xAI key never
enters the voice server: `TalkModeService.py grok-token`, run as a subprocess, trades XAI_API_KEY (or the
vault's xai-api-key) for an ephemeral token that lasts an hour.

The ElevenLabs agent is made on first use with its client tools, its ids kept in
data/talk_elevenlabs.json, and updated when its config or tools change. It is sent his words as
text (its own pipeline would only transcribe them again) and the live picture as a contextual
update before each one.

A conversation: after any answer the mic stays open FOLLOWUP_WINDOW seconds (VoiceConfig.py).
Once he talks in it, every later window stays open TALK_WINDOW seconds, until a window passes
with nothing said, he says goodbye ("that's all", "thanks Sunday", "bye"), or TALK_IDLE goes by.
"Let's talk" opens one at once. A talk brain's session is closed after TALK_IDLE.

Always listening (data/always_listen.json, on to begin with): the device he is most likely
talking to keeps its mic open while it is quiet, and what it hears is listened to like a
follow-up window. "Always listen" and "only listen when I say your name" switch it, as do a
popup on /events and /always/on and /always/off.

    TalkModeService.py grok-token      print an ephemeral xAI token as JSON (the server runs this)
    TalkModeService.py said "<words>"  which mode those words switch to, if any, whether they turn always
                            listening on or off, and whether they end or start a conversation
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from services.modes.ElevenBrainService import Eleven  # noqa: F401
from services.modes.GrokBrainService import Grok, grok_token  # noqa: F401
from services.modes.TalkBrainService import TALK_IDLE, Said, Unavailable, instructions, pcm16, pcm_float  # noqa: F401
from utils.files.FileUtility import read_json, write_json
from utils.modes.TalkPhraseUtility import (  # noqa: F401
    always_line, asked_always, asked_mode, ends, opens, switch_line)

MODES = ("local", "grok", "elevenlabs")

TALK_WINDOW = 12.0           # seconds to start talking, mid-conversation


def _keep(path: Path, log, what: str, **data):
    """Save a switched setting, with when and by whom; a failed save is logged, not raised."""
    try:
        write_json(path, {**data, "at": time.time()})
    except OSError as e:
        if log:
            log.warning("could not save %s: %s", what, e)


class Mode:
    """The talk mode, kept on disk so a restart keeps it."""

    def __init__(self, path: Path, log=None):
        self.path = path
        self.log = log
        mode = read_json(path).get("mode")
        self.mode = mode if mode in MODES else "local"

    def set(self, mode: str, by: str) -> bool:
        """Switch; True when it changed."""
        if mode not in MODES:
            raise ValueError(f"no talk mode {mode!r}")
        if mode == self.mode:
            return False
        self.mode = mode
        _keep(self.path, self.log, "the talk mode", mode=mode, by=by)
        if self.log:
            self.log.info("talk mode %s by %s", mode, by)
        return True


class Always:
    """Whether it listens without its name, kept on disk so a restart keeps it. On to begin with."""

    def __init__(self, path: Path, log=None):
        self.path = path
        self.log = log
        self.on = bool(read_json(path).get("on", True))

    def set(self, on: bool, by: str) -> bool:
        """Switch; True when it changed."""
        on = bool(on)
        if on == self.on:
            return False
        self.on = on
        _keep(self.path, self.log, "always listening", on=on, by=by)
        if self.log:
            self.log.info("always listening %s by %s", "on" if on else "off", by)
        return True


class Conversation:
    """Whether the speaker and Sunday are in the middle of talking: then a window after a reply stays
    open TALK_WINDOW seconds instead of the short one."""

    def __init__(self, log=None):
        self.log = log
        self.since = 0.0
        self.last = 0.0
        self.turns = 0

    @property
    def active(self) -> bool:
        return bool(self.since) and time.time() - self.last < TALK_IDLE

    def engaged(self, why: str):
        now = time.time()
        if not self.active:
            self.since, self.turns = now, 0
            if self.log:
                self.log.info("conversation: started (%s)", why)
        self.turns += 1
        self.last = now

    def touch(self):
        if self.active:
            self.last = time.time()

    def end(self, why: str):
        if self.since and self.log:
            self.log.info("conversation: over after %d exchanges in %.0f s (%s)", self.turns,
                          time.time() - self.since, why)
        self.since, self.turns = 0.0, 0

    def window(self, short: float) -> float:
        return TALK_WINDOW if self.active else short

    def status(self) -> dict:
        return {"active": self.active, "turns": self.turns,
                "since": self.since or None, "window_s": TALK_WINDOW if self.active else None}


def main(argv: list) -> int:
    if argv[:1] == ["grok-token"]:
        return grok_token()
    if argv[:1] == ["said"] and len(argv) > 1:
        words = " ".join(argv[1:])
        print(json.dumps({"mode": asked_mode(words) or None, "always": asked_always(words), "ends": ends(words),
                          "opens": opens(words)}))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
