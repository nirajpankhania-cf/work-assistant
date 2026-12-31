"""The journal (ARCHITECTURE.md §5.1, §5.5): what the employee was asked and confirmed, and what was written.

The tables enforce the rules (journal.sql). This module translates their refusals, and hands each writer a
handle with only its own record methods, over one shared connection.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, NamedTuple

from core.contracts import (
    About,
    Confirmation,
    Declined,
    HashMismatch,
    Id,
    Outcome,
    SealedDraft,
    Shape,
    WriteResult,
)
from core.records import Answer

JOURNAL_FILE = "journal.sqlite"
IGNORED_FILES = (".DS_Store", "._.DS_Store")  # Finder's file, and its shadow on an exFAT drive
BUSY_TIMEOUT_SECONDS = 5.0  # how long a write waits for another process's write to finish

_SQL = (Path(__file__).parent / "journal.sql").read_text(encoding="utf-8")
# Kept in the file's user_version, so the mark survives a restart (EDGE_CASES.md 3c). A journal created
# where an earlier run left files has lost the record of what that run wrote, so it never writes.
_CREATED_IN_AN_EMPTY_FOLDER = 0
_CREATED_IN_A_USED_FOLDER = 1

# Each read builds its row as one JSON object, which a shape then validates. A row is never trusted as a dict.
_SEALED_DRAFT = """SELECT json_object('sealed_id', sealed_drafts.sealed_id, 'task_id', task_id,
  'draft_attempt', draft_attempt, 'material', json(material), 'write_extras', json(write_extras),
  'material_hash', material_hash)"""
_ANSWER_FOR = (
    "SELECT json_object('answer_id', answer_id, 'text', text) FROM answers WHERE task_id = ? AND about = ?"
)
_CONFIRMATION_FOR = """SELECT json_object('sealed_id', sealed_id, 'confirmation_id', confirmation_id,
  'service_hash', service_hash) FROM confirmations WHERE sealed_id = ?"""
# One statement, so one snapshot: the task's latest draft, whether the service confirmed that very hash, and
# whether any draft of the task had a hash mismatch. The foreign key also guards the hash, but a file written
# by a connection without foreign keys could hold a bad row, so the join checks it again.
_CONFIRMED_DRAFT = f"""{_SEALED_DRAFT}, confirmations.sealed_id IS NOT NULL,
  EXISTS (SELECT 1 FROM hash_mismatches JOIN sealed_drafts AS any_draft USING (sealed_id)
    WHERE any_draft.task_id = sealed_drafts.task_id)
FROM sealed_drafts LEFT JOIN confirmations
  ON confirmations.sealed_id = sealed_drafts.sealed_id AND confirmations.service_hash = material_hash
WHERE task_id = ? ORDER BY draft_attempt DESC LIMIT 1"""
_HASH_MISMATCHES = """SELECT json_object('sealed_id', sealed_id, 'confirmation_id', confirmation_id,
  'sealed_hash', sealed_hash, 'service_hash', service_hash)
