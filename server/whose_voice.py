"""Whose voice it is, and whether the words were said to Sunday."""

import asyncio
import base64
import re
import time
import numpy as np
import claude_cli
import history
import talk
from voice_config import (
    AUDIO_GATE, DATA, DIRECTED_MODEL, FILLER, FOLLOWED_UP, GATE_CLASSIFY, GATE_MIN_WORDS, log, OWN_PLAYBACK_DB,
    SESSION_IDLE, spawn, SPEAKER, SPEAKER_AT_IT, SPEAKER_BARGE_SLACK, SPEAKER_NOT_HIS)
from voice_models import HEAVY, notes, voiceprint
from cube_registry import at_it_now, cubes


def stamped(question: str) -> str:
    """A message as the sessions get it: the day and time in brackets in front."""
    return f"[{time.strftime('%A %-I:%M %p')}] {question}"


def turns_since(seconds: float) -> list:
    """The turns of the last `seconds`, oldest first, as (when, role, text)."""
    return notes.since(seconds)


def just_before(heard: str) -> str:
    """The exchanges just before his question, for the speech gate."""
    return history.just_before(turns_since(history.WITHIN)[-24:], heard)


class Gatekeeper:
    """The directed judge: whether a transcript was said to the assistant or picked up from the
    room, while a computer is playing sound and before the words of a wake chime, light or show
    anything. Every verdict is made fresh, on a spare process of its own."""

    PROMPT = (
        "You screen what a home voice assistant's microphone picked up: right after it spoke, or "
        "while a nearby computer was playing audio (videos, stories, music, calls). Answer "
        "DIRECTED if the transcript reads like a person talking to their assistant: a question, a "
        "request, an instruction, an answer, or a correction in a conversation with it. A "
        "question or an instruction put to \"you\" about work being done, how far along it is, or "
        "what happens next is DIRECTED, however plain it sounds and with nothing shown before it: "
        "the assistant is the one being asked. Answer OVERHEARD when the words have nobody in the "
        "room to be said to, or are said to someone else: narration, lyrics, a broadcast, a "
        "scripted line, the person talking to someone else in the room or on a call, or two other "
        "people talking to each other. When you are shown what the assistant itself just said, "
        "anything that answers it, accepts it, refuses it, repeats its own wording back or argues "
        "with it is DIRECTED, however short and blunt it sounds. Only the one word."
    )

    IDLE = ("(The assistant listens all the time and has said nothing lately, so most of what it hears "
            "is people talking to each other or on the phone. DIRECTED only when the words plainly ask it "
            "something or tell it to do something nobody else there would be asked: they name it, or ask "
            "for the time, the weather, a fact, a timer, his schedule or messages, a message sent, "
            "something on his computer, in his business or his truck, or work done. A question or request "
            "that fits a person in the room or on a call is OVERHEARD.)")

    def __init__(self):
        self.spares = claude_cli.Spares.judge(DIRECTED_MODEL, self.PROMPT, max_age=SESSION_IDLE, cwd=str(DATA))

    async def start(self):
        await self.spares.fill()

    async def directed(self, text: str, said_last: str = "", idle: bool = False, his_last: str = ""):
        """True, False, or None when it can't say. idle: heard by always listening, not in a
        window it opened; his_last: what he last asked it, lately, for words that carry on from
        it before it has answered."""
        if not idle:
            asked = f"The assistant just said: {said_last}\n\nTranscript: {text}" if said_last else f"Transcript: {text}"
        elif said_last or his_last:
            asked = "\n\n".join(([f"He asked the assistant a moment ago: {his_last}"] if his_last else [])
                                 + ([f"The assistant just said: {said_last}"] if said_last else [])
                                 + ["(It listens all the time. Words that carry on from that conversation are "
                                    "DIRECTED, however short; anything else is judged as below.)", f"Transcript: {text}"])
        else:
            asked = f"{self.IDLE}\n\nTranscript: {text}"
        out = await self.spares.ask(stamped(asked))
        verdict = True if "OVERHEARD" not in out.upper() and "DIRECTED" in out.upper() else \
            False if "OVERHEARD" in out.upper() else None
        log.info("audio gate verdict %s (%r) for: %s", verdict, out.strip()[:40], text[:80])
        return verdict


gatekeeper = Gatekeeper()


