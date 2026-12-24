"""What a line said aloud is (a greeting, a holding line or news), and whether what was heard asks for anything."""
import re

from constants.profiles import OwnerConfig as owner_config
from services.repeats.SpokenLineService import words

# A line made only of these asks for nothing, so it never moves the point answers are checked from;
# it is still the speaker talking, so Guard.calls keeps it and a greeting may answer it.
_NOT_ASKING = set("sunday hey hi hello oh ohh um umm uh uhh hmm hm mm mmm mhm ah ahh er erm yo so well like huh".split())


def has_content(heard: str) -> bool:
    """Whether what the speaker said asks for anything: anything beyond the wake word and sounds."""
    return any(w not in _NOT_ASKING for w in words(heard))


_NAMES = tuple(dict.fromkeys(w for w in (str(owner_config.get("user.name", "")).split()[:1]
                                          + str(owner_config.get("assistant.name", "Sunday")).split()[:1])
                              for w in [w.lower()] if w))
_GREETING_LEAD = set("yes yeah yep yup hi hey hello sure okay ok oh right alright so well mhm".split()) | set(_NAMES)
_GREETINGS = {" ".join(words(p)) for p in """i'm here|i'm still here|still here|right here|here|i'm listening|listening|
i'm all ears|all ears|what do you need|what do you need me to do|what can i do for you|what can i help with|
what can i help you with|how can i help|how can i help you|how can i help you today|what's up|what is it|
what would you like|what would you like me to do|what do you want|what else|anything else|is there anything else|
what else can i do for you|anything else i can help with|anything else you need|go ahead|go on|i'm ready|
ready when you are|you called|you rang|did you need something|do you need something|need something|
what did you need|what can i do|at your service|talk to me|i'm back|i'm here for you|yes i'm here""".split("|")}


def is_greeting(text: str) -> bool:
    """A line that only says Sunday is here or invites the speaker to talk: "I'm here", "What do you
    need?", "Yes?", "Hey, go ahead". "Yes." answering a question is not one."""
    parts = [p for p in re.split(r"[,.;:!?—-]+\s*", text or "") if p.strip()]
    if not parts:
        return False
    for i, part in enumerate(parts):
        ws = words(part)
        lead = []
        while ws and ws[0] in _GREETING_LEAD:
            lead.append(ws.pop(0))
        while ws and ws[-1] in _NAMES:
            ws.pop()
        if ws:
            if " ".join(ws) not in _GREETINGS:
                return False
        elif not (text.rstrip().endswith("?") or {"hi", "hey", "hello"} & set(lead)
                  or len(parts) > 1 and lead):
            return False
    return True


# A holding line says only that the answer is not here yet: it answers nothing, so being asked
# again does not make it new. Each shape is matched against a whole clause, in the compared form
# ("I'm" is "i am", "one" is "1"), so a line that names anything of its own is never one of them.
_HOLD_LEAD = set("and so but okay ok well oh right alright now then also".split())
_HOLDING_SHAPES = [
    # still at it
    r"(?:i am |we are )?still (?:checking|looking|working|digging|going|running|waiting|at it|on it"
    r"|on that|on this)(?:(?: on| into| through| for| at)? (?:that|it|this|them|those))?(?: 1)?",
    r"(?:i am )?(?:checking|looking|working) on (?:that|it|this)(?: 1)?(?: (?:now|still))?",
    # nothing to give yet
    r"(?:i )?(?:do not|cannot) (?:have|give you) (?:a |an |the )?"
    r"(?:straight |clear |real |firm |full |good )?(?:answer|read|verdict|result|number)"
    r"(?:(?: on| for)? (?:that|it|this|you))?(?: yet)?",
    r"(?:i have )?(?:no|nothing) (?:word |answer |news |result )?(?:back )?yet",
    r"(?:there is |i have )?(?:no|not) (?:word|answer|news|result) (?:back )?yet",
    # the promise to come back with it
    r"(?:i will|i am going to) (?:tell|let) you (?:know )?(?:as soon as|the moment|the second|when"
    r"|once) (?:it|i|that|they) (?:comes? back|come back|know|hear|hears? back|have it|has it"
    r"|lands?|is done|are done|finish(?:es)?|turns? up)",
    r"(?:i will|i am going to) (?:come|get) back to you(?:(?: on| about)? (?:that|it|this))?(?: 1)?",
    # it is still out there
    r"(?:it|that|this) is still (?:running|going|working|out|open)",
    r"(?:i am )?(?:waiting|hanging) on (?:it|that|them|a reply|an answer|the result)",
    # asking for a moment
    r"(?:just )?give me (?:a|1) (?:minute|moment|second|sec|bit)(?:(?: on| with)? (?:that|it|this))?(?: 1)?",
    r"(?:that|this)(?: 1)? is taking (?:a (?:minute|moment|bit|while)"
    r"|longer than (?:i |we )?(?:would like|expected|thought))",
]
_HOLDING = re.compile("|".join(f"(?:{shape})" for shape in _HOLDING_SHAPES))


def is_holding(text: str) -> bool:
    """A line that only says the answer is not here yet: "Still checking on that", "I don't have a
    straight answer for that yet", "I'll tell you the moment it comes back". Every clause of it must
    be nothing but the wait, so "Still checking the 401 schedule" carries news and is not one."""
    parts = [p for p in re.split(r"[,.;:!?\u2014-]+\s*", text or "") if p.strip()]
    if not parts:
        return False
    for part in parts:
        ws = words(part)
        while ws and ws[0] in _HOLD_LEAD:
            ws.pop(0)
        if not ws or not _HOLDING.fullmatch(" ".join(ws)):
            return False
    return True


def kind_of(text: str) -> str:
    """What one line said aloud is: a greeting, a holding line that says the answer is not here
    yet, or content that carries news. Every path that records or vets a line decides it here."""
    return "greeting" if is_greeting(text) else "holding" if is_holding(text) else "content"