FROM hash_mismatches JOIN sealed_drafts USING (sealed_id) WHERE task_id = ? ORDER BY hash_mismatches.rowid"""
_DECLINE_FOR = """SELECT json_object('sealed_id', sealed_id, 'reading', reading, 'fields', json(fields))
FROM declines WHERE sealed_id = ?"""
_WRITE_INTENT_FOR = """SELECT json_object('task_id', task_id, 'sealed_id', sealed_id, 'started', started,
  'before', json(before)) FROM write_intents WHERE task_id = ?"""
_RECEIPT_FOR = """SELECT json_object('status', CASE recovered WHEN 1 THEN 'recovered' ELSE 'written' END,
  'record_id', record_id, 'state', state) FROM receipts WHERE task_id = ?"""
# A strict bool reads only JSON true and false, never 1 and 0.
_OUTCOME_FOR = """SELECT json_object('outcome', json(outcome_json),
  'final', json(CASE final WHEN 1 THEN 'true' ELSE 'false' END),
  'retryable', json(CASE retryable WHEN 1 THEN 'true' ELSE 'false' END)) FROM outcomes WHERE task_id = ?"""


_RECORD_OUTCOME = """INSERT INTO outcomes VALUES (?, ?, ?, ?)
ON CONFLICT (task_id) DO UPDATE SET outcome_json = excluded.outcome_json, final = 1, retryable = 0
WHERE retryable = 1 AND (SELECT max(attempt) FROM task_attempts WHERE task_id = excluded.task_id) > 1"""


NoWrites = Literal["journal_created_in_a_used_folder"]
Unconfirmed = Literal["no_sealed_draft", "hash_mismatch", "not_confirmed"]
Rule = Literal["unique", "foreign_key", "check", "not_null", "hash_mismatch", "no_writes", "constraint"]
_RULES: dict[str, Rule] = {
    "SQLITE_CONSTRAINT_UNIQUE": "unique",
    "SQLITE_CONSTRAINT_PRIMARYKEY": "unique",
    "SQLITE_CONSTRAINT_FOREIGNKEY": "foreign_key",
    "SQLITE_CONSTRAINT_CHECK": "check",
    "SQLITE_CONSTRAINT_NOTNULL": "not_null",
    # The only trigger an insert can meet is write_intents_need_no_mismatch. The rest guard UPDATE, DELETE.
    "SQLITE_CONSTRAINT_TRIGGER": "hash_mismatch",
}


class JournalRefused(Exception):
    """A row the journal's rules refuse. Names the table and the rule, never a value from the row."""

    def __init__(self, table: str, rule: Rule) -> None:
        super().__init__(f"{table}: {rule}")
        self.table = table
        self.rule = rule


class NotConfirmed(Exception):
    """The task has no draft the write path may send."""

    def __init__(self, reason: Unconfirmed) -> None:
        super().__init__(reason)
        self.reason = reason


class WriteIntent(Shape):
    """Written before the POST (§5.5). `before` lists the record IDs that existed, for the lookup after a lost
    acknowledgment."""

    task_id: Id
    sealed_id: Id
    started: datetime
    before: tuple[Id, ...]


class StoredOutcome(Shape):
    outcome: Outcome
    final: bool
    retryable: bool


class JournalUnread(Exception):
    """There is no journal in the folder, or it cannot be read."""


class LeaseLost(Exception):
    """Another run holds the lease, so this one starts no further task (§8.3)."""


class Start(NamedTuple):
    attempt: int  # with the task ID, the thread the graph runs on
    crashes: int  # earlier starts of the task that ended with no outcome


@contextmanager
def _transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Every write is one BEGIN IMMEDIATE ... COMMIT. No exception leaves a transaction open."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def _write[T](connection: sqlite3.Connection, table: str, statements: Callable[[], T]) -> T:
    """Run the statements as one transaction, and turn a broken table rule into JournalRefused."""
    try:
        with _transaction(connection):
            return statements()
    except sqlite3.IntegrityError as error:
        # Only the error's name is read. Its message can quote the refused row.
        refusal = JournalRefused(table, _RULES.get(error.sqlite_errorname, "constraint"))
    # Raised outside the except block, so the sqlite error is not attached as context.
    raise refusal


def _insert(connection: sqlite3.Connection, table: str, *values: Any) -> None:
    marks = ", ".join("?" * len(values))
    _write(connection, table, lambda: connection.execute(f"INSERT INTO {table} VALUES ({marks})", values))


