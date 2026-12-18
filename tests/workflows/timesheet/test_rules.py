"""The Timesheet rules, against the time policy in force. Each test names the clause it checks.

Clauses of the time policy, numbered as the policy numbers them:
  C1 the week   C2 sources of record   C3 counting once   C4 entries that need the employee
  C5 canceled sessions   C6 open items   C7 charge codes   C8 travel time   C9 private entries
C10 (the state after submission) is not a rule over these facts.
Every value below is invented. None comes from the development data.
"""

from dataclasses import replace
from datetime import date, time
from typing import Any

import pytest

from core import contracts as c
from core.ports.graph_store import CodeRow, TimesheetRow, TotalRow, TravelCodeRow
from workflows.timesheet.rules import (
    Answered,
    InternalCodes,
    OpenEvent,
    Session,
    Stated,
    Week,
    answered,
    draft,
    session,
    settle,
)

INTERNAL = InternalCodes(admin="ADMIN-CODE", training="TRAINING-CODE")
MONDAY = date(2031, 3, 3)
TUESDAY = date(2031, 3, 4)
SPAN = c.Span(source_id="NOTE-1", quote="five hours on the project")
MEETING = OpenEvent(event_id="EVENT-1", day=TUESDAY, start=time(15, 15), end=time(16, 15), is_hold=False)
HOLD = OpenEvent(event_id="EVENT-2", day=TUESDAY, start=time(10), end=time(12), is_hold=True)
UNALLOCATED = c.Finding(
    finding_id="code_unresolved:CLAIM-9",
    agent="timesheet",
    kind="code_unresolved",
    subject_id="CLAIM-9",
    support=("NOTE-9",),
)


def _claim(category: Any = "project", minutes: int = 300, day: date = MONDAY) -> c.WorkClaim:
    return c.WorkClaim(day=day, minutes=minutes, category=category, span=SPAN)


def _stated(category: Any = "project", **known: Any) -> Stated:
    return Stated(**{"claim_id": "CLAIM-1", "claim": _claim(category), **known})


def _total(day: date, code: str, minutes: int) -> TotalRow:
    return TotalRow(day=day, code=code, minutes=minutes)


def _entry(day: date, code: str, minutes: int) -> c.Entry:
    return c.Entry(day=day, code=code, minutes=minutes)


TOTAL = _total(MONDAY, "PROJECT-CODE", 300)


# ---------- session: C7 charge codes ----------
def test_session_for_project_work_takes_the_code_of_the_one_q1_row() -> None:
    made = session(_stated(codes=(CodeRow(code="PROJECT-CODE"),)), INTERNAL, MONDAY)

    assert isinstance(made, Session) and (made.day, made.minutes, made.code) == (MONDAY, 300, "PROJECT-CODE")


@pytest.mark.parametrize(
    ("category", "code"), [("admin", "ADMIN-CODE"), ("training", "TRAINING-CODE")], ids=["admin", "training"]
)
def test_session_for_internal_work_takes_the_code_the_policy_names(category: str, code: str) -> None:
    made = session(_stated(category), INTERNAL, MONDAY)

    assert isinstance(made, Session) and made.code == code


# ---------- settle: C1 the week's entries ----------
def test_settle_with_nothing_open_gives_one_entry_for_each_total_of_q2b() -> None:
    totals = (
        _total(MONDAY, "PROJECT-CODE", 300),
        _total(MONDAY, "ADMIN-CODE", 60),
        _total(TUESDAY, "PROJECT-CODE", 420),
    )

    ruling = settle(Week(week_start=MONDAY, totals=totals))

    assert (ruling.result, ruling.facts) == (
        "submit",
        c.TimesheetFacts(
            week_start=MONDAY,
            entries=(
                _entry(MONDAY, "ADMIN-CODE", 60),
                _entry(MONDAY, "PROJECT-CODE", 300),
                _entry(TUESDAY, "PROJECT-CODE", 420),
            ),
            confirmed_minutes=780,
            open_items=(),
        ),
    )


@pytest.mark.parametrize(
    "rows", [(), (CodeRow(code="OLD-CODE"), CodeRow(code="NEW-CODE"))], ids=["no row", "two rows"]
)
def test_session_for_project_work_without_exactly_one_q1_row_is_a_finding_and_no_session(rows: Any) -> None:
    made = session(_stated(codes=rows), INTERNAL, MONDAY)

    assert made == c.Finding(
        finding_id="code_unresolved:CLAIM-1",
        agent="timesheet",
        kind="code_unresolved",
        subject_id="CLAIM-1",
        support=("NOTE-1",),
    )


