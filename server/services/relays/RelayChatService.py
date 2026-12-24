"""The chats a message can be passed to, found in the transcript index, and which of them is the desk."""
import sqlite3
import sys
from pathlib import Path

from services.transcripts import TranscriptService as transcripts

HERE = Path(__file__).resolve().parents[2]  # the top of server/
DB = HERE / "data" / "transcripts.sqlite3"


def session(sid: str):
    db = sqlite3.connect(DB)
    if sid == "desk":
        # The desk on the owner's Mac holds the app connectors: Outlook, Teams, GitHub, Figma and the rest.
        row = transcripts.desk_row(db)
        if not row:
            sys.exit(transcripts.NO_DESK)
        return row
    row = transcripts.by_id(db, sid)
    if not row:
        sys.exit(f"no indexed chat starts with {sid}")
    return row


def desk_or_none():
    return transcripts.desk_row(sqlite3.connect(DB))


def is_desk(row) -> bool:
    desk = desk_or_none()
    return bool(desk) and row[0] == desk[0]


def desk_title() -> str:
    """The desk chat's title as it stands now: what a live delivery looks it up by."""
    desk = desk_or_none()
    return desk[3] if desk else ""


def machinery(row) -> bool:
    return transcripts.machinery(sqlite3.connect(DB), row[0], row[2])