class JournalReader:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def _all[S: Shape](self, shape: type[S], sql: str, *values: Any) -> tuple[S, ...]:
        # fetchall ends the statement, so no read lock is left behind to block another writer.
        return tuple(
            shape.model_validate_json(text) for (text,) in self._connection.execute(sql, values).fetchall()
        )

    def _first[S: Shape](self, shape: type[S], sql: str, *values: Any) -> S | None:
        return next(iter(self._all(shape, sql, *values)), None)

    def sealed_drafts(self, task_id: str) -> tuple[SealedDraft, ...]:
        return self._all(
            SealedDraft,
            f"{_SEALED_DRAFT} FROM sealed_drafts WHERE task_id = ? ORDER BY draft_attempt",
            task_id,
        )

    def confirmed_draft(self, task_id: str) -> SealedDraft:
        """The sealed draft the write path may send (§5.1)."""
        rows = self._connection.execute(_CONFIRMED_DRAFT, (task_id,)).fetchall()
        if not rows:
            raise NotConfirmed("no_sealed_draft")
        draft, confirmed, mismatched = rows[0]
        if mismatched:
            raise NotConfirmed("hash_mismatch")
        if not confirmed:
            raise NotConfirmed("not_confirmed")
        return SealedDraft.model_validate_json(draft)

    def answer_for(self, task_id: str, about: About) -> Answer | None:
        return self._first(Answer, _ANSWER_FOR, task_id, about.key)

    def answer_count(self, task_id: str) -> int:
        """How many questions the task has asked and journaled. The question budget counts these (§5.6)."""
        [(count,)] = self._connection.execute(
            "SELECT count(*) FROM answers WHERE task_id = ?", (task_id,)
        ).fetchall()
        return int(count)

    def confirmation_for(self, sealed_id: str) -> Confirmation | None:
        return self._first(Confirmation, _CONFIRMATION_FOR, sealed_id)

    def hash_mismatches(self, task_id: str) -> tuple[HashMismatch, ...]:
        """In the order they were recorded."""
        return self._all(HashMismatch, _HASH_MISMATCHES, task_id)

    def decline_for(self, sealed_id: str) -> Declined | None:
        return self._first(Declined, _DECLINE_FOR, sealed_id)

    def write_intent_for(self, task_id: str) -> WriteIntent | None:
        return self._first(WriteIntent, _WRITE_INTENT_FOR, task_id)

    def receipt_for(self, task_id: str) -> WriteResult | None:
        return self._first(WriteResult, _RECEIPT_FOR, task_id)

    def outcome_for(self, task_id: str) -> StoredOutcome | None:
        return self._first(StoredOutcome, _OUTCOME_FOR, task_id)

    def started_tasks(self) -> dict[str, int]:
        """Each task that was ever started, with how many times."""
        sql = "SELECT task_id, sum(starts) FROM task_attempts GROUP BY task_id ORDER BY task_id"
        return dict(self._connection.execute(sql).fetchall())

    def runs(self) -> tuple[tuple[datetime, datetime | None], ...]:
        """When each run on this folder started, and when it worked the queue to its end. Oldest first."""
        rows = self._connection.execute("SELECT started, last_finished FROM runs ORDER BY started").fetchall()
        return tuple(
            (datetime.fromisoformat(started), datetime.fromisoformat(finished) if finished else None)
            for started, finished in rows
        )

    def last_beat(self) -> datetime | None:
        """The last heartbeat of the run that holds the lease. None: no run holds it."""
        beats = [beat for (beat,) in self._connection.execute("SELECT heartbeat FROM lease").fetchall()]
        return datetime.fromisoformat(beats[0]) if beats else None


class DraftJournal(JournalReader):
    def record_sealed_draft(self, draft: SealedDraft) -> None:
        _insert(
            self._connection,
            "sealed_drafts",
            draft.sealed_id,
            draft.task_id,
            draft.draft_attempt,
            draft.material.model_dump_json(),
            draft.write_extras.model_dump_json(),
            draft.material_hash,
        )

    def record_outcome(self, stored: StoredOutcome) -> None:
        """One outcome for each task. Only the outcome of a new attempt takes the place of an outage's, and it
        is the last one, whatever stopped it: a task is tried again once (§8.3)."""
        outcome = stored.outcome
        row = (outcome.task_id, outcome.model_dump_json(), int(stored.final), int(stored.retryable))

        def keep_or_replace() -> None:
            if self._connection.execute(_RECORD_OUTCOME, row).rowcount != 1:
                raise JournalRefused("outcomes", "unique")

        _write(self._connection, "outcomes", keep_or_replace)


