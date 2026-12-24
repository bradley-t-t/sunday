"""The owner's profile as the briefing reads it, and the town its weather is for."""
import os
from pathlib import Path

from services.files.CarFileService import read_json

OWNER = read_json(Path(os.environ.get("OWNER_CONFIG") or Path.home() / ".config" / "owner" / "owner.json"), {}) or {}
TOWN = {"place": "Houston", "lat": 29.7604, "lon": -95.3698, **(OWNER.get("home") or {})}
