"""The words that switch the talk mode, turn always listening on or off, and open or end a conversation,
and the lines that answer a switch."""

import re

NAMES = {"local": "my own", "grok": "Grok", "elevenlabs": "ElevenLabs"}

_PRE = r"^(?:hey )?(?:sunday[,.!]? )?(?:please |okay,? |ok,? |alright,? )?(?:can you |could you |let's |lets )?"
_POST = r"(?:,? sunday)?(?: (?:now|instead|again|from now on|for now))?(?: please)?[.!?]?$"
_VERB = (r"(?:switch(?:ed)?(?: over| back)? to|change(?:d)?(?: back)? to|go(?: back)? to|move(?: back)? to|"
         r"use|try|talk (?:with|through|using|to)|run on|put (?:on|in))")
_GROK = r"(?:grok|groc|grock|grog|groq)"
_EL = r"(?:eleven|11)[ -]?labs?"
# What makes it the talk mode and not the voice: "the ElevenLabs voice" is the voice
# (SpokenCommandConstants.ELEVEN_ON_SAID); "the ElevenLabs agent" is who answers.
_KIND = r" (?:brain|agent|talk mode|talking mode|conversation mode|conversation|realtime|real time|real-time)"
MODE_SAID = {
    "grok": re.compile(_PRE + r"(?:" + _VERB + r" (?:the )?" + _GROK + r"(?:" + _KIND + r"| mode)?"
                       r"|" + _GROK + r"(?:" + _KIND + r"| mode)(?: on)?)" + _POST, re.I),
    "elevenlabs": re.compile(_PRE + r"(?:" + _VERB + r" (?:the |your )?" + _EL + _KIND
                             + r"|" + _EL + _KIND + r"(?: on)?)" + _POST, re.I),
    "local": re.compile(_PRE + r"(?:" + _VERB + r" (?:the |your )?(?:local|own|normal|regular|usual|default|claude)"
                        r"(?:" + _KIND + r"| mode| self)?|go local|local mode|be yourself again|"
                        r"stop (?:using|talking (?:with|through)) (?:" + _GROK + r"|(?:the )?" + _EL + r"(?:" + _KIND + r")?))"
                        + _POST, re.I),
}
# "That's all", "thanks Sunday", "bye": the conversation is over, and no window opens after the reply.
GOODBYE = re.compile(
    r"^(?:hey )?(?:sunday[,.!]? )?(?:(?:okay|ok|alright|cool|great|perfect|awesome|got it)[,.!]? )?"
    r"(?:(?:thanks?(?: you)?|cheers)(?: so much| a lot)?(?:,? sunday)?[,.!]? )?"
    r"(?:that(?:'?s| is) (?:all|it|everything)(?: for now)?|that will be all|that'?ll be all|(?:good ?)?bye(?:-bye)?(?: for now)?|"
    r"see (?:you|ya)(?: later)?|talk (?:to you )?(?:later|soon)|we'?re (?:done|good|all set)|i'?m (?:done|good|all set)|"
    r"nothing else|never ?mind|no,? (?:that'?s (?:all|it)|i'?m good|thanks?(?: you)?)|over and out|good ?night|later)"
    r"(?:,? sunday)?(?:,? thanks?(?: you)?)?[.!]?$"
    r"|^(?:(?:okay|ok|alright|cool|great|perfect)[,.!]? )?(?:thanks?(?: you)?|cheers)(?: so much| a lot)?(?:,? sunday)?[.!]?$",
    re.I)
# "Let's talk" and the phrases in TALK_SAID: a conversation from the first word, with the long windows.
TALK_SAID = re.compile(_PRE + r"(?:talk|chat|have a (?:chat|conversation)|i want to (?:talk|chat)|"
                       r"i (?:need|wanna) (?:to )?(?:talk|chat)|can we (?:talk|chat))(?: for a (?:minute|bit|second))?"
                       r"(?: with me)?" + _POST, re.I)

# "Always listen", "listen all the time", "stop listening all the time": whether it listens
# without its name.
_ALWAYS = r"(?:always listen(?:ing)?|listen(?:ing)? all the time|listen(?:ing)? without (?:your|the) name)"
ALWAYS_SAID = {
    True: re.compile(_PRE + r"(?:(?:turn on|start|go back to|switch (?:back )?to) )?" + _ALWAYS + r"(?: on)?(?: to me)?" + _POST, re.I),
    False: re.compile(_PRE + r"(?:(?:stop|turn off|quit|no more) " + _ALWAYS + r"|" + _ALWAYS + r" off|"
                      r"only (?:listen|answer|respond)(?: to me)? when i say (?:your name|sunday|the wake word)|"
                      r"wait (?:for|until i say) (?:your name|sunday|the wake word)|"
                      r"go back to (?:the wake word|waiting for your name))" + _POST, re.I),
}


def _plain(text: str) -> str:
    return " ".join((text or "").replace("’", "'").split())


def asked_mode(text: str) -> str:
    """The talk mode these words switch to, or ""."""
    plain = _plain(text)
    return next((m for m, rx in MODE_SAID.items() if rx.match(plain)), "")


def asked_always(text: str):
    """True or False when these words turn always listening on or off, else None."""
    plain = _plain(text)
    return next((on for on, rx in ALWAYS_SAID.items() if rx.match(plain)), None)


def always_line(on: bool, changed: bool) -> str:
    if on:
        return ("Okay, I'm listening all the time now. Just talk to me." if changed
                else "I'm already listening all the time.")
    return ("Okay, I'll wait for my name." if changed else "I'm already waiting for my name.")


def ends(text: str) -> bool:
    return bool(GOODBYE.match(_plain(text)))


def opens(text: str) -> bool:
    return bool(TALK_SAID.match(_plain(text)))


def switch_line(mode: str, changed: bool, why_not: str) -> str:
    """What is said on a switch: a few words, in the brain it switched to when it can be had."""
    if mode == "local":
        return "Okay, I'm answering on my own again." if changed else "I'm already answering on my own."
    name = NAMES[mode]
    if why_not:
        return (f"Okay, I've switched to {name}, but it isn't connecting yet, so I'll answer on my own until it does."
                if changed else f"I'm set to {name}, but it isn't connecting yet, so I'm answering on my own.")
    return f"Okay, you're talking to {name} now." if changed else f"You're already talking to {name}."
