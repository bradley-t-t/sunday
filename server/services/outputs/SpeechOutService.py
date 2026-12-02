"""What goes out: the speech log, the repeat guard, the late answers and the popup events."""

import asyncio
import itertools
import json
import re
import sys
import time
import websockets
from services.voices import ElevenTTSService as eleven_tts
from services.repeats import RepeatGuardService as repeats
from services.modes import TalkModeService as talk
from utils.texts.TextUtility import sentences
from utils.environments.EnvironmentUtility import env_float, env_int
from constants.voices.VoiceConfig import (
    AT_COMPUTER, DATA, HERE, LATE_HERE, LATE_KEEP, LATE_LISTEN_GRACE, LATE_QUIET, LATE_TRIES, LATE_TURN_WAIT, log,
    spawn, started_at)
from services.voices.VoiceModelService import notes, speakable
from services.devices.CubeRegistryService import cubes, speakers, viewers

# Who holds the conversation (TalkModeService.py): Sunday's own answer path ("local"), Grok, or an
# ElevenLabs agent; and whether the speaker and Sunday are in the middle of talking.
talk_mode = talk.Mode(DATA / "talk_mode.json", log)
talk_brains = {
    "grok": talk.Grok([sys.executable, str(HERE / "services" / "modes" / "TalkModeService.py"), "grok-token"], log,
                      gain=env_float("VOICE_GROK_GAIN", 1.0)),
    "elevenlabs": talk.Eleven(eleven_tts.KEY, DATA, eleven_tts.VOICE_ID, log, gain=eleven_tts.GAIN),
}


def open_ears() -> list:
    return [c for c in list(cubes) if c.ear and c.is_open()]


def he_is_away() -> bool:
    """Away from home: the computer used last is off the home network (its ear says, by the
    home router's address). With no ear connected, a cube means home."""
    ears = open_ears()
    return bool(ears) and max(ears, key=lambda e: e.used_at).away


def talk_note(text: str):
    """Something Sunday said in its own voice (a job's end, an announcement), told to the talk
    brain if one is open, so the conversation can carry on from it."""
    brain = talk_brains.get(talk_mode.mode)
    if brain is not None and brain.is_open() and text.strip():
        spawn(brain.note(text.strip()[:1500]))


_qids = itertools.count(1)
_seqs = itertools.count(1)   # every sentence sent to a cube, so a reconnect knows where to resume
_turns = itertools.count(1)
SPEECH_LOG = DATA / "speech.jsonl"
SPEECH_LOG_MAX = env_int("VOICE_SPEECH_LOG_MAX", 5 << 20)
SPEECH_LOG_KEEP = 5