# ---------- settle: C7 time with no charge code ----------
def test_settle_with_time_that_has_no_code_gives_clarify_with_the_settled_entries() -> None:
    week = Week(week_start=MONDAY, totals=(_total(MONDAY, "ADMIN-CODE", 60),), unallocated=(UNALLOCATED,))

    ruling = settle(week)

    assert (ruling.result, ruling.blockers, ruling.findings, ruling.facts.entries) == (
        "clarify",
        ("unallocated_time",),
        (UNALLOCATED,),
        (_entry(MONDAY, "ADMIN-CODE", 60),),
    )


# ---------- settle: C4 entries that need the employee ----------
def test_settle_open_meeting_gives_a_question_with_its_id_day_and_times_and_nothing_else() -> None:
    ruling = settle(Week(week_start=MONDAY, open=(MEETING,)))

    assert ruling.needs == (
        c.QuestionNeed(
            about=c.About(type="event", id="EVENT-1"),
            reason="uncovered_event",
            field="unallocated_time",
            template_vars=(
                ("event_id", "EVENT-1"),
                ("day", "2031-03-04"),
                ("start", "15:15"),
                ("end", "16:15"),
            ),
        ),
    )


def test_settle_open_meeting_is_asked_about_and_the_week_keeps_its_settled_entries() -> None:
    ruling = settle(Week(week_start=MONDAY, totals=(_total(MONDAY, "ADMIN-CODE", 60),), open=(MEETING,)))

    assert (ruling.result, ruling.facts) == (
        "ask",
        c.TimesheetFacts(
            week_start=MONDAY,
            entries=(_entry(MONDAY, "ADMIN-CODE", 60),),
            confirmed_minutes=60,
            open_items=("EVENT-1",),
        ),
    )


def test_settle_open_entries_are_put_in_the_order_of_the_week_whatever_order_q2a_gave() -> None:
    def at(event_id: str, day: date, hour: int) -> OpenEvent:
        return OpenEvent(event_id=event_id, day=day, start=time(hour), end=time(hour + 1), is_hold=False)

    late, early, first = at("EVENT-A", MONDAY, 15), at("EVENT-C", MONDAY, 9), at("EVENT-B", MONDAY, 9)

    ruling = settle(Week(week_start=MONDAY, open=(late, early, first)))

    assert (ruling.facts.open_items, tuple(need.about.id for need in ruling.needs)) == (
        ("EVENT-B", "EVENT-C", "EVENT-A"),
        ("EVENT-B", "EVENT-C", "EVENT-A"),
    )


def test_settle_open_entry_beside_time_with_no_code_reports_both() -> None:
    unallocated = c.Finding(
        finding_id="code_unresolved:CLAIM-1",
        agent="timesheet",
        kind="code_unresolved",
        subject_id="CLAIM-1",
        support=("NOTE-1",),
    )

    ruling = settle(Week(week_start=MONDAY, open=(MEETING,), unallocated=(unallocated,)))

    assert (ruling.result, [f.kind for f in ruling.findings]) == (
        "ask",
        ["uncovered_event", "code_unresolved"],
    )


@pytest.mark.parametrize("category", ["admin", "training"])
def test_session_decision_for_internal_work_names_the_clause_that_names_the_code(category: str) -> None:
    made = session(_stated(category), INTERNAL, MONDAY)

    assert isinstance(made, Session) and made.decision.rule == "C7"


def test_settle_open_entry_is_reported_as_a_finding_about_that_entry() -> None:
    ruling = settle(Week(week_start=MONDAY, open=(MEETING,)))

    assert ruling.findings == (
        c.Finding(
            finding_id="uncovered_event:EVENT-1",
            agent="timesheet",
            kind="uncovered_event",
            subject_id="EVENT-1",
            support=("EVENT-1",),
        ),
    )


def test_settle_open_hold_is_asked_about_as_a_hold() -> None:
    ruling = settle(Week(week_start=MONDAY, open=(HOLD,)))

    assert [(need.about.id, need.reason) for need in ruling.needs] == [("EVENT-2", "hold")]


# ---------- settle: C6 open items after the answers ----------
def test_settle_entry_left_open_by_its_answer_gives_clarify_and_is_not_asked_about_again() -> None:
    week = Week(
        week_start=MONDAY, totals=(_total(MONDAY, "ADMIN-CODE", 60),), open=(replace(HOLD, asked=True),)
    )

    ruling = settle(week)

    assert (ruling.result, ruling.needs, ruling.blockers, ruling.facts.open_items) == (
        "clarify",
        (),
        ("unallocated_time",),
        ("EVENT-2",),
    )


