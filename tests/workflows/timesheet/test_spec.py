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


def test_submitted_message_writes_the_week_and_the_time_as_people_do() -> None:
    text = _told(SETTLED, "submit", "submitted_pending_manager")

    assert ("the week starting Monday 3 March." in text, "7 hours 30 minutes of work" in text) == (True, True)


def _worked(*entries: tuple[str, int]) -> c.TimesheetFacts:
    """A settled week with this time on each code, one day each."""
    made = tuple(
        c.Entry(day=date(2031, 3, 3 + place), code=code, minutes=minutes)
        for place, (code, minutes) in enumerate(entries)
    )
    total = sum(minutes for _, minutes in entries)
    return c.TimesheetFacts(week_start=MONDAY, entries=made, confirmed_minutes=total, open_items=())


def test_submitted_message_gives_the_hours_of_each_code_most_first() -> None:
    facts = _worked(("CODE-B", 90), ("CODE-A", 240), ("CODE-B", 60), ("CODE-C", 30))

    text = _told(facts, "submit", "submitted_pending_manager")

    wanted = "4 hours on CODE-A, 2 hours 30 minutes on CODE-B and 30 minutes on CODE-C."
    assert f"7 hours of work: {wanted}" in text


@pytest.mark.parametrize(
    ("facts", "written"),
    [
        (_worked(("CODE-A", 480)), "8 hours of work, all on CODE-A."),
        (_worked(*((f"CODE-{n}", 60) for n in range(5))), "5 hours of work."),
    ],
    ids=["one code", "too many codes to list"],
)
def test_submitted_message_stays_short(facts: c.TimesheetFacts, written: str) -> None:
    assert written in _told(facts, "submit", "submitted_pending_manager")


def test_clarify_message_lists_the_open_entries_after_a_colon() -> None:
    two = SETTLED.model_copy(update={"open_items": ("EVENT-1", "EVENT-2")})

    text = _told(two, "clarify", "draft")

    assert "what you did in these calendar entries: EVENT-1; EVENT-2." in text


def test_message_about_a_week_across_two_years_gives_the_year() -> None:
    new_year = SETTLED.model_copy(update={"week_start": date(2031, 12, 29)})

    text = _told(new_year, "submit", "submitted_pending_manager")

    assert "the week starting Monday 29 December 2031." in text
