"""The graph schema and the journal tables load into an empty database and hold their own rules."""

import importlib.util
import re
import sqlite3
from collections.abc import Iterator
from typing import Any

import pytest

from tests.contracts.support import ROOT

CORE = ROOT / "src/core"
DOC = (ROOT / "docs/ARCHITECTURE.md").read_text(encoding="utf-8")
HASH = "a" * 64


def _database(*files: str) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys = ON")
    for name in files:
        db.executescript((CORE / name).read_text(encoding="utf-8"))
    return db


# ---------- graph ----------
def _document_check() -> Any:
    path = ROOT / "scripts/check_graph_queries.py"
    spec = importlib.util.spec_from_file_location("check_graph_queries", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("marker", "part", "parameters", "expected"),
    [
        (
            "**Q1. ",
            None,
            {"employee": "E-1", "project": "PRJ-A", "day": "2026-07-16"},
            [("NEW-01",)],
        ),
        ("**Q3. ", None, {"employee": "E-1", "resource": "RES-1"}, [("read", "G3")]),
        ("**Q4. ", None, {"resource": "RES-1", "request_date": "2026-07-18"}, [("New Queue", "E-NEW")]),
    ],
    ids=["Q1 successor code", "Q3 nested groups with a cycle", "Q4 owner on the transfer date"],
)
def test_published_query_on_our_schema_gives_the_published_answer(
    marker: str, part: int | None, parameters: dict[str, str], expected: list[tuple[str, ...]]
) -> None:
    check = _document_check()
    schema = "".join((CORE / f"graph/{name}").read_text() for name in ("schema.sql", "views.sql"))
    db = check.build(schema)

    rows = db.execute(check.sql_after(DOC, marker, part), {"task": check.T, **parameters}).fetchall()
    db.close()

    assert rows == expected


# ---------- journal ----------
OTHER = "b" * 64
MISMATCH = f"INSERT INTO hash_mismatches VALUES ('S-1', 'C-1', '{HASH}', '{OTHER}')"


@pytest.fixture
def journal() -> Iterator[sqlite3.Connection]:
    db = _database("journal.sql")
    db.execute("INSERT INTO sealed_drafts VALUES ('S-1', 'T-1', 1, '{}', '{}', ?)", (HASH,))
    yield db
    db.close()


