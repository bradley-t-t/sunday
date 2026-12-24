"""Whose words each session is answering, written down for the action gate."""

import json
import sys
import time

from constants.voices.VoiceConfig import DATA, HERE
from services.speakers.WhoseVoiceService import just_before
from services.startups.OptionalPartService import jobs
from services.voices.VoiceModelService import voiceprint
from utils.files.FileUtility import write_json

# Every send, payment, deletion or new job passes ActionGateService.py, a hook that finds the
# question a session is answering in TURNS by its SUNDAY_THREAD.
TURNS = DATA / "turns"
TURNS.mkdir(parents=True, exist_ok=True)
GATE_SETTINGS = DATA / "action_gate_settings.json"
turn_who: dict = {}      # question id -> whose words they were and how they came (note_turn)


def gate_settings() -> str:
    """All of a voice session's settings: it reads no user settings, whose hooks would slow every answer.
    Holds action_gate and JobService.py's hook, which sends real work to a job."""
    pre = [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": f"{sys.executable} {HERE / 'services' / 'actions' / 'ActionGateService.py'} hook", "timeout": 150}]}]
    if jobs is not None:
        pre.append(jobs.voice_hook(sys.executable))
    text = json.dumps({"hooks": {"PreToolUse": pre}})
    if not GATE_SETTINGS.exists() or GATE_SETTINGS.read_text() != text:
        GATE_SETTINGS.write_text(text)
    return str(GATE_SETTINGS)


def note_turn(qid: str, **who):
    """Whose words question `qid` was and how they came (source voice, phone or typed; for a
    voice, the voiceprint's verdict on it), for the gate to read while the turn runs."""
    turn_who[qid] = who
    while len(turn_who) > 64:
        turn_who.pop(next(iter(turn_who)))


def whose_voice(spk: dict, action: str) -> str:
    """"pass", "reject" or "borderline" for the voice behind an action. Reject needs a score under the line
    and no closer than other voices; blocking the owner is a failure too."""
    if spk.get("verdict") == "accept":
        return "pass"
    if action != "reject":
        return "borderline"
    sc, others = spk.get("score"), voiceprint.state.get("impostor_max")
    if sc is None or others is None or sc < others + 0.05:
        return "reject"
    return "borderline"


def write_turn(name: str, qid: str | None):
    """The question session `name` is now answering, where the gate reads it; none at all when
    the session is asked something that is not the owner's question, so nothing stale speaks for the owner."""
    path = TURNS / f"{name}.json"
    if not qid:
        path.unlink(missing_ok=True)
        return
    who = turn_who.get(qid) or {"source": "unknown"}
    heard = who.get("heard", "")
    write_json(path, {"at": time.time(), "qid": qid, **who, "context": just_before(heard) if heard else ""})
