"""The fast path's own parts, each loaded once and None when it is missing."""

import importlib

# The fast path's own parts. One that fails to import is logged at start and the turn goes on
# without it: a deploy that left one behind costs speed, never Sunday's voice.
_missing = []


_MODULES = {"instant": "services.answers.InstantAnswerService", "live": "services.pictures.LivePictureService",
            "jobs": "services.jobs.JobService", "turn_end": "services.utterances.TurnEndService",
            "split": "services.splits.SplitService", "followups": "services.follow_ups.FollowUpService",
            "chats": "services.chats.ChatService", "routines": "services.routines.RoutineService"}


def _optional(name: str):
    try:
        return importlib.import_module(_MODULES.get(name, name))
    except Exception as e:
        _missing.append(f"{name} ({e})")
        return None


instant, live, jobs, turn_end, split, followups, chats, routines = map(
    _optional, ("instant", "live", "jobs", "turn_end", "split", "followups", "chats", "routines"))
