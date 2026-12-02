"""Fixed values the server shares: model names, timings, ports, paths and the log format."""

from pathlib import Path

HAIKU_DATED = "claude-haiku-4-5-20251001"
HAIKU = "claude-haiku-4-5"
SONNET = "claude-sonnet-5-5"
TURN_FRESH = 1800          # a turn file older than this belongs to no question still being answered
VOICE_PORT_DEFAULT = 8794
WITH_CREDENTIAL = Path.home() / "bin" / "with-credential.py"
LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
