"""Every combination of what the rules can be given, not a sample of them (§4.2)."""

import itertools
from dataclasses import replace
from datetime import date, time
from typing import Any, get_args

from core import contracts as c
from core.ports.graph_store import CodeRow, TimesheetRow, TotalRow, TravelCodeRow
from workflows.timesheet.rules import (
    InternalCodes,
    OpenEvent,
    Ruling,
    Session,
    Stated,
    Week,
    draft,
    session,
    settle,
)

INTERNAL = InternalCodes(admin="ADMIN-CODE", training="TRAINING-CODE")
MONDAY = date(2031, 3, 3)
SPAN = c.Span(source_id="NOTE-1", quote="what the employee wrote")

# ---------- session ----------
CODES = [(), (CodeRow(code="PROJECT-CODE"),), (CodeRow(code="PROJECT-CODE"), CodeRow(code="OTHER-CODE"))]
ONE_TRIP = TravelCodeRow(code="TRIP-CODE", request_id="TRIP-1")
TRIPS = [(), (ONE_TRIP,), (ONE_TRIP, TravelCodeRow(code="TRIP-CODE-2", request_id="TRIP-2"))]
STATED = [
    Stated(
        claim_id="CLAIM-1",
        claim=c.WorkClaim(day=MONDAY, minutes=90, category=category, span=SPAN),
        codes=codes,
        trips=trips,
    )
    for category, codes, trips in itertools.product(get_args(c.WorkCategory), CODES, TRIPS)
]


def _made(category: str, **rows: Any) -> set[tuple[str, str | None]]:
    """The kind of result and its code, for every case of the category that has these rows."""
    return {
        (type(made).__name__, made.code if isinstance(made, Session) else None)
        for stated in STATED
        if stated.claim.category == category
        and all(getattr(stated, name) == row for name, row in rows.items())
        for made in [session(stated, INTERNAL, MONDAY)]
    }


def test_the_stated_cases_are_every_combination() -> None:
    assert len(STATED) == 5 * 3 * 3


def test_internal_work_is_always_counted_whatever_the_rows_say() -> None:
    assert (_made("admin"), _made("training")) == (
        {("Session", "ADMIN-CODE")},
        {("Session", "TRAINING-CODE")},
    )


def test_project_work_is_counted_only_with_one_q1_row_whatever_the_trips_say() -> None:
    assert (
        _made("project", codes=CODES[0]),
        _made("project", codes=CODES[1]),
        _made("project", codes=CODES[2]),
    ) == (
        {("Finding", None)},
        {("Session", "PROJECT-CODE")},
        {("Finding", None)},
    )


def test_travel_time_is_counted_only_with_one_q1b_row_whatever_the_project_rows_say() -> None:
    assert (
        _made("travel", trips=TRIPS[0]),
        _made("travel", trips=TRIPS[1]),
        _made("travel", trips=TRIPS[2]),
    ) == (
        {("Finding", None)},
        {("Session", "TRIP-CODE")},
        {("Finding", None)},
    )


def test_a_claim_that_is_not_work_is_never_counted_and_never_a_finding() -> None:
    assert _made("not_work") == {("NoneType", None)}


def test_every_counted_session_keeps_the_claim_and_cites_its_span_first() -> None:
    wrong = [
        stated
        for stated in STATED
        for made in [session(stated, INTERNAL, MONDAY)]
        if isinstance(made, Session)
        and (
            (made.day, made.minutes, made.category) != (MONDAY, 90, stated.claim.category)
            or made.decision.supported_by[0] != c.Support(source_id="NOTE-1", quote=SPAN.quote)
        )
    ]

    assert wrong == []


