import contextlib
from datetime import date
from pathlib import Path

import pytest

from core.contracts import CommentExtras, ContractError, Entry, TimesheetDraft, TimesheetExtras
from core.guards.preflight import seal
from core.journal import Journal, open_journal
from tests.guards.service import runtime

TASK = "T-1"
MONDAY = date(2031, 3, 3)
DRAFT = TimesheetDraft(
    employee_id="E-1",
    week_start=MONDAY,
    entries=(Entry(day=MONDAY, code="C-1", minutes=60), Entry(day=MONDAY, code="C-2", minutes=30)),
)

SECOND_DRAFT = TimesheetDraft(
    employee_id="E-1", week_start=MONDAY, entries=(Entry(day=MONDAY, code="C-1", minutes=90),)
)

SAME_DRAFT = TimesheetDraft.model_validate_json(DRAFT.model_dump_json())
REORDERED_DRAFT = TimesheetDraft(employee_id="E-1", week_start=MONDAY, entries=tuple(reversed(DRAFT.entries)))


def test_seal_read_back_from_the_journal_equals_the_sealed_draft(journal: Journal) -> None:
    sealed = seal(journal.for_drafts(), TASK, DRAFT, TimesheetExtras())

    assert journal.reader().sealed_drafts(TASK) == (sealed,)


def test_seal_second_draft_of_a_task_is_a_new_row_with_attempt_two(journal: Journal) -> None:
    drafts = journal.for_drafts()
    seal(drafts, TASK, DRAFT, TimesheetExtras())

    seal(drafts, TASK, SECOND_DRAFT, TimesheetExtras())

    assert [row.draft_attempt for row in drafts.sealed_drafts(TASK)] == [1, 2]


def test_seal_second_draft_of_a_task_leaves_the_first_row_unchanged(journal: Journal) -> None:
    drafts = journal.for_drafts()
    first = seal(drafts, TASK, DRAFT, TimesheetExtras())

    seal(drafts, TASK, SECOND_DRAFT, TimesheetExtras())

    assert drafts.sealed_drafts(TASK)[0] == first


def test_seal_hash_equals_the_service_hash_of_the_draft(journal: Journal) -> None:
    sealed = seal(journal.for_drafts(), TASK, DRAFT, TimesheetExtras())

    assert sealed.material_hash == runtime.digest(runtime.material(DRAFT.model_dump(mode="json")))


def test_seal_with_extras_of_another_kind_is_refused(journal: Journal) -> None:
    with pytest.raises(ContractError):
        seal(journal.for_drafts(), TASK, DRAFT, CommentExtras(text="Follow-up on this request"))


def test_seal_with_extras_of_another_kind_writes_no_row(journal: Journal) -> None:
    drafts = journal.for_drafts()

    with contextlib.suppress(ContractError):
        seal(drafts, TASK, DRAFT, CommentExtras(text="Follow-up on this request"))

    assert drafts.sealed_drafts(TASK) == ()


def test_seal_of_the_same_draft_in_another_journal_has_the_same_sealed_id(
    journal: Journal, tmp_path: Path
) -> None:
    with contextlib.closing(open_journal(tmp_path / "other")) as other:
        theirs = seal(other.for_drafts(), TASK, SAME_DRAFT, TimesheetExtras())

        assert seal(journal.for_drafts(), TASK, DRAFT, TimesheetExtras()).sealed_id == theirs.sealed_id


def test_seal_first_draft_of_another_task_is_attempt_one(journal: Journal) -> None:
    drafts = journal.for_drafts()
    seal(drafts, TASK, DRAFT, TimesheetExtras())

    other = seal(drafts, "T-2", DRAFT, TimesheetExtras())

    assert other.draft_attempt == 1


def test_seal_hash_of_drafts_differing_only_in_entry_order_is_the_same(journal: Journal) -> None:
    drafts = journal.for_drafts()
    first = seal(drafts, TASK, DRAFT, TimesheetExtras())

    second = seal(drafts, TASK, REORDERED_DRAFT, TimesheetExtras())

    assert first.material_hash == second.material_hash
