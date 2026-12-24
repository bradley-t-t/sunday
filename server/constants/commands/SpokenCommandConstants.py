"""How the commands Sunday acts on itself are said: mute, stop, the voice and the overlay."""

import re

MUTE_SAID = re.compile(r"^(?:hey )?(?:sunday[,.!]? )?(?:please )?(?:mute|go mute|be muted)"
                       r"(?: (?:the|your) (?:microphone|mic)| (?:the |your )?(?:microphone|mic)| yourself)?(?: please)?[.!]?$", re.I)
UNMUTE_SAID = re.compile(r"\bun-?mute\b|\bunmuted\b", re.I)
# "Sunday, use ElevenLabs" / "Sunday, switch to the normal voice". The recognizer writes the
# name several ways: ElevenLabs, Eleven Labs, 11 Labs, eleven lab.
_EL = r"(?:eleven|11)[ -]?labs?"
_PRE = r"^(?:hey )?(?:sunday[,.!]? )?(?:please |okay,? |ok,? )?(?:can you |could you )?"
_POST = r"(?: (?:now|instead|again))?(?: please)?[.!?]?$"
ELEVEN_ON_SAID = re.compile(
    _PRE + r"(?:use|switch(?:ed)? to|change(?:d)? to|go to|turn(?:ed)? on|switch(?:ed)? on|enable|try) (?:the |your )?" + _EL
    + r"(?: voice| mode)?" + _POST, re.I)
ELEVEN_OFF_SAID = re.compile(
    _PRE + r"(?:(?:use|switch(?:ed)?(?: back)? to|change(?:d)?(?: back)? to|go back to|back to|go to) "
    r"(?:the |your |my )?(?:normal|regular|usual|old|local|default|original|own|kokoro) voice"
    r"|(?:turn(?:ed)? off|switch(?:ed)? off|disable|stop using) (?:the )?" + _EL + r"(?: voice| mode)?)" + _POST, re.I)
# "Sunday, turn the overlay off" / "overlay on": the popup on the Windows computer. It goes
# dark there, or comes back, even over a game, until it is turned off or the game ends.
_OVL = (r"(?:the |your |my |sunday'?s )?(?:windows |computer |pc |desktop |screen )?(?:overlay|over ?lay|pop-? ?up)"
        r"(?: on (?:the |my )?(?:windows|windows computer|pc|computer|desktop|screen))?")
_SET = r"(?:turn(?:ed)?|switch(?:ed)?|put|set)"
_WHERE = r"(?: on (?:the |my )?(?:windows|windows computer|pc|computer|desktop|screen))?"
OVERLAY_ON_SAID = re.compile(
    _PRE + r"(?:" + _SET + r" (?:back )?on " + _OVL + r"|" + _SET + r" " + _OVL + r" (?:back )?on"
    r"|(?:show|enable|unhide|bring back) " + _OVL + r"|bring " + _OVL + r" back|" + _OVL + r" (?:back )?on)"
    + _WHERE + r",?" + _POST, re.I)
OVERLAY_OFF_SAID = re.compile(
    _PRE + r"(?:" + _SET + r" off " + _OVL + r"|" + _SET + r" " + _OVL + r" off|(?:hide|disable) " + _OVL
    + r"|" + _OVL + r" off)" + _WHERE + r",?" + _POST, re.I)
STOP_SAID = re.compile(r"^(?:hey )?(?:sunday[,.!]? )?(?:stop|stop (?:it|that|talking)|quiet|be quiet|shut up|"
                       r"that's enough|enough)(?: please)?[.!]?$", re.I)
