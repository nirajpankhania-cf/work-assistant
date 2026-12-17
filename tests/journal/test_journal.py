import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager, closing, nullcontext
from pathlib import Path

import pytest

from core.contracts import About, Confirmation, HashMismatch, WriteResult
from core.journal import IGNORED_FILES, JOURNAL_FILE, Journal, JournalRefused, NotConfirmed, open_journal
from core.records import Answer
from tests.journal.rows import (
    ABOUT,
    ANSWER,
    CONFIRMATION,
    DECLINE,
    HASH,
    INTENT,
    MISMATCH,
    OTHER_HASH,
    OUTCOME,
    SEALED,
    SECOND,
    SECOND_CONFIRMATION,
    TASK,
    sealed,
)

# A value no refusal may repeat. It stands for private text that reached a row.
MARKER = "MARKER-9f3c-private"
JOURNAL_TABLES = {
    "answers",
    "sealed_drafts",
    "confirmations",
    "hash_mismatches",
    "declines",
    "write_intents",
    "receipts",
    "task_attempts",
    "outcomes",
    "lease",
    "runs",
}


def _opened(state_folder: Path) -> closing[Journal]:
    """A second journal on the same folder, as a restarted run would open it."""
    return closing(open_journal(state_folder))


def _seal_and_confirm(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(CONFIRMATION)


def _count(state_folder: Path, table: str) -> int:
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as db:
        count: int = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        return count


def _tables(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as db:
        return {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


# ---------- open ----------
def test_open_journal_new_folder_creates_the_journal_tables(journal: Journal, state_folder: Path) -> None:
    assert _tables(state_folder / JOURNAL_FILE) == JOURNAL_TABLES


def test_open_journal_file_with_no_tables_creates_the_journal_tables(state_folder: Path) -> None:
    # What a creation that never committed leaves behind: the file, and nothing in it.
    state_folder.mkdir()
    (state_folder / JOURNAL_FILE).touch()

    with _opened(state_folder):
        assert _tables(state_folder / JOURNAL_FILE) == JOURNAL_TABLES


def test_open_journal_whose_creation_was_killed_allows_writes(state_folder: Path) -> None:
    # What a kill during the first open leaves: a file with no tables, and its own rollback file.
    state_folder.mkdir()
    (state_folder / JOURNAL_FILE).touch()
    (state_folder / f"{JOURNAL_FILE}-journal").write_bytes(b"a creation that never committed")

    with _opened(state_folder) as journal:
        assert journal.no_writes is None


def test_open_journal_again_keeps_the_rows_already_recorded(journal: Journal, state_folder: Path) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.close()

    with _opened(state_folder) as again:
        assert again.reader().sealed_drafts(TASK) == (SEALED,)


def test_open_journal_left_in_wal_mode_keeps_the_record_in_one_file(state_folder: Path) -> None:
    with _opened(state_folder):
        pass
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as plain:
        plain.execute("PRAGMA journal_mode = WAL")  # persists in the file

    with _opened(state_folder) as journal:
        journal.for_drafts().record_sealed_draft(SEALED)

        assert sorted(path.name for path in state_folder.iterdir()) == [JOURNAL_FILE]


# Durability through a power cut cannot be seen in a test, so the settings themselves are the specification.
DURABILITY = {"synchronous": 3, "fullfsync": 1}  # 3 is EXTRA


@pytest.mark.parametrize(("setting", "expected"), DURABILITY.items(), ids=DURABILITY.keys())
def test_open_journal_connection_has_the_durable_setting(
    journal: Journal, setting: str, expected: int
) -> None:
    assert journal._connection.execute(f"PRAGMA {setting}").fetchone() == (expected,)


# ---------- lost journal (EDGE_CASES.md 3c) ----------
def test_open_journal_in_an_empty_folder_allows_writes(confirmed: Journal) -> None:
    confirmed.for_submitter().record_write_intent(INTENT)

    assert (confirmed.no_writes, confirmed.reader().write_intent_for(TASK)) == (None, INTENT)


# What an earlier run leaves in the state folder besides the journal. The last is the lost journal's own
# rollback file, which SQLite deletes when a new journal is opened beside it.
EARLIER_RUN = ("graph.sqlite", "checkpoints.sqlite", f"traces/{TASK}.jsonl", "journal.sqlite-journal")


def _leave(state_folder: Path, *files: str) -> None:
    for relative in files:
        path = state_folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"left by an earlier run")  # not empty: SQLite keeps an empty rollback file


@pytest.mark.parametrize("left", IGNORED_FILES, ids=IGNORED_FILES)
def test_open_journal_in_a_folder_holding_only_an_ignored_file_allows_writes(
    state_folder: Path, left: str
) -> None:
    _leave(state_folder, left)
    with _opened(state_folder) as journal:
        _seal_and_confirm(journal)

        journal.for_submitter().record_write_intent(INTENT)

        assert journal.reader().write_intent_for(TASK) == INTENT


@pytest.mark.parametrize("left", EARLIER_RUN, ids=EARLIER_RUN)
def test_open_journal_created_in_a_used_folder_sets_no_writes(state_folder: Path, left: str) -> None:
    _leave(state_folder, left)

    with _opened(state_folder) as journal:
        assert journal.no_writes == "journal_created_in_a_used_folder"


def test_open_journal_again_after_its_own_run_left_files_allows_writes(state_folder: Path) -> None:
    with _opened(state_folder):
        pass
    _leave(state_folder, *EARLIER_RUN)

    with _opened(state_folder) as again:
        assert again.no_writes is None


def test_open_journal_again_keeps_no_writes_after_the_earlier_files_are_gone(state_folder: Path) -> None:
    _leave(state_folder, "graph.sqlite")
    with _opened(state_folder):
        pass
    (state_folder / "graph.sqlite").unlink()

    with _opened(state_folder) as again:
        assert again.no_writes == "journal_created_in_a_used_folder"


def test_journal_created_in_a_used_folder_still_records_what_is_not_a_write(state_folder: Path) -> None:
    _leave(state_folder, "graph.sqlite")
    with _opened(state_folder) as journal:
        _seal_and_confirm(journal)
        journal.for_liaison().record_answer(TASK, ABOUT, ANSWER)
        journal.for_liaison().record_decline(DECLINE)
        journal.for_drafts().record_outcome(OUTCOME)

        reader = journal.reader()
        stored = (
            reader.sealed_drafts(TASK),
            reader.confirmation_for(SEALED.sealed_id),
            reader.answer_for(TASK, ABOUT),
            reader.decline_for(SEALED.sealed_id),
            reader.outcome_for(TASK),
        )
    assert stored == ((SEALED,), CONFIRMATION, ANSWER, DECLINE, OUTCOME)


@pytest.mark.parametrize("left", EARLIER_RUN, ids=EARLIER_RUN)
def test_record_write_intent_in_a_journal_created_in_a_used_folder_is_refused_as_no_writes(
    state_folder: Path, left: str
) -> None:
    _leave(state_folder, left)
    with _opened(state_folder) as journal:
        _seal_and_confirm(journal)

        with pytest.raises(JournalRefused) as refused:
            journal.for_submitter().record_write_intent(INTENT)

        stored = journal.reader().write_intent_for(TASK)
    assert ((refused.value.table, refused.value.rule), stored) == (("write_intents", "no_writes"), None)


# ---------- handles: who may write what ----------
HANDLES: dict[str, tuple[Callable[[Journal], object], set[str]]] = {
    "the root": (lambda journal: journal, set()),
    "reader": (Journal.reader, set()),
    "drafts": (Journal.for_drafts, {"record_sealed_draft", "record_outcome"}),
    "liaison": (
        Journal.for_liaison,
        {"record_answer", "record_confirmation", "record_hash_mismatch", "record_decline"},
    ),
    "submitter": (Journal.for_submitter, {"record_write_intent", "record_receipt"}),
}


@pytest.mark.parametrize(("handle", "expected"), HANDLES.values(), ids=HANDLES.keys())
def test_journal_handle_has_only_its_own_record_methods(
    journal: Journal, handle: Callable[[Journal], object], expected: set[str]
) -> None:
    assert {name for name in dir(handle(journal)) if name.startswith("record")} == expected


# ---------- sealed drafts ----------
def test_sealed_draft_recorded_reads_back_whole(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)

    assert journal.reader().sealed_drafts(TASK) == (SEALED,)


def test_sealed_drafts_recorded_out_of_order_read_in_attempt_order(journal: Journal) -> None:
    drafts = journal.for_drafts()
    drafts.record_sealed_draft(SECOND)
    drafts.record_sealed_draft(SEALED)

    assert journal.reader().sealed_drafts(TASK) == (SEALED, SECOND)


# ---------- answers ----------
def test_answer_recorded_reads_back_whole(journal: Journal) -> None:
    journal.for_liaison().record_answer(TASK, ABOUT, ANSWER)

    assert journal.reader().answer_for(TASK, ABOUT) == ANSWER


def test_record_answer_again_with_other_text_returns_the_first_answer(journal: Journal) -> None:
    liaison = journal.for_liaison()
    liaison.record_answer(TASK, ABOUT, ANSWER)

    stored = liaison.record_answer(TASK, ABOUT, Answer(answer_id="ANS-2", text="Only the morning"))

    assert stored == ANSWER


def test_record_answer_twice_leaves_one_row(journal: Journal, state_folder: Path) -> None:
    liaison = journal.for_liaison()
    liaison.record_answer(TASK, ABOUT, ANSWER)

    liaison.record_answer(TASK, ABOUT, ANSWER)

    assert _count(state_folder, "answers") == 1


def test_answer_count_counts_only_the_answers_of_its_task(journal: Journal) -> None:
    liaison = journal.for_liaison()
    liaison.record_answer(TASK, ABOUT, ANSWER)
    liaison.record_answer(TASK, About(type="task", id=TASK), ANSWER)
    liaison.record_answer("another-task", ABOUT, ANSWER)

    assert liaison.answer_count(TASK) == 2


# ---------- confirmations ----------
def test_confirmation_recorded_reads_back_whole(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)

    journal.for_liaison().record_confirmation(CONFIRMATION)

    assert journal.reader().confirmation_for(SEALED.sealed_id) == CONFIRMATION


def test_record_confirmation_again_returns_the_first_confirmation(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    liaison = journal.for_liaison()
    liaison.record_confirmation(CONFIRMATION)

    stored = liaison.record_confirmation(CONFIRMATION.model_copy(update={"confirmation_id": "C-2"}))

    assert stored == CONFIRMATION


def test_record_confirmation_twice_leaves_one_row(journal: Journal, state_folder: Path) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    liaison = journal.for_liaison()
    liaison.record_confirmation(CONFIRMATION)

    liaison.record_confirmation(CONFIRMATION)

    assert _count(state_folder, "confirmations") == 1


def test_record_confirmation_with_an_id_used_for_another_draft_is_refused_as_unique(journal: Journal) -> None:
    drafts = journal.for_drafts()
    drafts.record_sealed_draft(SEALED)
    drafts.record_sealed_draft(SECOND)
    liaison = journal.for_liaison()
    liaison.record_confirmation(CONFIRMATION)
    reused = Confirmation(sealed_id=SECOND.sealed_id, confirmation_id="C-1", service_hash=OTHER_HASH)

    with pytest.raises(JournalRefused) as refused:
        liaison.record_confirmation(reused)

    assert (refused.value.table, refused.value.rule) == ("confirmations", "unique")


# ---------- hash mismatches and declines ----------
def test_hash_mismatch_recorded_reads_back_whole(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)

    journal.for_liaison().record_hash_mismatch(MISMATCH)

    assert journal.reader().hash_mismatches(TASK) == (MISMATCH,)


def test_decline_recorded_reads_back_whole(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)

    journal.for_liaison().record_decline(DECLINE)

    assert journal.reader().decline_for(SEALED.sealed_id) == DECLINE


# ---------- confirmed draft (§5.1) ----------
def test_confirmed_draft_with_its_confirmation_is_returned(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(CONFIRMATION)

    assert journal.reader().confirmed_draft(TASK) == SEALED


def test_confirmed_draft_of_a_task_with_nothing_sealed_is_refused_as_no_sealed_draft(
    journal: Journal,
) -> None:
    with pytest.raises(NotConfirmed) as refused:
        journal.reader().confirmed_draft(TASK)

    assert refused.value.reason == "no_sealed_draft"


def test_confirmed_draft_sealed_and_never_confirmed_is_refused_as_not_confirmed(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)

    with pytest.raises(NotConfirmed) as refused:
        journal.reader().confirmed_draft(TASK)

    assert refused.value.reason == "not_confirmed"


def test_confirmed_draft_with_a_newer_unconfirmed_draft_is_refused_as_not_confirmed(journal: Journal) -> None:
    # Its ID sorts after the older draft's, so a read in ID order would find the older, confirmed one first.
    newer = sealed("S-2", attempt=2, material_hash=OTHER_HASH)
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(CONFIRMATION)
    journal.for_drafts().record_sealed_draft(newer)

    with pytest.raises(NotConfirmed) as refused:
        journal.reader().confirmed_draft(TASK)

    assert refused.value.reason == "not_confirmed"


def test_confirmed_draft_whose_confirmation_has_another_hash_is_refused_as_not_confirmed(
    journal: Journal, state_folder: Path
) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    # A file written by a connection without foreign keys can hold this row. The journal's own cannot.
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as plain:
        plain.execute("INSERT INTO confirmations VALUES (?, 'C-1', ?)", (SEALED.sealed_id, OTHER_HASH))
        plain.commit()

    with pytest.raises(NotConfirmed) as refused:
        journal.reader().confirmed_draft(TASK)

    assert refused.value.reason == "not_confirmed"


def _refusal_reason(journal: Journal) -> str:
    try:
        journal.reader().confirmed_draft(TASK)
    except NotConfirmed as refused:
        return refused.reason
    return "(returned the draft)"


def test_confirmed_draft_does_not_see_a_confirmation_before_its_commit(
    journal: Journal, state_folder: Path
) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        other.execute("INSERT INTO confirmations VALUES (?, 'C-1', ?)", (SEALED.sealed_id, HASH))

        during = _refusal_reason(journal)
        other.execute("COMMIT")
        after = journal.reader().confirmed_draft(TASK)

    assert (during, after) == ("not_confirmed", SEALED)


def _mismatch_on_the_confirmed_draft(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(CONFIRMATION)
    journal.for_liaison().record_hash_mismatch(MISMATCH)


def _mismatch_on_an_earlier_draft(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_hash_mismatch(MISMATCH)
    journal.for_drafts().record_sealed_draft(SECOND)
    journal.for_liaison().record_confirmation(SECOND_CONFIRMATION)


MISMATCHED = {
    "on the confirmed draft itself": _mismatch_on_the_confirmed_draft,
    "on an earlier draft of the task": _mismatch_on_an_earlier_draft,
}


@pytest.mark.parametrize("record", MISMATCHED.values(), ids=MISMATCHED.keys())
def test_confirmed_draft_of_a_task_with_a_hash_mismatch_is_refused_as_hash_mismatch(
    journal: Journal, record: Callable[[Journal], None]
) -> None:
    record(journal)

    with pytest.raises(NotConfirmed) as refused:
        journal.reader().confirmed_draft(TASK)

    assert refused.value.reason == "hash_mismatch"


# ---------- write intents and receipts ----------
def test_write_intent_recorded_reads_back_whole(confirmed: Journal) -> None:
    confirmed.for_submitter().record_write_intent(INTENT)

    assert confirmed.reader().write_intent_for(TASK) == INTENT


def _same_journal(journal: Journal, state_folder: Path) -> AbstractContextManager[Journal]:
    return nullcontext(journal)


def _second_journal(journal: Journal, state_folder: Path) -> AbstractContextManager[Journal]:
    return _opened(state_folder)


SECOND_WRITERS = {"same connection": _same_journal, "second journal on the folder": _second_journal}


@pytest.mark.parametrize("writer", SECOND_WRITERS.values(), ids=SECOND_WRITERS.keys())
def test_record_write_intent_second_for_a_task_is_refused_and_the_first_kept(
    confirmed: Journal, state_folder: Path, writer: Callable[[Journal, Path], AbstractContextManager[Journal]]
) -> None:
    confirmed.for_submitter().record_write_intent(INTENT)
    again = INTENT.model_copy(update={"before": ()})

    with writer(confirmed, state_folder) as journal, pytest.raises(JournalRefused) as refused:
        journal.for_submitter().record_write_intent(again)

    stored = confirmed.reader().write_intent_for(TASK)
    assert ((refused.value.table, refused.value.rule), stored) == (("write_intents", "unique"), INTENT)


RECEIPTS = {
    status: WriteResult(status=status, record_id="TS-3", state="submitted")
    for status in ("written", "recovered")
}


@pytest.mark.parametrize("receipt", RECEIPTS.values(), ids=RECEIPTS.keys())
def test_receipt_recorded_reads_back_whole(confirmed: Journal, receipt: WriteResult) -> None:
    submitter = confirmed.for_submitter()
    submitter.record_write_intent(INTENT)

    submitter.record_receipt(TASK, receipt)

    assert confirmed.reader().receipt_for(TASK) == receipt


# ---------- outcomes ----------
def test_outcome_recorded_reads_back_whole(journal: Journal) -> None:
    journal.for_drafts().record_outcome(OUTCOME)

    assert journal.reader().outcome_for(TASK) == OUTCOME


# ---------- foreign keys ----------
def test_connection_without_foreign_keys_accepts_a_confirmation_of_nothing(
    journal: Journal, state_folder: Path
) -> None:
    # Sanity check of the setting: SQLite ignores every REFERENCES unless the connection turns them on.
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as plain:
        plain.execute("INSERT INTO confirmations VALUES ('S-9', 'C-9', ?)", (HASH,))
        plain.commit()

        assert plain.execute("SELECT count(*) FROM confirmations").fetchone() == (1,)


def test_record_confirmation_of_a_draft_never_sealed_is_refused_as_foreign_key(journal: Journal) -> None:
    with pytest.raises(JournalRefused) as refused:
        journal.for_liaison().record_confirmation(CONFIRMATION)

    assert (refused.value.table, refused.value.rule) == ("confirmations", "foreign_key")


# ---------- refusals ----------
def _second_draft_under_one_attempt(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_drafts().record_sealed_draft(sealed("S-5"))


def _second_decline(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_decline(DECLINE)
    journal.for_liaison().record_decline(DECLINE)


def _second_outcome(journal: Journal) -> None:
    journal.for_drafts().record_outcome(OUTCOME)
    journal.for_drafts().record_outcome(OUTCOME.model_copy(update={"final": False}))


def _mismatch_of_a_hash_never_sealed(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    never_sealed = HashMismatch(
        sealed_id=SEALED.sealed_id, confirmation_id="C-9", sealed_hash=OTHER_HASH, service_hash=HASH
    )
    journal.for_liaison().record_hash_mismatch(never_sealed)


def _write_intent_with_no_confirmation(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_submitter().record_write_intent(INTENT)


def _receipt_with_no_write_intent(journal: Journal) -> None:
    journal.for_submitter().record_receipt(TASK, RECEIPTS["written"])


def _outcome_both_final_and_retryable(journal: Journal) -> None:
    journal.for_drafts().record_outcome(OUTCOME.model_copy(update={"retryable": True}))


def _receipt_of_a_write_that_did_not_land(journal: Journal) -> None:
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(CONFIRMATION)
    journal.for_submitter().record_write_intent(INTENT)
    journal.for_submitter().record_receipt(TASK, WriteResult(status="uncertain"))


def _write_intent_after_a_hash_mismatch(journal: Journal) -> None:
    _mismatch_on_the_confirmed_draft(journal)
    journal.for_submitter().record_write_intent(INTENT)


REFUSALS = {
    "second draft under one attempt": (_second_draft_under_one_attempt, ("sealed_drafts", "unique")),
    "second decline of a draft": (_second_decline, ("declines", "unique")),
    "second outcome of a task": (_second_outcome, ("outcomes", "unique")),
    "mismatch of a hash never sealed": (_mismatch_of_a_hash_never_sealed, ("hash_mismatches", "foreign_key")),
    "write intent with no confirmation": (
        _write_intent_with_no_confirmation,
        ("write_intents", "foreign_key"),
    ),
    "receipt with no write intent": (_receipt_with_no_write_intent, ("receipts", "foreign_key")),
    "outcome both final and retryable": (_outcome_both_final_and_retryable, ("outcomes", "check")),
    "receipt of a write that did not land": (_receipt_of_a_write_that_did_not_land, ("receipts", "not_null")),
    "write intent after a hash mismatch": (
        _write_intent_after_a_hash_mismatch,
        ("write_intents", "hash_mismatch"),
    ),
}


@pytest.mark.parametrize(("record", "expected"), REFUSALS.values(), ids=REFUSALS.keys())
def test_record_that_breaks_a_table_rule_raises_journal_refused_naming_table_and_rule(
    journal: Journal, record: Callable[[Journal], None], expected: tuple[str, str]
) -> None:
    with pytest.raises(JournalRefused) as refused:
        record(journal)

    assert (refused.value.table, refused.value.rule) == expected


def test_record_after_a_refused_record_is_stored(journal: Journal) -> None:
    drafts = journal.for_drafts()
    drafts.record_sealed_draft(SEALED)
    with pytest.raises(JournalRefused):
        drafts.record_sealed_draft(SEALED)

    drafts.record_sealed_draft(SECOND)

    assert journal.reader().sealed_drafts(TASK) == (SEALED, SECOND)


def test_journal_refused_text_holds_no_value_from_the_refused_row(journal: Journal) -> None:
    marked = sealed(MARKER)
    drafts = journal.for_drafts()
    drafts.record_sealed_draft(marked)

    with pytest.raises(JournalRefused) as refused:
        drafts.record_sealed_draft(marked)

    assert MARKER not in f"{refused.value!s} {refused.value!r}"


def test_journal_refused_carries_no_sqlite_error_as_cause_or_context(journal: Journal) -> None:
    drafts = journal.for_drafts()
    drafts.record_sealed_draft(SEALED)

    with pytest.raises(JournalRefused) as refused:
        drafts.record_sealed_draft(SEALED)

    assert (refused.value.__cause__, refused.value.__context__) == (None, None)