class LiaisonJournal(JournalReader):
    def record_answer(self, task_id: str, about: About, answer: Answer) -> Answer:
        """Returns the answer journaled for this question. A resumed task finds it and does not ask again."""

        def keep_the_first() -> Answer:
            self._connection.execute(
                "INSERT INTO answers VALUES (?, ?, ?, ?) ON CONFLICT (task_id, about) DO NOTHING",
                (task_id, about.key, answer.answer_id, answer.text),
            )
            return self._all(Answer, _ANSWER_FOR, task_id, about.key)[0]

        return _write(self._connection, "answers", keep_the_first)

    def record_confirmation(self, confirmation: Confirmation) -> Confirmation:
        """Returns the confirmation journaled for this draft. A resumed task finds it and does not confirm
        again. A confirmation ID already used for another draft is still refused."""

        def keep_the_first() -> Confirmation:
            self._connection.execute(
                "INSERT INTO confirmations VALUES (?, ?, ?) ON CONFLICT (sealed_id) DO NOTHING",
                (confirmation.sealed_id, confirmation.confirmation_id, confirmation.service_hash),
            )
            return self._all(Confirmation, _CONFIRMATION_FOR, confirmation.sealed_id)[0]

        return _write(self._connection, "confirmations", keep_the_first)

    def record_hash_mismatch(self, mismatch: HashMismatch) -> None:
        _insert(
            self._connection,
            "hash_mismatches",
            mismatch.sealed_id,
            mismatch.confirmation_id,
            mismatch.sealed_hash,
            mismatch.service_hash,
        )

    def record_decline(self, decline: Declined) -> None:
        _insert(self._connection, "declines", decline.sealed_id, decline.reading, json.dumps(decline.fields))


class WriteJournal(JournalReader):
    def __init__(self, connection: sqlite3.Connection, no_writes: NoWrites | None) -> None:
        super().__init__(connection)
        self._no_writes = no_writes

    def record_write_intent(self, intent: WriteIntent) -> None:
        if self._no_writes:
            raise JournalRefused("write_intents", "no_writes")
        row = intent.model_dump(mode="json")
        _insert(
            self._connection,
            "write_intents",
            row["task_id"],
            row["sealed_id"],
            row["started"],
            json.dumps(row["before"]),
        )

    def record_receipt(self, task_id: str, receipt: WriteResult) -> None:
        """A result that did not land has no record ID, and the table refuses it as not_null."""
        recovered = int(receipt.status == "recovered")
        _insert(self._connection, "receipts", task_id, receipt.record_id, receipt.state, recovered)


class RunJournal(JournalReader):
    """The run's own rows (§8.3): the lease, the starts of each task, and when a run finished.

    The caller gives the time, on a clock that every process on the machine shares.
    """

    def __init__(self, connection: sqlite3.Connection, run_id: str) -> None:
        super().__init__(connection)
        self._run_id = run_id

    def take_lease(self, now: datetime, lasts: timedelta) -> datetime | None:
        """None when this run now holds the lease. Otherwise the last heartbeat of the run that holds it."""

        def take() -> datetime | None:
            for (heartbeat,) in self._connection.execute("SELECT heartbeat FROM lease").fetchall():
                beat = datetime.fromisoformat(heartbeat)
                # Either way round: a heartbeat far in the future is another machine's clock, not a live run.
                if abs(now - beat) < lasts:
                    return beat
            row = (self._run_id, self._run_id, now.isoformat(), (now + lasts).isoformat())
            self._connection.execute("INSERT OR REPLACE INTO lease VALUES (1, ?, ?, ?, ?)", row)
            self._connection.execute("INSERT INTO runs VALUES (?, ?, NULL)", (self._run_id, now.isoformat()))
            return None

        return _write(self._connection, "lease", take)

    def beat(self, now: datetime, lasts: timedelta) -> bool:
        """False when another run has taken the lease. One that ran out and was not taken is still ours."""
        row = (now.isoformat(), (now + lasts).isoformat(), self._run_id)
        sql = "UPDATE lease SET heartbeat = ?, expires = ? WHERE run_id = ?"
        return _write(self._connection, "lease", lambda: self._connection.execute(sql, row).rowcount == 1)

    def holds_lease(self) -> bool:
        return self._connection.execute("SELECT run_id FROM lease").fetchall() == [(self._run_id,)]

    def release(self, now: datetime, *, finished: bool = False) -> None:
        """The next run can start at once. `finished`: the queue was worked to its end."""

        def let_go() -> None:
            self._connection.execute("DELETE FROM lease WHERE run_id = ?", (self._run_id,))
            if finished:
                sql = "UPDATE runs SET last_finished = ? WHERE run_id = ?"
                self._connection.execute(sql, (now.isoformat(), self._run_id))

        _write(self._connection, "lease", let_go)

    def start_task(self, task_id: str) -> Start | None:
        """Counts one start of the task. None when it has its last outcome. Raises LeaseLost.

        The lease is read in the same transaction, so no other run can take it between the two."""

        def start() -> Start | None:
            if not self.holds_lease():
                raise LeaseLost
            [(attempts, starts)] = self._connection.execute(
                "SELECT count(*), coalesce(sum(starts), 0) FROM task_attempts WHERE task_id = ?", (task_id,)
            ).fetchall()
            stored = self.outcome_for(task_id)
            if stored is not None and not stored.retryable:
                return None
            attempt = 2 if stored is not None else max(attempts, 1)
            self._connection.execute(
                "INSERT INTO task_attempts VALUES (?, ?, 1, NULL)"
                " ON CONFLICT (task_id, attempt) DO UPDATE SET starts = starts + 1",
                (task_id, attempt),
            )
            # The first attempt of two ended with an outcome, so one of its starts was no crash.
            return Start(attempt, crashes=starts - (attempt - 1))

        return _write(self._connection, "task_attempts", start)


