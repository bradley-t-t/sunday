"""The question a job answers, kept as a turn file of its own (turns/job-<id>.json) where action_gate reads it."""

import json
import time
from pathlib import Path

from constants.servers.ServerConstants import TURN_FRESH
from utils.files.FileUtility import read_json, write_json


class JobTurns:
    """The turn files: the voice threads' own, read, and one for each running job, written."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)

    def turn_of(self, thread: str) -> dict:
        if not thread:
            return {}
        t = read_json(self.folder / f"{thread}.json")
        return t if time.time() - float(t.get("at") or 0) <= TURN_FRESH else {}

    def job_thread(self, row) -> str:
        return f"job-{row['id']}"

    def turn_file(self, row) -> Path:
        return self.folder / f"{self.job_thread(row)}.json"

    def write_turn(self, row, turn: dict | None = None):
        """The question the job answers, where action_gate reads it, stamped now."""
        try:
            t = dict(turn if turn is not None else json.loads(row["turn"] or "{}"))
        except ValueError:
            t = {}
        t.update(at=time.time(), job=row["id"])
        write_json(self.turn_file(row), t)