# ---------- session: C8 travel time ----------
def test_session_for_travel_takes_the_code_of_the_approved_trip_from_q1b() -> None:
    made = session(
        _stated("travel", trips=(TravelCodeRow(code="TRIP-CODE", request_id="TRIP-1"),)), INTERNAL, MONDAY
    )

    assert isinstance(made, Session) and (made.category, made.code) == ("travel", "TRIP-CODE")


@pytest.mark.parametrize(
    "rows",
    [
        (),
        (
            TravelCodeRow(code="TRIP-CODE", request_id="TRIP-1"),
            TravelCodeRow(code="OTHER-CODE", request_id="TRIP-2"),
        ),
    ],
    ids=["no approved trip", "two approved trips"],
)
def test_session_for_travel_without_exactly_one_q1b_row_is_a_finding_and_no_session(rows: Any) -> None:
    made = session(_stated("travel", trips=rows, codes=(CodeRow(code="PROJECT-CODE"),)), INTERNAL, MONDAY)

    assert isinstance(made, c.Finding) and (made.kind, made.subject_id) == ("code_unresolved", "CLAIM-1")


# ---------- session: C2 only work is counted ----------
def test_session_for_a_claim_that_is_not_work_is_nothing() -> None:
    assert session(_stated("not_work", codes=(CodeRow(code="PROJECT-CODE"),)), INTERNAL, MONDAY) is None


# ---------- draft: C6 nothing is submitted while something is open ----------
@pytest.mark.parametrize(
    "day", [date(2031, 3, 2), date(2031, 3, 8), date(2031, 3, 10)], ids=["Sunday", "Saturday", "next Monday"]
)
@pytest.mark.parametrize("rows", [(), (CodeRow(code="PROJECT-CODE"),)], ids=["no code", "a code"])
def test_session_for_work_outside_monday_to_friday_of_the_week_is_nothing(day: date, rows: Any) -> None:
    stated = Stated(claim_id="CLAIM-1", claim=_claim(day=day), codes=rows)

    assert session(stated, INTERNAL, MONDAY) is None


def test_session_for_work_on_the_friday_is_counted() -> None:
    stated = Stated(claim_id="CLAIM-1", claim=_claim(day=date(2031, 3, 7)), codes=(CodeRow(code="X"),))

    assert isinstance(session(stated, INTERNAL, MONDAY), Session)


@pytest.mark.parametrize(
    "week",
    [
        Week(week_start=MONDAY, totals=(TOTAL,), open=(MEETING,)),
        Week(week_start=MONDAY, totals=(TOTAL,), open=(replace(MEETING, asked=True),)),
        Week(week_start=MONDAY, totals=(TOTAL,), unallocated=(UNALLOCATED,)),
    ],
    ids=["an entry to ask about", "an entry its answer left open", "time with no code"],
)
def test_draft_for_a_week_that_is_not_settled_is_none(week: Week) -> None:
    assert draft(settle(week), "EMPLOYEE-1") is None


# ---------- draft: C1 the settled week ----------
def test_draft_for_a_settled_week_names_the_employee_the_monday_and_every_entry() -> None:
    ruling = settle(Week(week_start=MONDAY, totals=(TOTAL, _total(TUESDAY, "ADMIN-CODE", 60))))

    assert draft(ruling, "EMPLOYEE-1") == c.TimesheetDraft(
        employee_id="EMPLOYEE-1",
        week_start=MONDAY,
        entries=(_entry(MONDAY, "PROJECT-CODE", 300), _entry(TUESDAY, "ADMIN-CODE", 60)),
    )


@pytest.mark.parametrize(
    "day",
    [date(2031, 3, 2), date(2031, 3, 8), date(2031, 3, 9), date(2031, 3, 10)],
    ids=["the Sunday before", "the Saturday", "the Sunday", "the next Monday"],
)
def test_settle_total_for_a_day_outside_monday_to_friday_is_in_no_entry(day: date) -> None:
    ruling = settle(Week(week_start=MONDAY, totals=(TOTAL, _total(day, "PROJECT-CODE", 45))))

    assert (ruling.facts.entries, ruling.facts.confirmed_minutes) == (
        (_entry(MONDAY, "PROJECT-CODE", 300),),
        300,
    )


def test_settle_total_for_the_friday_is_an_entry() -> None:
    friday = date(2031, 3, 7)

    assert settle(Week(week_start=MONDAY, totals=(_total(friday, "PROJECT-CODE", 45),))).facts.entries == (
        _entry(friday, "PROJECT-CODE", 45),
    )


