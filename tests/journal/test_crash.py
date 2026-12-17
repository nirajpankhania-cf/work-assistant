"""A journal killed with SIGKILL keeps what it committed and nothing else. Each child is a real process."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from core.journal import open_journal
from tests.journal.rows import CONFIRMATION, SEALED, TASK

ROOT = Path(__file__).resolve().parents[2]
CHILD = Path(__file__).with_name("crash_child.py")
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}

# row killed, kill point, then what a reopened journal holds: (sealed draft, confirmation, write intent)
KILLS = {
    "sealed draft, before the commit": ("sealed_draft", "before", (False, False, False)),
    "sealed draft, straight after it": ("sealed_draft", "after", (True, False, False)),
    "confirmation, before the commit": ("confirmation", "before", (True, False, False)),
    "confirmation, straight after it": ("confirmation", "after", (True, True, False)),
    "write intent, before the commit": ("write_intent", "before", (True, True, False)),
    "write intent, straight after it": ("write_intent", "after", (True, True, True)),
}


def _seen(state_folder: Path) -> tuple[bool, ...]:
    with closing(open_journal(state_folder)) as journal:
        reader = journal.reader()
        return (
            reader.sealed_drafts(TASK) != (),
            reader.confirmation_for(SEALED.sealed_id) is not None,
            reader.write_intent_for(TASK) is not None,
        )


def _integrity(state_folder: Path) -> str:
    with closing(sqlite3.connect(state_folder / "journal.sqlite")) as db:
        result: str = db.execute("PRAGMA integrity_check").fetchone()[0]
        return result


def _child(state_folder: Path, *arguments: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(CHILD), str(state_folder), *arguments],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=CHILD_ENV,
        cwd=ROOT,
    )


def _killed_child(state_folder: Path, *arguments: str) -> str:
    """Start the child, wait until it says it is ready, kill it with SIGKILL. Returns what it said."""
    child = _child(state_folder, *arguments)
    assert child.stdout is not None
    said = child.stdout.readline().strip()
    child.kill()
    child.communicate()
    # SQLite's rollback journal, left behind only by a transaction that was open when the process died.
    hot = (state_folder / "journal.sqlite-journal").exists()
    return f"{said} (exit {child.returncode}, rollback journal left behind: {hot})"


# ---------- kill ----------
@pytest.mark.slow
@pytest.mark.parametrize(("row", "point", "expected"), KILLS.values(), ids=KILLS.keys())
def test_journal_killed_at_a_commit_keeps_only_committed_rows(
    tmp_path: Path, row: str, point: str, expected: tuple[bool, ...]
) -> None:
    said = _killed_child(tmp_path, "kill", row, point)

    seen = (_seen(tmp_path), _integrity(tmp_path))

    print(f"\nkill {row} {point}: child said {said!r}; reopened holds {seen[0]}; integrity {seen[1]}")
    assert seen == (expected, "ok")


# ---------- race ----------
ROUNDS = 50


def _confirmed_folder(state_folder: Path) -> None:
    with closing(open_journal(state_folder)) as journal:
        journal.for_drafts().record_sealed_draft(SEALED)
        journal.for_liaison().record_confirmation(CONFIRMATION)


def _race(state_folder: Path) -> list[str]:
    """Two processes record the task's write intent at the same moment. Returns what each said, sorted."""
    children = [_child(state_folder, "race"), _child(state_folder, "race")]
    ready = [child.stdout.readline().strip() for child in children if child.stdout]
    for child in children:  # both are told to go before either is waited on
        if child.stdin:
            child.stdin.write("go\n")
            child.stdin.flush()
    said = [child.communicate() for child in children]
    return sorted([*ready, *(f"{out.strip()}{err.strip()[-200:]}" for out, err in said)])


@pytest.mark.slow
@pytest.mark.parametrize("round_number", range(ROUNDS), ids=[f"round {n + 1}" for n in range(ROUNDS)])
def test_write_intent_raced_by_two_processes_is_written_once(tmp_path: Path, round_number: int) -> None:
    _confirmed_folder(tmp_path)

    said = _race(tmp_path)
    with closing(sqlite3.connect(tmp_path / "journal.sqlite")) as db:
        rows = db.execute("SELECT count(*) FROM write_intents").fetchone()[0]

    print(f"\nrace {round_number + 1}: children said {said}; write_intents rows {rows}")
    assert (said, rows) == (["ready", "ready", "refused unique", "written"], 1)