def last_said(within: float = 150.0) -> str:
    """Sunday's own last words, a reply or something said on its own, while they are recent
    enough that the next thing the mic picks up is probably an answer to them. The gate
    judges a lone transcript, and a short answer to a question Sunday asked reads like a
    fragment without it."""
    return history.last_said(turns_since(within))


def last_asked(within: float = 120.0) -> str:
    """What he last said to Sunday, while recent: always listening's judge reads words that
    carry on from it as said to Sunday, even before Sunday has answered."""
    for _, role, text in reversed(turns_since(within)):
        if role == "user":
            return (text or "")[-300:]
    return ""


async def not_for_sunday(heard: str, followup: bool, playing: bool) -> str:
    """Why this transcript should be dropped rather than answered, or "" to answer it."""
    words = re.findall(r"[a-z0-9']+", heard.lower())
    if followup and words and all(w in FILLER for w in words):
        return "filler in the follow-up window"
    if not (AUDIO_GATE and playing):
        return ""
    if "sunday" in words:
        return ""
    if all(w in FILLER for w in words):
        return "filler while computer audio playing"
    if len(words) < GATE_MIN_WORDS:
        return f"under {GATE_MIN_WORDS} words while computer audio playing"
    if GATE_CLASSIFY:
        try:
            verdict = await asyncio.wait_for(gatekeeper.directed(heard, last_said()), 6)
        except (asyncio.TimeoutError, RuntimeError, OSError) as e:
            log.info("audio gate check failed (%s); answering", e)
            verdict = None
        except Exception as e:
            log.warning("audio gate check failed (%s); answering", e, exc_info=True)
            verdict = None
        if verdict is False:
            return "not said to Sunday while computer audio playing"
    return ""


speaker_last: dict = {}        # the last decision, for /health
passive: dict = {}             # his last answered turn, kept as a sample once he follows it up


