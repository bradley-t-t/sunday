"""The connected devices: who is here, what is playing, what the open ears heard, and who answers."""

import asyncio
import re
import time
from pathlib import Path
import numpy as np
from services.barge_ins import BargeInService as bargein
from services.utterances import NonspeechService as nonspeech
from constants.voices.VoiceConfig import AT_IT_NOW, CUBE_EAR_TAIL, EAR_CUBE_LISTENING, EAR_FIRE_LAG, log, RATE, spawn


def at_it_now(c) -> bool:
    """The speaker is at this computer now: its ear, at home, typed or pointed at within AT_IT_NOW."""
    return bool(c.ear) and not c.away and c.is_open() and time.time() - c.used_at < AT_IT_NOW


cubes: set = set()
orphans: dict = {}       # device -> its dropped connection, waiting RESUME_WAIT for it to come back
viewers: set = set()
sounding: dict = {}      # qid -> how many cubes are still playing its reply
TRIGGER_SAID = re.compile(r"\b(sunday|stop)\b")
SUNDAY_FIRST = re.compile(r"^\W*(?:(?:hey|okay|ok|oh|um|uh|so|yo)[,.!]?\s+)?sunday\b", re.I)
over_live: dict = {}     # id -> what an open ear is following or deciding
over_claims: list = []   # (segment id, start, end, device) of what the open ears have acted on


OVER_SAVED = Path("/tmp/over")   # the service's private /tmp: gone when it stops


def keep_over(audio: np.ndarray, device: str, heard: str, name: str = ""):
    """The last few stretches the open ears heard, and the last whole stretch of each
    device's open ear, for tuning; never kept past a restart."""
    try:
        import soundfile
        OVER_SAVED.mkdir(exist_ok=True)
        stem = OVER_SAVED / f"{name or time.strftime('%H%M%S')}-{device}"
        soundfile.write(stem.with_suffix(".wav"), audio, RATE)
        stem.with_suffix(".txt").write_text(heard)
        for old in sorted(OVER_SAVED.glob("*.wav"))[:-30]:
            old.unlink(missing_ok=True)
            old.with_suffix(".txt").unlink(missing_ok=True)
    except (ImportError, OSError, RuntimeError) as e:
        log.warning("what the open ear heard could not be saved: %s: %s", type(e).__name__, e)
    except Exception:
        log.exception("what the open ear heard could not be saved")


def said_to_sunday(text: str) -> str:
    """What the speaker said from the first sentence that starts with Sunday's name, or ""."""
    parts = bargein.sentences(text)
    for i, part in enumerate(parts):
        if SUNDAY_FIRST.match(part):
            return " ".join(parts[i:])
    return ""


def words_past_name(text: str, scored: list | None = None) -> bool:
    """Real words in a transcript besides its name: "Sunday." on its own asks for nothing."""
    rest = [w for w in nonspeech.words(text) if not nonspeech.SUNDAY_LIKE.match(w)]
    sure = [(w, c) for w, c in (scored or []) if not nonspeech.SUNDAY_LIKE.match(w)]
    return bool(rest) and not nonspeech.junk(" ".join(rest), sure or None)


def said_around(devices: list, a: float, b: float) -> str:
    """What these devices were playing between a and b, by the clock their speech was sent on."""
    return " ".join(text for d in devices for start, end, text in list(d.live().timeline) if end >= a and start <= b)


def over_claim(seg: dict, dev) -> bool:
    """One stretch of the speaker's speech is acted on once, by whichever device's open ear decided it first."""
    now = time.monotonic()
    over_claims[:] = [c for c in over_claims if now - c[2] < 30]
    t1 = seg["t1"] if seg["ended_at"] else now
    for sid, a, b, d in over_claims:
        if sid == id(seg):
            return True
        if d is not dev and a < t1 + 0.5 and seg["t0"] < b + 0.5:
            return False
    over_claims.append((id(seg), seg["t0"], t1, dev))
    return True


def over_woken():
    """A wake (its word, or a follow-up window) takes over: what the open ears are following
    is the speaker's question to it now, not something said over it. Each is still read to its end,
    for a plain stop only: the words before the wake are not the wake's to hear (a stop can
    set the wake word off itself), and a stop is the same whoever acts on it. Each gives
    back the volume it took unless the wake's barge-in holds it."""
    for c in list(cubes):
        seg = c.over_seg
        if seg is not None and not seg["dropped"] and not seg["ignore"]:
            seg["gated"] = "a wake took it over"
            if seg["ducked"]:
                asyncio.get_running_loop().call_later(
                    1.0, lambda c=c, seg=seg: spawn(c.over_release(seg)))


class Arbiter:
    """Which device takes a wake that both a cube and the Mac heard (cube_yields, ear_wake)."""
    cube_woke = asyncio.Event()
    cube_woke_at = -1e9
    ear_went = asyncio.Event()  # a Mac went ahead (ear_cleared_at)
    cube_waiting = 0            # cube wakes waiting on a Mac the speaker is at
    ear_cleared_at = -1e9
    ear_dev = None              # the Mac connection that last went ahead


arb = Arbiter()


def others_saying_trigger(me) -> bool:
    now = time.monotonic()
    return any(c is not me and c.trigger_until > now for c in cubes)


