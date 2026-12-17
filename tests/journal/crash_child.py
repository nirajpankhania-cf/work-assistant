"""Run by test_crash.py in a process of its own, so that the test can kill it with SIGKILL.

usage: crash_child.py <state folder> kill <row> <before|after>
       crash_child.py <state folder> race

kill: records the rows that come before <row>, then <row> itself through the real journal API, says "ready"
on stdout and waits to be killed. With "before" it waits inside the transaction, just before COMMIT runs.
race: opens the journal, says "ready", waits for a line on stdin, records the task's write intent and says
"written" or "refused <rule>". Any other error ends the process with a traceback.
"""

import sqlite3
import sys
import time
from pathlib import Path

from core.journal import Journal, JournalRefused, open_journal
from tests.journal.rows import CONFIRMATION, INTENT, SEALED

LONGER_THAN_ANY_TEST = 60
ROWS = ("sealed_draft", "confirmation", "write_intent")  # in the order a task records them


def _hold_before_commit(connection: sqlite3.Connection) -> None:
    """Wait to be killed when COMMIT is about to run. SQLite calls the trace as each statement starts."""

    def trace(statement: str) -> None:
        if statement.strip() == "COMMIT":
            print(f"ready: COMMIT not yet run, in a transaction={connection.in_transaction}", flush=True)
            time.sleep(LONGER_THAN_ANY_TEST)

    connection.set_trace_callback(trace)


def _record(journal: Journal, row: str) -> None:
    match row:
        case "sealed_draft":
            journal.for_drafts().record_sealed_draft(SEALED)
        case "confirmation":
            journal.for_liaison().record_confirmation(CONFIRMATION)
        case "write_intent":
            journal.for_submitter().record_write_intent(INTENT)


def kill(folder: Path, row: str, point: str) -> None:
    journal = open_journal(folder)
    for earlier in ROWS[: ROWS.index(row)]:
        _record(journal, earlier)
    if point == "before":
        # The journal's own connection, so the insert runs on the real code path and only COMMIT is held.
        _hold_before_commit(journal._connection)
    _record(journal, row)
    print(f"ready: {row} recorded, in a transaction={journal._connection.in_transaction}", flush=True)
    time.sleep(LONGER_THAN_ANY_TEST)


def race(folder: Path) -> None:
    journal = open_journal(folder)
    print("ready", flush=True)
    sys.stdin.readline()
    try:
        journal.for_submitter().record_write_intent(INTENT)
    except JournalRefused as refused:
        print(f"refused {refused.rule}", flush=True)
        return
    print("written", flush=True)


if __name__ == "__main__":
    if sys.argv[2] == "race":
        race(Path(sys.argv[1]))
    else:
        kill(Path(sys.argv[1]), sys.argv[3], sys.argv[4])