def speech_log(record: dict):
    """One JSON line per thing heard and per thing meant to be said, rotated by size."""
    try:
        if SPEECH_LOG.exists() and SPEECH_LOG.stat().st_size > SPEECH_LOG_MAX:
            for i in range(SPEECH_LOG_KEEP - 1, 0, -1):
                older = SPEECH_LOG.with_name(f"{SPEECH_LOG.name}.{i}")
                if older.exists():
                    older.replace(SPEECH_LOG.with_name(f"{SPEECH_LOG.name}.{i + 1}"))
            SPEECH_LOG.replace(SPEECH_LOG.with_name(SPEECH_LOG.name + ".1"))
        with open(SPEECH_LOG, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:
        log.warning("speech log: %s", e)
    if record.get("kind") == "heard" and not record.get("discarded") and not record.get("command"):
        # Heard words that are answered: the repeat guard keys what may be said again on them.
        guard.heard(record.get("at") or time.time(), record.get("text") or "")
    if record.get("kind") == "heard" and not record.get("discarded") and record.get("device"):
        # Where the speaker is: a late answer is said on the device last spoken to.
        heard_on[record["device"]] = record.get("at") or time.time()


REPLIES = HERE / "data" / "replies"     # RelayService.py's record of each lookup: asked, answered, taken


def lookups_out(tools: list) -> list:
    """The lookups this turn was told are still out, as they stand now. One that has come
    back since - to a later asking of the same question, or on its own - is no longer
    in progress, so the speech gate is never told an answered lookup is still out."""
    out = []
    for key in dict.fromkeys(re.findall(r"STILL CHECKING \(lookup ([0-9a-f]{16})\)", "\n".join(tools))):
        try:
            st = json.loads((REPLIES / f"ask-{key}.json").read_text())
        except (OSError, ValueError):
            continue    # gone: it came back empty and was cleared
        if not st.get("answer"):
            out.append(f"a lookup that has not come back: {' '.join(str(st.get('question', '')).split())[:200]}")
    return out


def in_progress() -> list:
    """Work not finished yet, as the speech gate reads it for rule D: everything in the
    queue except the questions themselves."""
    return [f"{e['kind']}: {e['label']} ({e['status']})" for e in active.values() if e.get("kind") != "Question"]


def gate_log(verdict: dict, text: str, qid, source: str, attempt: int = 0, question: str = "",
             tools=(), prog=()):
    """Every gate verdict goes to the speech log; a broken one or a failure to judge to the main log too."""
    speech_log({"kind": "gate", "at": time.time(), "qid": qid, "source": source, "attempt": attempt,
                "verdict": verdict["verdict"], "rule": verdict.get("rule", ""), "why": verdict.get("why", ""),
                "by": verdict.get("by", ""), "flags": verdict.get("flags", []), "ms": verdict.get("ms", 0),
                "text": text.strip(), "question": question, "tools": list(tools)[-30:], "in_progress": list(prog)})
    if verdict["verdict"] == "broken":
        log.warning("speech gate: %s %s attempt %d broke rule %s (%s): %s", source, qid, attempt,
                    verdict["rule"], verdict.get("why", ""), text.strip()[:200])
    elif verdict["verdict"] in ("error", "fallback"):
        log.error("speech gate: %s %s attempt %d %s (%s): %s", source, qid, attempt, verdict["verdict"].upper(),
                  verdict.get("why", ""), text.strip()[:200])
    elif verdict.get("by") == "judge":
        log.info("speech gate: %s %s attempt %d passed the judge in %d ms", source, qid, attempt, verdict.get("ms", 0))


def utterance(qid, source: str, question: str = "", asked_at: float = 0.0) -> dict:
    """What one answer or announcement meant to say; speak() fills in what went out."""
    return {"kind": "said", "at": time.time(), "turn": next(_turns), "qid": qid, "source": source,
            "question": question, "asked_at": asked_at or None, "intended": "", "sentences": [],
            "filler": [], "held": [], "_sent": [], "logged": False}


def queued(utt: dict, text: str) -> asyncio.Queue:
    """Each sentence of text, queued for speak() and put on the utterance's record."""
    q: asyncio.Queue = asyncio.Queue()
    for chunk in re.split(r"(?<=[.!?])\s+", text):
        utt["sentences"].append(chunk)
        q.put_nowait(chunk)
    q.put_nowait(None)
    return q


def log_said(utt: dict, cause: str = "", unheard: bool = False):
    """Write the utterance once: what was meant, what played, and where and why it stopped.
    unheard: a late answer turned down or cut off, so none of it reached the listener and none
    of it counts as said, however much of it finished playing."""
    if utt.get("logged"):
        return
    utt["logged"] = True
    now = time.monotonic()
    sent = utt.pop("_sent", [])
    if unheard:
        sent = [(t, kind, float("inf")) for t, kind, _ in sent]
    words = [t for t, kind, _ in sent if kind == "sentence"]
    played = [t for t, kind, end in sent if kind == "sentence" and (not cause or end <= now)]
    rec = {k: v for k, v in utt.items() if k != "logged" and not k.startswith("_")}
    rec.update(end_at=time.time(), queued=len(utt["sentences"]), sent=len(words), played=len(played),
               filler_played=[t for t, kind, end in sent if kind == "filler" and (not cause or end <= now)])
    if cause:
        rec["interrupted"] = {"cause": cause, "at": time.time(), "after_sentence": len(played),
                              "unspoken": " ".join(utt["sentences"][len(played):])}
    speech_log(rec)
    # What never finished playing was not heard, so it no longer counts as said.
    guard.settle(utt["qid"], utt.get("device"), [t for t, _, end in sent if not cause or end <= now])
    if utt.get("source") not in ("reply", "followup", "late") and played and utt["qid"] not in recorded:
        # Said on its own - an announcement, finished work, a command's line - and heard: into
        # the conversation, so "what did you say?" finds it. A reply is written by its turn, with
        # what it answered; a late lookup by late_play. Once per announcement, however many
        # speakers played it.
        recorded[utt["qid"]] = time.time()
        for q in [q for q, at in recorded.items() if time.time() - at > 3600]:
            del recorded[q]
        notes.log("said", " ".join(played))
        talk_note(" ".join(played))


recorded: dict = {}      # announcements already written into the conversation: qid -> when


#
# Nothing goes out of a speaker that repeats or restates what the listener has already heard since
# last asking for it: RepeatGuardService.py holds the rule, and CubeSession.speak puts every line
# through vet_line, whichever path produced it. The guard learns what was asked from the
# speech log (speech_log above) and what was said from speak itself.

guard = repeats.Guard()
REPEAT_LOCK = asyncio.Lock()     # one line decided at a time, across every speaker


def repeat_refused(v: dict, line, utt: dict | None, since: float):
    """A line the repeat guard would not say: to the speech log and the main log, with the
    earlier line it repeats, and onto the utterance's own record."""
    m = v["matched"]
    speech_log({"kind": "repeat", "at": time.time(), "qid": line.qid, "device": line.device, "source": line.source,
                "line": line.kind, "text": line.text, "rule": v["rule"], "by": v.get("by", "code"),
                "ms": v.get("ms", 0), "matched": m.text, "matched_at": m.at, "matched_qid": m.qid,
                "matched_device": m.device, "since": since, "question": (utt or {}).get("question", "")})
    log.info("not said, a repeat (%s, by %s): %s | already said at %s: %s", v["rule"], v.get("by", "code"),
             line.text[:120], time.strftime("%-I:%M:%S %p", time.localtime(m.at)), m.text[:120])
    if utt is not None:
        utt.setdefault("suppressed", []).append({"text": line.text, "rule": v["rule"], "matched": m.text[:300]})


async def vet_line(chunk: str, text: str, utt: dict | None, device: str, final: bool = True) -> bool:
    """The repeat guard on one line about to go out of this speaker: True to say it.

    Not final, it is the free check made before the voice is synthesized, so an obvious
    repeat costs nothing. Final, it runs with the speaker held, just before the line's first
    sound, so it compares against what has really been said by then on every speaker; the
    judge is asked if the words call for it (with the rest of the utterance, so one answer
    costs one call at most), and a line it lets through is recorded as said. A refused line
    is logged with what it repeats, taken out of the utterance's sentences, and never said."""
    utt = utt if utt is not None else {"qid": None, "source": "say", "filler": [], "sentences": []}
    kind = "filler" if chunk in utt.get("filler", ()) else "greeting" if repeats.is_greeting(text) else "content"
    async with REPEAT_LOCK:
        now = time.time()
        line = repeats.Line(text, now, utt.get("qid"), device, kind, utt.get("source", ""))
        since = utt.get("since")
        if since is None:
            since = repeats.since_for(guard, utt.get("source", ""), now, utt.get("question") or "", utt.get("asked_at"))
        greet = repeats.greeting_since(guard, now)
        if final:
            sents = utt.get("sentences") or []
            rest = sents[sents.index(chunk) + 1:] if chunk in sents else []
            rest = [repeats.Line(speakable(s), now, line.qid, device, "content", line.source)
                    for s in rest if speakable(s) and not repeats.is_greeting(s)]
            v = (await repeats.vet(guard, [line] + rest, since, greet))[0]
        else:
            d = guard.decide(line, since, greet)
            v = {"say": True} if d["say"] else {"say": False, "rule": d["rule"], "matched": d["matched"], "by": "code"}
        if v["say"]:
            if final:
                line.at = time.time()
                guard.said(line)
            return True
    repeat_refused(v, line, utt, since)
    if kind != "filler" and chunk in utt.get("sentences", []):
        utt["sentences"].remove(chunk)
    return False


async def precheck(text: str, since: float, qid: str, source: str, use_judge: bool = True,
                   quiet: bool = False) -> tuple:
    """(what of an announcement or late answer may be said, the verdicts on what may not),
    sentence by sentence and before any speaker is sent it, so the caller learns what reached
    the listener. Every speaker checks each line again as it goes out. quiet: refusals are not logged."""
    now = time.time()
    parts = sentences(text)
    lines = [repeats.Line(speakable(p), now, qid, "", "greeting" if repeats.is_greeting(p) else "content", source)
             for p in parts]
    async with REPEAT_LOCK:
        verdicts = await repeats.vet(guard, lines, since, repeats.greeting_since(guard, now), use_judge)
    kept, refused = [], []
    for part, line, v in zip(parts, lines, verdicts):
        if v["say"]:
            kept.append(part)
        else:
            refused.append(v)
            if not quiet:
                repeat_refused(v, line, None, since)
    return " ".join(kept), refused


#
# An answer that comes back after its question was answered - a lookup's reply handed on by
# RelayService.py (/late), or a chat reading its answer out through /say?answer=1 - waits here until
# the listener can hear it: no mic open on any device, nothing talking, any newer question
# answered, then LATE_QUIET of quiet. It is said on the device last spoken to, and counts as
# said only once the last of it has played at full volume. Turned down, cut off or
# lost on the way, none of it counts, and it is said again in full once the speaker is done. The same
# answer arriving both ways is one late answer, said once. A stop or mute while it plays ends it.

TURNS_DOWN = {"duck": "turned down for him", "speech": "turned down while it listened to him",
              "go": "turned down while it listened to him", "stop_audio": "stopped"}
heard_on: dict = {}        # device -> when heard words were last answered there


class LateItem:
    """One late answer: what is said, the answer it came from, and how far it has got."""

    def __init__(self, qid: str, text: str, raw: str, source: str, since: float, about: str = "",
                 asked: float | None = None):
        self.qid, self.text, self.raw, self.source, self.since = qid, text, raw, source, since
        self.about, self.asked = " ".join((about or "").split()), asked
        self.state = "waiting"     # waiting, playing, heard, stopped, unheard
        self.tries = 0
        self.came = ["/late" if source == "late" else "/say"]
        self.done_at = 0.0


late_items: list = []
late_ready = asyncio.Event()


def late_same(a: str, b: str) -> bool:
    """Two texts are one answer: the same words, near enough, or one inside the other."""
    if not a or not b:
        return False
    x, y = repeats.Line(speakable(a)), repeats.Line(speakable(b))
    return bool(repeats.compare(x, y) or repeats.compare(y, x))


def late_find(*texts: str):
    """The late answer these texts are a copy of: one still to be said or being said, or one
    stopped lately."""
    now = time.time()
    for item in late_items:
        if item.state in ("waiting", "playing") or item.state == "stopped" and now - item.done_at < LATE_KEEP:
            if any(late_same(t, x) for t in texts for x in (item.raw, item.text)):
                return item
    return None


def late_join(item: LateItem, way: str) -> tuple:
    """A second copy of a late answer, which is said once: (what is being said, why nothing is)."""
    item.came.append(way)
    if item.state == "stopped":
        log.info("late answer %s came again by %s: he stopped it, so it is not said again", item.qid, way)
        return "", "stopped: he stopped this answer while it played"
    log.info("late answer %s came again by %s while %s: it is said once", item.qid, way, item.state)
    return item.text, ""


def late_add(item: LateItem):
    now = time.time()
    late_items[:] = [x for x in late_items if x.state in ("waiting", "playing") or now - x.done_at < LATE_KEEP]
    late_items.append(item)
    log.info("late answer %s by %s, waiting for him: %s", item.qid, item.came[0], item.text[:120])
    late_ready.set()


def late_busy(since: float) -> str:
    """Why the listener cannot hear a late answer now, leaving aside what is playing: an open mic,
    a follow-up window about to open, or a newer question still being answered (waited on
    for LATE_TURN_WAIT from `since`)."""
    now = time.monotonic()
    devs = list(cubes)
    for c in devs:
        if c.vad is not None:
            return f"a mic is open for him on {c.device}"
    for c in devs:
        if c.listen_due > c.listen_started and now < max(c.play_until, c.listen_due) + LATE_LISTEN_GRACE:
            return f"{c.device} is about to listen for his reply"
    if now - since < LATE_TURN_WAIT:
        for c in devs:
            if any(not t.done() for t in c.turns):
                return f"his question on {c.device} is being answered"
    return ""


def late_hold(since: float) -> str:
    """Why a late answer cannot start now, or "" when the listener can hear it."""
    if why := late_busy(since):
        return why
    for c in list(cubes):
        if c.is_talking():
            return f"{c.device} is talking"
    return ""


def late_targets() -> list:
    """Where something that comes back on its own is said (a late answer, an announcement):
    where the listener was last - the device last spoken to within LATE_HERE (a cube only while
    at home), or the computer last typed or pointed at within AT_COMPUTER, whichever was later -
    or else the cubes, and the Mac only when away from home."""
    devs = [c for c in speakers() if c.is_open()]
    away = he_is_away()
    now = time.time()
    last = {name: at for name, at in heard_on.items() if now - at <= LATE_HERE}
    for c in devs:
        if c.ear and now - c.used_at <= AT_COMPUTER and c.used_at > last.get(c.device, 0):
            last[c.device] = c.used_at
    for name, at in sorted(last.items(), key=lambda x: -x[1]):
        here = [c for c in devs if c.device == name and (c.ear or not away)]
        if here:
            return here[:1]
    return [c for c in devs if ((c.ear and c.away) if away else not c.ear)]


async def late_moment(item: LateItem) -> list:
    """Wait for a moment the listener can hear a late answer in; then the devices to say it on."""
    began = time.monotonic()
    quiet_at, told = None, None
    while True:
        why = late_hold(began)
        targets = [] if why else late_targets()
        if not why and not targets:
            why = "no speaker connected"
        if why:
            quiet_at = None
            if why != told:
                log.info("late answer %s held: %s", item.qid, why)
                told = why
        elif quiet_at is None:
            quiet_at = time.monotonic()
        elif time.monotonic() - quiet_at >= LATE_QUIET:
            return targets
        await asyncio.sleep(0.2)


async def late_play(item: LateItem, targets: list):
    """Say it once on each target and settle what became of it."""
    item.state, item.tries = "playing", item.tries + 1
    log.info("late answer %s: saying it on %s, try %d of %d", item.qid, ", ".join(c.device for c in targets),
             item.tries, LATE_TRIES)
    broadcast(type="announce", id=item.qid, text=item.text, source=item.source, about=item.about[:200])
    outs = await asyncio.gather(*[c.say_late(item) for c in targets], return_exceptions=True)
    outs = [o if isinstance(o, str) else f"failed ({o!r})" for o in outs]
    heard = [c.device for c, o in zip(targets, outs) if o == "heard"]
    item.state = "waiting"
    if heard:
        item.state = "heard"
        log.info("late answer %s: heard in full on %s, counted as said now", item.qid, ", ".join(heard))
        if item.source == "late":
            # Into the conversation history, so the next question knows this came back and was
            # said, rather than reading only "still checking" and asking the same thing again.
            notes.log("late", f"{item.about} -> {item.text}")
            talk_note(item.text)
    elif all(o == "repeat" for o in outs):
        item.state = "heard"
        log.info("late answer %s: he had already heard all of it, so none of it was said", item.qid)
    elif "stop" in outs:
        item.state = "stopped"
        log.info("late answer %s: he stopped it, so it is not said again", item.qid)
    elif item.tries >= LATE_TRIES:
        item.state = "unheard"
        log.error("late answer %s: not heard in full after %d tries (%s); left unsaid", item.qid, item.tries,
                  "; ".join(outs))
    else:
        log.info("late answer %s: not heard (%s); none of it counts as said, and it is said again in full "
                 "once he is done", item.qid, "; ".join(f"{c.device}: {o}" for c, o in zip(targets, outs)))
    if item.state != "waiting":
        item.done_at = time.time()


async def late_worker():
    """Say the late answers in the order they came, one at a time, each once the listener can hear it."""
    while True:
        item = next((x for x in late_items if x.state == "waiting"), None)
        if item is None:
            late_ready.clear()
            await late_ready.wait()
            continue
        try:
            await late_play(item, await late_moment(item))
        except Exception:
            log.exception("late answer %s failed", item.qid)
            item.tries += item.state == "waiting"
            item.state = "unheard" if item.tries >= LATE_TRIES else "waiting"
            item.done_at = time.time()
            await asyncio.sleep(1)


def new_qid() -> str:
    """A stable id for one question or announcement, carried on every popup event about it."""
    return f"{int(started_at)}-{next(_qids)}"


def broadcast(**event):
    """Send one event to every popup that is watching."""
    event["at"] = time.time()
    data = json.dumps(event)
    for v in list(viewers):
        spawn(_send_viewer(v, data))


async def _send_viewer(v, data):
    try:
        await v.send(data)
    except websockets.ConnectionClosed:
        viewers.discard(v)


active: dict = {}          # id -> the "task" event that started it, while it is in progress