class Journal:
    def __init__(self, connection: sqlite3.Connection, no_writes: NoWrites | None) -> None:
        self._connection = connection
        self.no_writes = no_writes

    def reader(self) -> JournalReader:
        return JournalReader(self._connection)

    def for_drafts(self) -> DraftJournal:
        return DraftJournal(self._connection)

    def for_liaison(self) -> LiaisonJournal:
        return LiaisonJournal(self._connection)

    def for_submitter(self) -> WriteJournal:
        return WriteJournal(self._connection, self.no_writes)

    def for_run(self, run_id: str) -> RunJournal:
        return RunJournal(self._connection, run_id)

    def close(self) -> None:
        self._connection.close()


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None, timeout=BUSY_TIMEOUT_SECONDS)
    # Without it SQLite ignores every REFERENCES in journal.sql.
    connection.execute("PRAGMA foreign_keys = ON")
    # Rollback mode keeps the whole record in one file, which can be moved. EXTRA is the only rollback
    # setting SQLite documents as durable across a power cut. fullfsync makes macOS flush the drive itself.
    connection.execute("PRAGMA journal_mode = DELETE")
    connection.execute("PRAGMA synchronous = EXTRA")
    connection.execute("PRAGMA fullfsync = ON")
    return connection


def open_journal(state_folder: Path) -> Journal:
    state_folder.mkdir(parents=True, exist_ok=True)
    # Listed before the file is opened: SQLite deletes a lost journal's rollback file when it opens a new one.
    left = [entry.name for entry in state_folder.iterdir()]
    connection = _connect(state_folder / JOURNAL_FILE)
    # A file with no tables is a creation that never committed, so it counts as no journal.
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'").fetchall():
        # Beside a journal file, a rollback file is that file's own. With no journal file it is a lost one's.
        own = (JOURNAL_FILE, f"{JOURNAL_FILE}-journal") if JOURNAL_FILE in left else ()
        used = any(name not in (*own, *IGNORED_FILES) for name in left)
        mark = _CREATED_IN_A_USED_FOLDER if used else _CREATED_IN_AN_EMPTY_FOLDER
        # The mark goes in with the tables, in one transaction, so a crash leaves both or neither.
        # executescript commits an open transaction before it starts, so the script holds its own.
        connection.executescript(f"BEGIN IMMEDIATE;\n{_SQL}\nPRAGMA user_version = {mark};\nCOMMIT;")
    [(version,)] = connection.execute("PRAGMA user_version").fetchall()
    no_writes: NoWrites | None = (
        "journal_created_in_a_used_folder" if version == _CREATED_IN_A_USED_FOLDER else None
    )
    return Journal(connection, no_writes)


@contextmanager
def only_reading(state_folder: Path) -> Iterator[JournalReader]:
    """The journal for a report. It creates no file and can change none. Raises JournalUnread."""
    try:
        path = (state_folder / JOURNAL_FILE).resolve()
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_SECONDS)
        try:
            yield JournalReader(connection)
        finally:
            connection.close()
    except sqlite3.DatabaseError:  # its message can quote a path or a row
        raise JournalUnread from None