# ---------- settle ----------
MEETING = OpenEvent(event_id="EVENT-1", day=MONDAY, start=time(9), end=time(10), is_hold=False)
HOLD = OpenEvent(event_id="EVENT-2", day=MONDAY, start=time(14), end=time(15), is_hold=True)
IN_WEEK = TotalRow(day=MONDAY, code="PROJECT-CODE", minutes=300)
SATURDAY = TotalRow(day=date(2031, 3, 8), code="PROJECT-CODE", minutes=45)
UNALLOCATED = c.Finding(
    finding_id="code_unresolved:CLAIM-9",
    agent="timesheet",
    kind="code_unresolved",
    subject_id="CLAIM-9",
    support=("N",),
)
OPEN = [
    (),
    (MEETING,),
    (HOLD,),
    (replace(HOLD, asked=True),),
    (MEETING, replace(HOLD, asked=True)),
    (replace(MEETING, asked=True), replace(HOLD, asked=True)),
]
WEEKS = [
    Week(week_start=MONDAY, totals=totals, open=opened, unallocated=unallocated, existing=existing)
    for totals, opened, unallocated, existing in itertools.product(
        [(), (IN_WEEK,), (SATURDAY,), (IN_WEEK, SATURDAY)],
        OPEN,
        [(), (UNALLOCATED,)],
        [(), (TimesheetRow(timesheet_id="SHEET-1", state="any"),)],
    )
]
RULED = [(week, settle(week)) for week in WEEKS]


def _proposal(ruling: Ruling) -> c.Proposal[c.TimesheetFacts, c.TimesheetDraft]:
    """As the agent will hand it on. The contract refuses a draft with anything still open."""
    made = draft(ruling, "EMPLOYEE-1")
    return c.Proposal[c.TimesheetFacts, c.TimesheetDraft](
        facts=ruling.facts,
        draft=made,
        write_extras=c.TimesheetExtras() if made else None,
        needs=ruling.needs,
        blockers=ruling.blockers,
        findings=ruling.findings,
    )


def test_the_weeks_are_every_combination() -> None:
    assert len(WEEKS) == 4 * 6 * 2 * 2


def test_every_week_gives_one_of_the_four_results_and_a_proposal_the_contract_accepts() -> None:
    assert {(ruling.result, type(_proposal(ruling)).__name__) for _, ruling in RULED} == {
        (result, "Proposal[TimesheetFacts, TimesheetDraft]")
        for result in ("submit", "ask", "clarify", "nothing_to_do")
    }


def test_a_week_is_submitted_only_with_work_in_it_and_nothing_open_unallocated_or_already_filed() -> None:
    settled = [
        week
        for week in WEEKS
        if IN_WEEK in week.totals and not (week.open or week.unallocated or week.existing)
    ]

    assert [week for week, ruling in RULED if ruling.result == "submit"] == settled


def test_a_draft_is_built_for_a_submitted_week_and_for_no_other() -> None:
    wrong = [
        week for week, ruling in RULED if (ruling.result == "submit") != (draft(ruling, "E") is not None)
    ]

    assert wrong == []


def test_a_week_that_already_has_a_timesheet_never_writes_and_never_asks() -> None:
    assert {(r.result, r.needs, r.blockers) for week, r in RULED if week.existing} == {
        ("nothing_to_do", (), ())
    }


def test_the_questions_are_exactly_the_open_entries_not_yet_asked_about() -> None:
    wrong = [
        week
        for week, ruling in RULED
        if not week.existing
        and [need.about.id for need in ruling.needs]
        != [event.event_id for event in week.open if not event.asked]
    ]

    assert wrong == []


def test_a_week_is_asked_about_exactly_when_it_has_a_question() -> None:
    assert [w for w, ruling in RULED if (ruling.result == "ask") != bool(ruling.needs)] == []


def test_unallocated_time_blocks_exactly_the_weeks_that_end_as_clarify() -> None:
    assert {(ruling.result == "clarify", ruling.blockers) for _, ruling in RULED} == {
        (True, ("unallocated_time",)),
        (False, ()),
    }


def test_the_open_items_are_always_every_open_entry() -> None:
    wrong = [w for w, r in RULED if r.facts.open_items != tuple(event.event_id for event in w.open)]

    assert wrong == []


def test_the_entries_are_always_the_totals_inside_the_week() -> None:
    wrong = [
        week
        for week, ruling in RULED
        if [(e.day, e.minutes) for e in ruling.facts.entries] != [(MONDAY, 300)] * (IN_WEEK in week.totals)
    ]

    assert wrong == []


def test_a_question_says_only_the_id_the_day_and_the_times() -> None:
    names = {name for _, ruling in RULED for need in ruling.needs for name, _ in need.template_vars}

    assert names == {"event_id", "day", "start", "end"}