def test_journal_has_the_documented_tables(journal: sqlite3.Connection) -> None:
    block = DOC.split("Its tables:")[1].split("```")[1]
    documented = set(re.findall(r"^([a-z_]+)\(", block, flags=re.M))

    found = {name for (name,) in journal.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    # hash_mismatches was decided on 2026-12-16. ARCHITECTURE.md §5.5 is updated when the freeze is approved.
    assert found == documented | {"hash_mismatches"}


def test_confirmed_draft_written_then_read_is_the_sealed_one(journal: sqlite3.Connection) -> None:
    """The consumer example for the kernel: what the write boundary loads before a write."""
    journal.execute("INSERT INTO confirmations VALUES ('S-1', 'C-1', ?)", (HASH,))

    row = journal.execute(
        "SELECT sealed_id, material_hash, service_hash"
        " FROM sealed_drafts JOIN confirmations USING (sealed_id) WHERE task_id = 'T-1'"
    ).fetchone()

    assert row == ("S-1", HASH, HASH)


REFUSED = {
    "sealed draft changed": "UPDATE sealed_drafts SET material = '{\"x\":1}'",
    "sealed draft removed": "DELETE FROM sealed_drafts",
    "confirmation of nothing": f"INSERT INTO confirmations VALUES ('S-9', 'C-1', '{HASH}')",
    "confirmation with another hash": f"INSERT INTO confirmations VALUES ('S-1', 'C-1', '{'b' * 64}')",
    "write intent with no confirmation": "INSERT INTO write_intents VALUES ('T-1', 'S-1', 'now', '[]')",
    "second draft under one number": f"INSERT INTO sealed_drafts VALUES ('S-2', 'T-1', 1, '', '', '{HASH}')",
    "receipt with no write intent": "INSERT INTO receipts VALUES ('T-1', 'R-1', 'open', 0)",
    "second lease": "INSERT INTO lease VALUES (2, 'RUN', 'host', 'now', 'later')",
}


@pytest.mark.parametrize("statement", REFUSED.values(), ids=REFUSED.keys())
def test_journal_write_that_breaks_a_rule_is_refused(journal: sqlite3.Connection, statement: str) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        journal.execute(statement)


def test_second_write_intent_for_one_task_is_refused(journal: sqlite3.Connection) -> None:
    journal.execute("INSERT INTO confirmations VALUES ('S-1', 'C-1', ?)", (HASH,))
    journal.execute("INSERT INTO write_intents VALUES ('T-1', 'S-1', 'now', '[]')")

    with pytest.raises(sqlite3.IntegrityError):
        journal.execute("INSERT INTO write_intents VALUES ('T-1', 'S-1', 'later', '[]')")


def test_confirmation_of_another_hash_is_kept_with_both_hashes(journal: sqlite3.Connection) -> None:
    journal.execute(MISMATCH)

    assert journal.execute("SELECT * FROM hash_mismatches").fetchall() == [("S-1", "C-1", HASH, OTHER)]


AFTER_MISMATCH = {
    "write intent": "INSERT INTO write_intents VALUES ('T-1', 'S-1', 'now', '[]')",
    "mismatch changed": "UPDATE hash_mismatches SET confirmation_id = 'C-2'",
    "mismatch removed": "DELETE FROM hash_mismatches",
}


@pytest.mark.parametrize("statement", AFTER_MISMATCH.values(), ids=AFTER_MISMATCH.keys())
def test_journal_write_after_a_hash_mismatch_is_refused(journal: sqlite3.Connection, statement: str) -> None:
    journal.execute(MISMATCH)

    with pytest.raises(sqlite3.IntegrityError):
        journal.execute(statement)


def test_later_confirmation_after_a_mismatch_is_kept_but_its_write_is_refused(
    journal: sqlite3.Connection,
) -> None:
    journal.execute(MISMATCH)
    journal.execute("INSERT INTO confirmations VALUES ('S-1', 'C-2', ?)", (HASH,))

    with pytest.raises(sqlite3.IntegrityError, match="hash mismatch"):
        journal.execute("INSERT INTO write_intents VALUES ('T-1', 'S-1', 'now', '[]')")


def test_second_draft_of_a_task_with_a_mismatch_is_not_written(journal: sqlite3.Connection) -> None:
    journal.execute(MISMATCH)
    journal.execute("INSERT INTO sealed_drafts VALUES ('S-2', 'T-1', 2, '{}', '{}', ?)", (OTHER,))
    journal.execute("INSERT INTO confirmations VALUES ('S-2', 'C-2', ?)", (OTHER,))

    with pytest.raises(sqlite3.IntegrityError, match="hash mismatch"):
        journal.execute("INSERT INTO write_intents VALUES ('T-1', 'S-2', 'now', '[]')")


def test_second_mismatch_of_one_draft_is_kept(journal: sqlite3.Connection) -> None:
    journal.execute(MISMATCH)
    journal.execute(MISMATCH.replace("C-1", "C-2"))

    assert journal.execute("SELECT count(*) FROM hash_mismatches").fetchone() == (2,)


FALSE_MISMATCHES = {
    "equal hashes": f"INSERT INTO hash_mismatches VALUES ('S-1', 'C-1', '{HASH}', '{HASH}')",
    "a hash that was never sealed": f"INSERT INTO hash_mismatches VALUES ('S-1', 'C-1', '{OTHER}', '{HASH}')",
}


@pytest.mark.parametrize("statement", FALSE_MISMATCHES.values(), ids=FALSE_MISMATCHES.keys())
def test_false_hash_mismatch_is_refused(journal: sqlite3.Connection, statement: str) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        journal.execute(statement)


AFTER_CONFIRMATION = {
    "confirmation changed": "UPDATE confirmations SET confirmation_id = 'C-2'",
    "confirmation removed": "DELETE FROM confirmations",
    "write intent for another task's draft": "INSERT INTO write_intents VALUES ('T-2', 'S-1', 'now', '[]')",
    "outcome both final and retryable": "INSERT INTO outcomes VALUES ('T-1', '{}', 1, 1)",
}


@pytest.mark.parametrize("statement", AFTER_CONFIRMATION.values(), ids=AFTER_CONFIRMATION.keys())
def test_journal_write_after_a_confirmation_that_breaks_a_rule_is_refused(
    journal: sqlite3.Connection, statement: str
) -> None:
    journal.execute("INSERT INTO confirmations VALUES ('S-1', 'C-1', ?)", (HASH,))

    with pytest.raises(sqlite3.IntegrityError):
        journal.execute(statement)
