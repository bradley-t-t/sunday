"""Sunday's long-term memory (data/memory.sqlite3): every turn of the conversation, which
history.py carries into the next questions, and the notes that outlast a session, folded from
its turns when it is retired."""

import logging
import os
import sqlite3
import time

import claude_cli

log = logging.getLogger("voice")

FOLD_PROMPT = (
    "You maintain the long-term memory of a household voice assistant. Merge the existing notes with "
    "the new conversation into one concise list of what lasts: people, preferences, plans, ongoing "
    "topics, anything the user asked to be remembered. Leave out every count, figure, status and "
    "state of any work, account or system (how many went out, what is live, what is broken or "
    "blocked): those change, and the assistant checks them live each time. Drop small talk. Return "
    "only the notes."
)


class Notes:
    # A fold only marks how far it read: the turns stay this long, for history.py to carry.
    TURNS_KEPT_S = 7 * 86400

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("create table if not exists notes (id integer primary key check (id = 1), text text)")
        self.db.execute("create table if not exists turns (id integer primary key, at real, role text, text text)")
        self.db.execute("create table if not exists folded (id integer primary key check (id = 1), upto integer)")
        self.db.commit()

    def text(self) -> str:
        row = self.db.execute("select text from notes where id = 1").fetchone()
        return row[0] if row else ""

    def log(self, role: str, text: str):
        self.db.execute("insert into turns (at, role, text) values (?, ?, ?)", (time.time(), role, text))
        self.db.commit()

    def since(self, seconds: float) -> list:
        """The turns of the last `seconds`, oldest first, as (when, role, text)."""
        return self.db.execute("select at, role, text from turns where at > ? order by id",
                               (time.time() - seconds,)).fetchall()

    def folded_upto(self) -> int:
        row = self.db.execute("select upto from folded where id = 1").fetchone()
        return row[0] if row and row[0] is not None else 0

    def unfolded(self) -> list[tuple[int, str, str]]:
        """(id, role, text) of every turn no fold has read yet, oldest first."""
        return self.db.execute("select id, role, text from turns where id > ? order by id",
                               (self.folded_upto(),)).fetchall()

    def replace(self, text: str, upto: int):
        """The notes are now `text`, which has read every turn up to id `upto`. The turns stay."""
        self.db.execute(
            "insert into notes (id, text) values (1, ?) on conflict(id) do update set text = excluded.text", (text,)
        )
        self.db.execute("insert into folded (id, upto) values (1, ?) on conflict(id) do update set upto = excluded.upto",
                        (max(upto, self.folded_upto()),))
        self.db.execute("delete from turns where id <= ? and at < ?", (upto, time.time() - self.TURNS_KEPT_S))
        self.db.commit()

    async def fold(self, model: str, cwd):
        """Fold the turns no fold has read yet into the notes."""
        turns = self.unfolded()
        if not turns:
            return
        transcript = "\n".join(f"{r}: {t}" for _, r, t in turns)
        prompt = f"{FOLD_PROMPT}\n\nExisting notes:\n{self.text() or '(none)'}\n\nConversation:\n{transcript}"
        try:
            # The server's own environment: the model may think, unlike the judges.
            out = await claude_cli.ask_async(prompt, model, cwd=str(cwd), timeout=300, env=dict(os.environ))
        except Exception as e:
            log.error("memory fold failed: %s", str(e)[-500:])
            return
        self.replace(out.strip(), turns[-1][0])
        log.info("memory folded (%d turns)", len(turns))