def decode_pcm(b64) -> np.ndarray | None:
    """16 kHz s16le mono sent as base64, as float samples."""
    if not b64:
        return None
    try:
        raw = base64.b64decode(b64)
        return talk.pcm_float(raw[: len(raw) // 2 * 2])
    except (ValueError, TypeError):
        return None


def own_playback(info: dict | None) -> bool:
    """The cube's echo report: it was playing, and what its mic heard at the wake left no more
    residual after echo cancellation than its own voice does. Its own speaker said "Sunday"."""
    e = (info or {}).get("echo") or {}
    return bool(e.get("playing")) and e.get("excess_db") is not None and float(e["excess_db"]) < OWN_PLAYBACK_DB


async def speaker_score(audio) -> dict:
    """The speaker check on one stretch, off the event loop. Never raises."""
    if not SPEAKER or audio is None or not len(audio):
        return {"score": None, "verdict": "off", "speech_s": 0.0, "ms": 0, "emb": None}
    try:
        def check():
            with HEAVY:
                return voiceprint.check(audio)
        return await asyncio.get_running_loop().run_in_executor(None, check)
    except Exception as e:
        log.exception("speaker check failed")
        return {"score": None, "verdict": "error", "speech_s": 0.0, "ms": 0, "emb": None, "error": str(e)[:120]}


def speaker_action(spk: dict, barge: bool = False, playback: bool = False) -> tuple:
    """("pass" | "borderline" | "reject", why) for a scored stretch: what enforcing does with it.
    Anything the check cannot score passes; too little speech is borderline, never a reject."""
    v = spk.get("verdict")
    st = voiceprint.state
    if v == "accept":
        return "pass", "his voice"
    if playback and v in ("reject", "borderline", "short"):
        # Never on its own: his voice from across the room is no louder than its own residual.
        return "reject", "its own playback: no more than its own voice's residual, and not plainly his voice"
    if v in ("off", "error", "unknown", None):
        return "pass", f"no voiceprint verdict ({v})"
    sc, rej, acc = spk["score"], st.get("reject"), st.get("accept")
    if v == "short":
        return "borderline", f"{spk.get('speech_s', 0):.1f} s of speech is too little to tell"
    if v == "reject":
        if barge and sc >= rej - SPEAKER_BARGE_SLACK:
            return "borderline", f"{sc:.2f} under {rej:.2f}, heard over its own voice"
        return "reject", f"{sc:.2f} under {rej:.2f}: not his voice"
    return "borderline", f"{sc:.2f} between {rej:.2f} and {acc:.2f}"


def not_his_line(dev=None) -> float:
    """Under this a voice is plainly someone else's: SPEAKER_NOT_HIS, or SPEAKER_AT_IT on the
    computer he is at now."""
    return SPEAKER_AT_IT if dev is not None and at_it_now(dev) else SPEAKER_NOT_HIS


def words_decide(spk: dict, dev=None) -> bool:
    """A voice under the line that is not plainly someone else's (not_his_line): what was
    said decides, as for a borderline score, rather than the voice alone."""
    sc = spk.get("score")
    return sc is not None and sc >= not_his_line(dev)


def speaker_log(kind: str, device: str, qid, spk: dict, action: str, why: str, done: str, text: str = "",
                extra: dict | None = None) -> dict:
    """One line per decision, with the score, and the same as a dict for the speech log."""
    rec = {"score": spk.get("score"), "verdict": spk.get("verdict"), "action": action, "why": why,
           "mode": voiceprint.state.get("mode"), "reject_at": voiceprint.state.get("reject"),
           "accept_at": voiceprint.state.get("accept"), "speech_s": spk.get("speech_s"), "ms": spk.get("ms"),
           "done": done, **(extra or {})}
    log.info("speaker check %s on %s: score %s, %s, %s (%s) -> %s [%s, %.1f s of speech, %d ms]%s", kind, device,
             "none" if spk.get("score") is None else f"{spk['score']:.3f}", spk.get("verdict"), action, why, done,
             rec["mode"], spk.get("speech_s") or 0.0, spk.get("ms") or 0,
             f": {' '.join(text.split())[:90]}" if text else "")
    speaker_last.clear()
    speaker_last.update({"at": time.time(), "kind": kind, "device": device, "qid": qid, "text": text[:120], **rec})
    return rec


directed_asked: dict = {}     # the words lately put to the judge: when, and its verdict on them


async def directed(heard: str, idle: bool = False) -> bool | None:
    """The directed-or-overheard judge on a transcript: was it said to Sunday? The same words
    asked again within half a minute (while he spoke, then once he stopped) are judged once.
    idle: heard by always listening, with no wake word and no window opened for it."""
    async def ask():
        try:
            return await asyncio.wait_for(gatekeeper.directed(heard, last_said(), idle, last_asked() if idle else ""), 6)
        except (asyncio.TimeoutError, RuntimeError, OSError) as e:
            log.info("directed check failed (%s)", e)
            return None
        except Exception as e:
            log.warning("directed check failed (%s)", e, exc_info=True)
            return None
    now, key = time.monotonic(), ("idle " if idle else "") + " ".join(heard.lower().split())
    for k in [k for k, (at, _) in directed_asked.items() if now - at > 30]:
        del directed_asked[k]
    if key not in directed_asked:
        directed_asked[key] = (now, asyncio.ensure_future(ask()))
    return await asyncio.shield(directed_asked[key][1])


def mode_changed(before: str):
    """The voiceprint switched mode by itself: tell every device whether to hold its chime."""
    now = voiceprint.state.get("mode")
    if now == before:
        return
    st = voiceprint.state
    log.info("speaker check: now %s (%s; reject under %s, accept from %s, %d samples)", now, st.get("why"),
             st.get("reject"), st.get("accept"), len(voiceprint.samples))
    for c in list(cubes):
        spawn(c.send(type="verify", hold=voiceprint.enforcing and SPEAKER))


def keep_sample(spk: dict, meta: dict, source: str):
    before = voiceprint.state.get("mode")
    try:
        what = voiceprint.add_sample(spk.get("emb"), meta, source)
    except Exception:
        log.exception("could not keep a voice sample")
        return
    log.info("voiceprint: %s sample from %s (%s): %s", source, meta.get("device", "?"), meta.get("text", "")[:60], what)
    mode_changed(before)


def followed_up(heard_spk: dict):
    """A new turn of his: the answered turn before it, if recent, was his, so it is kept."""
    p = passive.pop("pending", None)
    if not p or time.time() - p["answered_at"] > FOLLOWED_UP or heard_spk.get("verdict") == "reject":
        return
    keep_sample(p["spk"], p["meta"], "passive")
