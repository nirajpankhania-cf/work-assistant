"""The Timesheet plug-in as the kernel loads it. Every value is invented."""

from datetime import date
from typing import Any

import pytest

from core import contracts as c
from core.orchestration.registry import load_specs
from core.router.decide import decide
from workflows.timesheet.rules import InternalCodes
from workflows.timesheet.spec import TEMPLATES, timesheet_spec
from workflows.timesheet.specialist import TimesheetProposal

SPEC = timesheet_spec(("POL-NOW",), InternalCodes(admin="ADMIN-CODE", training="TRAINING-CODE"))
MONDAY = date(2031, 3, 3)
SETTLED = c.TimesheetFacts(
    week_start=MONDAY,
    entries=(c.Entry(day=MONDAY, code="PROJECT-CODE", minutes=450),),
    confirmed_minutes=450,
    open_items=(),
)
OPEN = SETTLED.model_copy(update={"open_items": ("EVENT-1",)})
NO_WEEK = c.TimesheetFacts(week_start=None, entries=(), confirmed_minutes=0, open_items=())
FILED = c.Finding(
    finding_id="F-1",
    agent="timesheet",
    kind="existing_timesheet",
    subject_id="SHEET-1",
    support=("SHEET-1",),
)
DRAFT = c.TimesheetDraft(employee_id="E-7", week_start=MONDAY, entries=SETTLED.entries)
PROPOSALS: dict[str, tuple[TimesheetProposal, tuple[str, str]]] = {
    "a settled week": (
        TimesheetProposal(facts=SETTLED, draft=DRAFT, write_extras=c.TimesheetExtras()),
        ("submit", "confirmed"),
    ),
    "a week already filed": (
        TimesheetProposal(facts=SETTLED, findings=(FILED,)),
        ("no_action", "already_recorded"),
    ),
    "no week": (TimesheetProposal(facts=NO_WEEK), ("clarify", "record_unresolved")),
    "time with no code": (
        TimesheetProposal(facts=SETTLED, blockers=("unallocated_time",)),
        ("clarify", "blocked"),
    ),
}


def _told(facts: c.TimesheetFacts, action: Any, state: str) -> str:
    """The template filled from the brief, as the Messenger will fill it."""
    route = c.RouteDecision(action="clarify", reason="declined")
    brief = SPEC.brief_builder(route, TimesheetProposal(facts=facts), state)
    return TEMPLATES[action, state].format(**{slot.slot: slot.phrase for slot in brief.slots})


def test_timesheet_spec_is_one_the_kernel_loads() -> None:
    assert load_specs([SPEC]) == {"timesheet": SPEC}


@pytest.mark.parametrize("case", PROPOSALS)
def test_proposal_is_routed_to_its_action(case: str) -> None:
    proposal, wanted = PROPOSALS[case]

    route = decide(SPEC.action_rows, proposal)

    assert (route.action, route.reason) == wanted


# ---------- messages ----------
def test_templates_are_exactly_the_pairs_the_action_rows_can_show() -> None:
    assert set(TEMPLATES) == {(row.action, state) for row in SPEC.action_rows for state in row.states}


@pytest.mark.parametrize("facts", [SETTLED, OPEN, NO_WEEK], ids=["settled", "open", "no week"])
@pytest.mark.parametrize("key", TEMPLATES, ids=["/".join(key) for key in TEMPLATES])
def test_template_filled_from_its_brief_is_long_enough_for_the_output_contract(
    key: tuple[c.Action, str], facts: c.TimesheetFacts
) -> None:
    assert len(_told(facts, *key)) >= 120


def test_clarify_message_names_the_open_entry() -> None:
    assert "EVENT-1" in _told(OPEN, "clarify", "draft")


def test_clarify_message_with_no_week_asks_which_week() -> None:
    assert "which week you mean" in _told(NO_WEEK, "clarify", "draft")


def test_submitted_message_never_says_the_week_is_approved() -> None:
    assert "Nothing is approved yet" in _told(SETTLED, "submit", "submitted_pending_manager")