def test_settle_week_with_no_work_and_nothing_open_is_not_submitted() -> None:
    ruling = settle(Week(week_start=MONDAY))

    assert (ruling.result, draft(ruling, "EMPLOYEE-1")) == ("clarify", None)


# ---------- settle: a timesheet that already exists (Q5) ----------
def test_settle_week_that_already_has_a_timesheet_writes_nothing_and_names_it() -> None:
    week = Week(
        week_start=MONDAY, totals=(TOTAL,), existing=(TimesheetRow(timesheet_id="SHEET-1", state="any"),)
    )

    ruling = settle(week)

    assert (ruling.result, draft(ruling, "EMPLOYEE-1"), ruling.findings) == (
        "nothing_to_do",
        None,
        (
            c.Finding(
                finding_id="existing_timesheet:SHEET-1",
                agent="timesheet",
                kind="existing_timesheet",
                subject_id="SHEET-1",
                support=("SHEET-1",),
            ),
        ),
    )


def test_settle_week_that_already_has_a_timesheet_asks_nothing() -> None:
    week = Week(
        week_start=MONDAY, open=(MEETING,), existing=(TimesheetRow(timesheet_id="SHEET-1", state="any"),)
    )

    assert settle(week).needs == ()


# ---------- decisions: the sources each decisive point rests on (§6.2) ----------
def test_session_decision_rests_on_the_span_of_the_claim_it_counted() -> None:
    made = session(_stated(codes=(CodeRow(code="PROJECT-CODE"),)), INTERNAL, MONDAY)

    assert isinstance(made, Session) and made.decision == c.Decision(
        decision_id="counted:CLAIM-1",
        rule="C7",
        claim="300 minutes of work on 2031-03-03 are charged to PROJECT-CODE.",
        supported_by=(c.Support(source_id="NOTE-1", quote="five hours on the project"),),
    )


def test_session_decision_for_travel_time_also_rests_on_the_approved_trip() -> None:
    made = session(
        _stated("travel", trips=(TravelCodeRow(code="TRIP-CODE", request_id="TRIP-1"),)), INTERNAL, MONDAY
    )

    assert isinstance(made, Session) and (made.decision.rule, made.decision.supported_by) == (
        "C8",
        (
            c.Support(source_id="NOTE-1", quote="five hours on the project"),
            c.Support(source_id="TRIP-1", quote=None),
        ),
    )


def _fact(disposition: Any, about: Any = "event", **stated: Any) -> c.AnswerFact:
    span = c.Span(source_id="ANSWER-1", quote="what the employee answered")
    return c.AnswerFact(about=c.About(type=about, id="EVENT-1"), disposition=disposition, span=span, **stated)


@pytest.mark.parametrize(
    ("disposition", "rule", "claim"),
    [
        ("same_session", "C3", "Calendar entry EVENT-1 is a session already counted, so it adds no time."),
        ("no_work", "C4", "Calendar entry EVENT-1 was not work, so nothing is recorded for it."),
        ("undecided", "C6", "Calendar entry EVENT-1 still needs the employee's answer."),
        ("generic", "C6", "Calendar entry EVENT-1 still needs the employee's answer."),
    ],
    ids=["same session", "no work", "undecided", "generic"],
)
def test_answered_entry_gives_a_decision_that_rests_on_the_span_of_the_answer(
    disposition: Any, rule: str, claim: str
) -> None:
    assert answered(_fact(disposition)) == Answered(
        disposition,
        c.Decision(
            decision_id="answered:EVENT-1",
            rule=rule,
            claim=claim,
            supported_by=(c.Support(source_id="ANSWER-1", quote="what the employee answered"),),
        ),
    )


@pytest.mark.parametrize(
    "fact",
    [_fact("names_choice", choice_index=0), _fact("states_history", history="unknown")],
    ids=["a choice", "a history"],
)
def test_answered_reading_that_cannot_settle_a_calendar_entry_leaves_it_open(fact: c.AnswerFact) -> None:
    made = answered(fact)

    assert made is not None
    assert (made.disposition, made.decision and made.decision.rule) == ("undecided", "C6")


def test_answered_work_is_stored_as_work_and_cited_by_its_session() -> None:
    assert answered(_fact("work", minutes=60, category="admin")) == Answered("work", None)


def test_answered_work_in_the_category_that_is_not_work_closes_the_entry_as_no_work() -> None:
    made = answered(_fact("work", minutes=60, category="not_work"))

    assert made is not None
    assert (made.disposition, made.decision and made.decision.rule) == ("no_work", "C4")


def test_answered_about_something_that_is_not_a_calendar_entry_is_nothing() -> None:
    assert answered(_fact("no_work", about="task")) is None
