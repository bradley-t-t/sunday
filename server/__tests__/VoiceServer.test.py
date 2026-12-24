#!/usr/bin/env python3
"""VoiceServer.py's tests, one part per run: replay [--offline|--live] | mac-wake | one-answer | phone.
Exits 0 only if all pass; parts other than replay need VOICE_DATA and the venv, run from server/."""

import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
HERE = TESTS.parent      # the server top

USAGE = """usage: VoiceServer.test.py replay [--offline] [--live]
       VoiceServer.test.py mac-wake
       VoiceServer.test.py one-answer
       VoiceServer.test.py phone"""


def _paths():
    """The server top for its modules, and this folder for the parts beside this file."""
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(TESTS))


def replay_main(argv):
    _paths()
    import ConversationReplay
    return ConversationReplay.replay_main(argv)


def mac_wake_main():
    _paths()
    import MacWakeCheck
    return MacWakeCheck.mac_wake_main()


def one_answer_main():
    _paths()
    import OneAnswerCheck
    return OneAnswerCheck.one_answer_main()


def phone_main():
    _paths()
    import PhoneAnswerCheck
    return PhoneAnswerCheck.phone_main()


PARTS = {"replay": lambda argv: replay_main(argv),
         "mac-wake": lambda argv: mac_wake_main(),
         "one-answer": lambda argv: one_answer_main(),
         "phone": lambda argv: phone_main()}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in PARTS:
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    sys.exit(PARTS[sys.argv[1]](sys.argv[2:]))
