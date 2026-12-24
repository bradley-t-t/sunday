"""The words of a stop, a correction and a new request, and what a transcript is by those words alone."""

import re

from utils.texts.TextUtility import sentences

_LEAD = r"^(?:(?:hey|okay|ok|oh|um|uh|so|sunday|please|no|dude|god|jesus|bro|yo|just)[,.!]?\s+)*"
_TAIL = r"(?:[,.!]?\s+(?:it|that|this|there|now|please|sunday|for (?:a|one) (?:sec(?:ond)?|minute|moment)|" \
        r"a (?:sec(?:ond)?|minute|moment)|one (?:sec(?:ond)?|minute|moment)|talking|speaking|right there))*[.!?]*$"
_STOPS = (r"stop|stop it|quiet|be quiet|quiet down|shut up|hush|hold on|hold up|hang on|wait|wait up|pause|"
          r"never ?mind|nevermind|forget it|cancel|cancel that|enough|that's enough|that is enough|"
          r"mute|go mute|okay stop|ok stop|no stop|stop stop|"
          # however it is said: "shut the fuck up", "stop fucking talking", "fuck off", "STFU"
          r"shut (?:the (?:fuck|hell|heck) |the f |your mouth )?up|shut it|shush|shh+|silence|zip it|"
          r"stop (?:fucking |the fuck |bloody )?(?:talking|speaking|it)|(?:just |please )?stop(?: (?:fucking|now))?|"
          r"fuck off|fucking stop|stfu|be quiet (?:already|now)|quiet (?:already|now)|go away|"
          r"(?:i said |i told you to )(?:stop|shut up|be quiet|shut the fuck up)")
# The whole utterance is a stop: silence, nothing to answer.
STOP = re.compile(_LEAD + r"(?:" + _STOPS + r")" + _TAIL, re.I)
# Begins with a stop word and goes on: usually "hold on, what's ...", sometimes "cancel the
# 3 o'clock". Unclear, so the judge decides.
STOP_LEAD = re.compile(_LEAD + r"(?:stop|quiet|shut up|hold on|hold up|hang on|wait|pause|never ?mind|nevermind|"
                       r"forget (?:it|that)|cancel|enough)\b", re.I)
# A stop that is safe to act on from a partial transcript, before the speaker has finished:
# these words never begin a separate request.
EARLY_STOP = re.compile(_LEAD + r"(?:stop|stop it|stop talking|quiet|be quiet|shut up|hush|hold on|hold up|"
                        r"hang on|wait|never ?mind|nevermind|enough|that's enough|"
                        r"shut (?:the (?:fuck|hell|heck) )?up|stop (?:fucking )?talking|fuck off|stfu|shush|silence)[.!]?$", re.I)
# Safe to act on from a partial transcript of words heard with no wake word: none of these
# begins something said to somebody else. "Wait" and "hold on" can, so they wait for the end.
PLAIN_STOP = re.compile(_LEAD + r"(?:stop|stop it|stop talking|quiet|be quiet|shut up|hush|that's enough|"
                        r"shut (?:the (?:fuck|hell|heck) )?up|stop (?:fucking )?talking|fuck off|stfu|shush)[.!]?$", re.I)
# Nothing but an acknowledgement or a noise: with no wake word, never worth asking the judge about.
ACK_ONLY = re.compile(r"^(?:(?:yeah|yes|yep|yup|okay|ok|uh huh|mhm+|mm+|hmm+|hm|right|sure|cool|nice|great|thanks|"
                      r"thank you|got it|alright|all right|oh|ah|uh|um|wow|really|interesting|no|nope|huh|haha|ha)"
                      r"[,.!?]?\s*)+$", re.I)
# A correction of what is being said.
REDIRECT = re.compile(
    _LEAD + r"(?:no|nope|nah)?[,.!]?\s*(?:"
    r"i (?:meant|mean|said|asked|wanted|was asking|didn'?t (?:say|ask|mean))|"
    r"not (?:that|this|the) (?:one|site|thing|file|email|meeting|person|place|project)|"
    r"not that\b|not what i (?:asked|said|meant|wanted)|that'?s not (?:what|it|right|the)|"
    r"that'?s (?:wrong|incorrect)|you'?re wrong|wrong (?:one|site|thing|file|email|person|place|project|day|time|"
    r"meeting|answer|person|number|name)|(?:the )?other one|instead|actually,? (?:i|no|not|the)|"
    r"you misheard|you heard (?:me )?wrong|that'?s not what)", re.I)
# Words that can mean a correction rather than asking something new.
CORRECTION_CUE = re.compile(r"\b(?:no|nope|not|wrong|meant|mean|instead|other|actually|rather|that one|didn'?t|"
                            r"said|incorrect|misheard|i asked|stop|wait|hold|cancel|never ?mind|enough|quiet)\b", re.I)
NEW_ASK = re.compile(
    _LEAD + r"(?:also|and|oh and|one more thing|another thing|after that|when you'?re done|then)?[,]?\s*"
    r"(?:what|what'?s|when|when'?s|where|where'?s|who|who'?s|why|how|how'?s|which|is|are|was|were|do|does|did|"
    r"can you|could you|would you|will you|can i|should i|"
    r"tell me|remind me|set|add|send|text|call|email|check|look up|find|play|turn|open|show|give me|"
    r"what about|how about|let me know|put|schedule|book|make|create|write|read)\b", re.I)


def is_request(text: str) -> bool:
    """A question or a request in its own right, whatever words it shares with Sunday's."""
    t = " ".join(text.split())
    return bool(NEW_ASK.match(t) or t.rstrip().endswith("?"))


def may_want_sunday(text: str) -> bool:
    """Words heard with no wake word that could be telling Sunday to stop or correcting it:
    worth turning it down for while they are decided. Anything else is not."""
    parts = sentences(text)
    return any(STOP.match(p) or PLAIN_STOP.match(p) or STOP_LEAD.match(p) for p in parts) or bool(REDIRECT.search(text))


def regex_decision(heard: str):
    """("stop"|"redirect"|"continue", reason) from the words alone, or None if unclear."""
    text = " ".join(heard.split())
    if not text:
        return "continue", "nothing heard"
    if STOP.match(text):
        return "stop", "explicit stop"
    if REDIRECT.search(text):
        return "redirect", "correction of what was being said"
    if STOP_LEAD.match(text):
        return None
    if NEW_ASK.match(text) and not CORRECTION_CUE.search(text) and len(text.split()) >= 3:
        return "continue", "a new, separate request"
    return None


def has_cue(text: str) -> bool:
    """Plain words of a correction: without one, nothing said is taken as one."""
    return bool(REDIRECT.search(text) or CORRECTION_CUE.search(text))


def go_on(reason: str) -> dict:
    """A barge-in decision made by code: what was being said goes on at full volume."""
    return {"decision": "continue", "reason": reason, "by": "code", "ms": 0}
