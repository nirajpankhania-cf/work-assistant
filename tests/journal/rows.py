"""Journal rows shared by the tests and by the child process in test_crash.py."""

from datetime import UTC, date, datetime

from core.contracts import (
    About,
    Confirmation,
    Declined,
    Entry,
    HashMismatch,
    SealedDraft,
    TimesheetDraft,
    TimesheetExtras,
    TimesheetFacts,
    TimesheetOutcome,
)
from core.journal import StoredOutcome, WriteIntent
from core.records import Answer

TASK = "WA-D003"
HASH = "a" * 64
OTHER_HASH = "b" * 64
MONDAY = date(2026, 7, 13)


def sealed(sealed_id: str = "S-1", attempt: int = 1, material_hash: str = HASH) -> SealedDraft:
    draft = TimesheetDraft(
        employee_id="E-1042",
        week_start=MONDAY,
        entries=(Entry(day=MONDAY, code="PRJ-1", minutes=60 * attempt),),
    )
    return SealedDraft(
        sealed_id=sealed_id,
        task_id=TASK,
        draft_attempt=attempt,
        material=draft,
        write_extras=TimesheetExtras(),
        material_hash=material_hash,
    )


SEALED = sealed()
# Its ID sorts before the first, so ID order is not attempt order.
SECOND = sealed("S-0", attempt=2, material_hash=OTHER_HASH)
CONFIRMATION = Confirmation(sealed_id=SEALED.sealed_id, confirmation_id="C-1", service_hash=HASH)
SECOND_CONFIRMATION = Confirmation(sealed_id=SECOND.sealed_id, confirmation_id="C-2", service_hash=OTHER_HASH)
ABOUT = About(type="event", id="EV-1")
ANSWER = Answer(answer_id="ANS-1", text="The workshop with the client, all of it")
MISMATCH = HashMismatch(
    sealed_id=SEALED.sealed_id, confirmation_id="C-9", sealed_hash=HASH, service_hash=OTHER_HASH
)
DECLINE = Declined(sealed_id=SEALED.sealed_id, reading="field_wrong", fields=("entries", "week_start"))
INTENT = WriteIntent(
    task_id=TASK,
    sealed_id=SEALED.sealed_id,
    started=datetime(2026, 7, 17, 9, 30, tzinfo=UTC),
    before=("TS-1", "TS-2"),
)
OUTCOME = StoredOutcome(
    outcome=TimesheetOutcome(
        task_id=TASK,
        action="submit",
        policy_ids=("POL-1",),
        receipt_ref="TS-3",
        workflow_state="submitted",
        citations=(),
        follow_up_questions=(),
        employee_message="Your timesheet for the week of 13 July is submitted. " * 3,
        facts=TimesheetFacts(
            week_start=MONDAY,
            entries=(Entry(day=MONDAY, code="PRJ-1", minutes=60),),
            confirmed_minutes=60,
            open_items=(),
        ),
    ),
    final=True,
    retryable=False,
)
