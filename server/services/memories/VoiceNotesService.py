"""The voice server's long-term notes, and folding a retired session into them."""

from constants.voices.VoiceConfig import DATA, NOTES_MODEL
from services.memories import MemoryService as memory

notes = memory.Notes(DATA / "memory.sqlite3")


async def fold_notes():
    """Fold the turns of a retired session into the long-term notes."""
    await notes.fold(NOTES_MODEL, DATA)