def home_cubes() -> list:
    """The cubes connected now (newest connection each) whose mute button is off."""
    return [c for c in speakers() if not c.ear and not c.hw_muted and c.is_open()]


def cubes_hearing(at: float | None = None) -> list:
    """Home cubes whose own voice the Mac could have heard as a wake that arrived at `at`
    (now by default): connected, not muted by the button, and audible in the room as the cube
    reports it - playing, or quiet for less than EAR_FIRE_LAG, its echo tail included. While
    one is, a Mac wake stands down. Once it has gone quiet the Mac's wake is the speaker's, and the
    usual wait for the cube to report the same wake decides. A cube that has never reported
    goes by the clock here: open ear on, speech being sent, or playback not yet over plus
    the ear tail."""
    now = time.monotonic()
    at = now if at is None else at
    return [c for c in home_cubes()
            if ((c.sounding or at - c.heard_until < EAR_FIRE_LAG) if c.sounding is not None
                else (c.over_vad is not None or c.voice.locked() or now < c.play_until + CUBE_EAR_TAIL))]


def cubes_listening(at: float | None = None) -> list:
    """Home cubes already taking down what the speaker says: connected, not muted by the button, with a
    listen open that the speaker's words have cleared, or that its name opened less than
    EAR_CUBE_LISTENING before `at` (now by default) and that is still waiting for them. While
    one is, a Mac wake stands down: the speaker is in that cube's hearing, and its mic is open."""
    at = time.monotonic() if at is None else at
    return [c for c in home_cubes() if c.vad is not None
            and (c.words_ok or (c.named and at - c.listen_started < EAR_CUBE_LISTENING))]


def said_lately(since: float, listener=None, own_after: float | None = None) -> str:
    """What every device has played that was still playing at `since` or began after it, up
    to now, oldest first, by the clock its speech was sent on. With own_after, what the
    listening device itself had finished playing by then is left out: a device woken while
    quiet, or opening a follow-up window once its playback is over, cannot have heard it, and
    the speaker's answer to its own offer or question repeats its words."""
    now = time.monotonic()
    mine = listener.live().timeline if listener is not None else None
    seen, out = set(), []
    for d in list(cubes) + list(orphans.values()):
        tl = d.live().timeline
        if id(tl) in seen:
            continue
        seen.add(id(tl))
        for start, end, text in list(tl):
            if end < since or start > now:
                continue
            if own_after is not None and tl is mine and end < own_after:
                continue
            out.append((start, text))
    return " ".join(t for _, t in sorted(out, key=lambda x: x[0]))


def others_listening(me) -> bool:
    """Another device in the room has its mic open. Its mic has no reference for this
    one's speaker, so anything said now is heard there as the speaker asking it."""
    return any(c is not me and c.vad is not None and not c.away and not c.hw_muted
               for c in speakers())


computers: dict = {}   # popup connection -> (machine, sound playing)


def computer_playing() -> bool:
    return any(playing for _, playing in computers.values())


def playing_machines() -> list:
    return sorted({m for m, playing in computers.values() if playing})


overlays: dict = {}   # popup connection -> its overlay switch, from the Windows popup


def set_overlay_state(ws, d: dict):
    state = {"machine": str(d.get("machine", "computer"))[:40], "shown": bool(d.get("shown")),
             "game": str(d.get("game") or "")[:80] or None, "off": bool(d.get("off")), "game_on": bool(d.get("gameOn"))}
    if overlays.get(ws) != state:
        log.info("overlay on %s: %s%s", state["machine"], "shown" if state["shown"] else "hidden",
                 f" ({state['game']} running)" if state["game"] else "")
    overlays[ws] = state


def overlay_line(on: bool) -> str:
    """The few words that answer "overlay on" or "overlay off", from what the Windows popup
    last reported, before the switch reaches it."""
    pcs = list(overlays.values())
    if not pcs:
        return "The Windows computer isn't connected, so there's no overlay there to change."
    game = any(p["game"] for p in pcs)
    if all(p["shown"] == on for p in pcs) and not (not on and game):
        return "The overlay's already " + ("on." if on else "off.")
    if on:
        return "Okay, the overlay's on over your game until it ends." if game else "Okay, the overlay's back on."
    return "Okay, the overlay's off." + ("" if game else " It stays off until you turn it back on.")


def tell_computer_audio():
    """Every device hears whether a computer plays, and which: the Mac ear listens through
    voice processing only while its own Mac does."""
    for cube in list(cubes):
        spawn(cube.send(type="computer_audio", playing=computer_playing(), machines=playing_machines()))


def set_computer_audio(ws, machine: str, playing: bool):
    old = computers.get(ws)
    computers[ws] = (machine, playing)
    if not old or old[1] != playing:
        log.info("computer audio: %s %s", machine, "playing" if playing else "quiet")
        tell_computer_audio()


def light_on() -> bool:
    """Whether any cube's ring is lit."""
    return any(c.light for c in cubes if not c.ear)


def speakers() -> list:
    """The newest connection from each cube, and a cube whose link has just dropped:
    what it is sent waits for it to come back."""
    newest = {}
    for c in cubes:
        if c.device not in newest or c.connected_at > newest[c.device].connected_at:
            newest[c.device] = c
    for device, c in orphans.items():
        newest.setdefault(device, c)
    return list(newest.values())
