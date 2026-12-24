"""Whether what the speaker said is a truck command, read with no model."""
import re

TRUCK_WORD = r"(?:truck|ram|car|pickup)"
# Words that come before a command without changing it ("also start the truck").
LEAD = re.compile(r"^(?:(?:hey|ok|okay|sunday|please|also|and|then|now|oh|can you|could you|would you|go ahead and|"
                  r"i need you to|i want you to)[\s,]+)+", re.I)
# Each command, the status check included, must be the whole question's head: a sentence that
# only mentions the truck's status goes to Claude.
COMMANDS = [
    ("unlock", re.compile(r"^unlock\b.*\b(?:%s|doors?)\b" % TRUCK_WORD, re.I)),
    ("lock", re.compile(r"^lock\b.*\b(?:%s|doors?)\b" % TRUCK_WORD, re.I)),
    ("stop", re.compile(r"^(?:turn off|shut off|shut down|stop|kill|cancel)\b.*\b(?:%s|engine|remote start)\b"
                        r"|^turn (?:the |my )?%s off\b" % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("start", re.compile(r"^(?:start|remote start|warm up|cool down|turn on|fire up)\b.*\b(?:%s|engine)\b"
                         r"|^remote start\b|^turn (?:the |my )?%s on\b" % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("horn", re.compile(r"^(?:honk|sound|beep|flash)\b.*\b(?:horn|lights|%s)\b|^find my %s\b"
                        % (TRUCK_WORD, TRUCK_WORD), re.I)),
    ("status", re.compile(r"^(?:is|are)\b.*\b(?:%s|doors?)\b.*\b(?:locked|unlocked|running|on|off)\b"
                          r"|^did i lock\b.*\b(?:%s|doors?)\b"
                          r"|^(?:(?:what(?:'s| is)|how(?:'s| is)|check|get|give me|tell me|read me)\s+)?"
                          r"(?:the |my )?%s(?:'s)? (?:status|range|fuel|gas)(?: level)?(?: now| right now)?$"
                          r"|^(?:tell me )?how much (?:gas|fuel|range)\b.*\b%s\b"
                          % (TRUCK_WORD, TRUCK_WORD, TRUCK_WORD, TRUCK_WORD), re.I)),
]


def truck_intent(heard):
    """The truck command in what the speaker said, or ''. Commands must lead the sentence, so a
    question that merely mentions locking ("how do I lock it from the app") is a question."""
    text = LEAD.sub("", heard.strip().rstrip(".?!")).strip()
    for name, pattern in COMMANDS:
        if pattern.search(text):
            return name
    return ""
