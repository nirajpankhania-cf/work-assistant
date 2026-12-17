"""Change the journal file behind the journal's back, as an attacker or a bug with file access could."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from core.journal import JOURNAL_FILE


def tamper(state_folder: Path, statement: str, *values: Any) -> None:
    """Drops the journal's triggers, turns its foreign keys off, and runs one statement."""
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            db.execute(f"DROP TRIGGER {name}")
        db.execute(statement, values)
        db.commit()
