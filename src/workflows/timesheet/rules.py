"""The Timesheet rules: pure functions over the typed records and the rows of the graph queries.

The policy is the time policy in force. Its clauses are cited as C1 to C10, numbered as the policy numbers
them. There is one function on each side of the graph write (D-51). `session` charges one piece of stated
work. The agent stores the sessions, and `settle` rules on the week from what the queries then return.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, time, timedelta
from typing import Literal

from core.contracts import (
    About,
    AnswerFact,
    Decision,
    Entry,
    Finding,
    Id,
    Minutes,
    MissingItem,
    QuestionNeed,
    Support,
    TimesheetDraft,
    TimesheetFacts,
    WorkCategory,
    WorkClaim,
)
from core.ports.graph_store import CodeRow, TimesheetRow, TotalRow, TravelCodeRow

_MONDAY_TO_FRIDAY = timedelta(days=4)  # C1 names the days. Q2a is bound to the same five.
Result = Literal["submit", "ask", "clarify", "nothing_to_do"]


@dataclass(frozen=True, slots=True)
class InternalCodes:
    """C7 names both codes. PolicyParams has no field for them, so they are an argument (D-08)."""

    admin: Id
    training: Id


@dataclass(frozen=True, slots=True)
class Stated:
    """One piece of work in the employee's own words: a note, their own message, or an answer."""

    claim_id: Id
    claim: WorkClaim
    codes: tuple[CodeRow, ...] = ()  # Q1 on the claim's day, for the project the mention means (M6)
    trips: tuple[TravelCodeRow, ...] = ()  # Q1b on the claim's day


@dataclass(frozen=True, slots=True)
class Session:
    """Counted work, as the agent stores it for Q2b to sum."""

    claim_id: Id
    day: date
    minutes: Minutes
    category: WorkCategory
    code: Id
    decision: Decision  # the point Q7 cites: this time, and the sources it rests on (§6.2)


@dataclass(frozen=True, slots=True)
class _Charge:
    code: Id
    rule: Id  # the clause that names the code
    records: tuple[Id, ...] = ()  # what the code rests on besides the employee's words


def session(stated: Stated, internal: InternalCodes, week_start: date) -> Session | Finding | None:
    """C1, C2 and C7. Stated work with one charge code is counted. Without one it is in no entry, and the
    finding says which claim. A claim that is not work, or not in the week, is nothing."""
    claim = stated.claim
    if claim.category == "not_work" or not _in_week(claim.day, week_start):
        return None
    charge = _charge(stated, internal)
    if charge is None:
        return _finding("code_unresolved", stated.claim_id, claim.span.source_id)
    decision = Decision(
        decision_id=f"counted:{stated.claim_id}",
        rule=charge.rule,
        claim=f"{claim.minutes} minutes of work on {claim.day.isoformat()} are charged to {charge.code}.",
        supported_by=(
            Support(source_id=claim.span.source_id, quote=claim.span.quote),
            *(Support(source_id=record, quote=None) for record in charge.records),
        ),
    )
    return Session(stated.claim_id, claim.day, claim.minutes, claim.category, charge.code, decision)


def _charge(stated: Stated, internal: InternalCodes) -> _Charge | None:
    """C7 and C8. Internal work goes to the code the policy names, project work to the code valid on the
    day, and travel time to the code of the approved trip. No row or several rows: the time cannot be
    allocated (§3.4)."""
    match stated.claim.category:
        case "admin":
            return _Charge(internal.admin, "C7")
        case "training":
            return _Charge(internal.training, "C7")
        case "project":
            return _Charge(stated.codes[0].code, "C7") if len(stated.codes) == 1 else None
        case "travel":
            if len(stated.trips) != 1:
                return None
            return _Charge(stated.trips[0].code, "C8", records=(stated.trips[0].request_id,))
        case "not_work":
            return None


Settled = Literal["work", "same_session", "no_work", "undecided", "generic"]


@dataclass(frozen=True, slots=True)
class Answered:
    """What an answer settled about a calendar entry."""

    disposition: Settled  # what the agent stores on the SETTLES edge, where Q2a reads it
    decision: Decision | None  # the point Q7 cites. None for stated work, which its session carries.


# The clause and the point Q7 cites, for each way an answer can settle an entry without stating work.
_ANSWERED: Mapping[Settled, tuple[Id, str]] = {
    "same_session": ("C3", "Calendar entry {event_id} is a session already counted, so it adds no time."),
    "no_work": ("C4", "Calendar entry {event_id} was not work, so nothing is recorded for it."),
    "undecided": ("C6", "Calendar entry {event_id} still needs the employee's answer."),
    "generic": ("C6", "Calendar entry {event_id} still needs the employee's answer."),
}


def answered(fact: AnswerFact) -> Answered | None:
    """C4 and C6. What one fact of an answer settled about the calendar entry it is about, resting on the
    answer's span. None for a fact about anything else."""
    if fact.about.type != "event":
        return None
    settled = _settled(fact)
    if settled == "work":
        return Answered(settled, None)
    rule, claim = _ANSWERED[settled]
    decision = Decision(
        decision_id=f"answered:{fact.about.id}",
        rule=rule,
        claim=claim.format(event_id=fact.about.id),
        supported_by=(Support(source_id=fact.span.source_id, quote=fact.span.quote),),
    )
    return Answered(settled, decision)


def _settled(fact: AnswerFact) -> Settled:
    """Only what the employee confirms closes an entry (C4). A reading that says neither work nor no work
    leaves it open, or Q2a would close an entry nobody confirmed."""
    match fact.disposition:
        case "work":
            return "no_work" if fact.category == "not_work" else "work"
        case "names_choice" | "states_history":
            return "undecided"
        case "same_session" | "no_work" | "undecided" | "generic":
            return fact.disposition


@dataclass(frozen=True, slots=True)
class OpenEvent:
    """A calendar entry Q2a returned, with all that a question may say about it. It has no title."""

    event_id: Id
    day: date
    start: time
    end: time
    is_hold: bool  # the M7 reading of the title
    asked: bool = False  # the employee has had the question, and the answer left the entry open


@dataclass(frozen=True, slots=True)
class Week:
    """What the queries return for one reporting week, once the sessions are stored."""

    week_start: date  # the Monday, as the Router snapped it
    totals: tuple[TotalRow, ...] = ()  # Q2b
    open: tuple[OpenEvent, ...] = ()  # Q2a
    unallocated: tuple[Finding, ...] = ()  # what `session` could not charge
    existing: tuple[TimesheetRow, ...] = ()  # Q5_timesheet


@dataclass(frozen=True, slots=True)
class Ruling:
    result: Result
    facts: TimesheetFacts
    needs: tuple[QuestionNeed, ...] = ()
    blockers: tuple[MissingItem, ...] = ()
    findings: tuple[Finding, ...] = ()


def settle(week: Week) -> Ruling:
    """One result for every week (§4.2)."""
    entries = tuple(
        Entry(day=total.day, code=total.code, minutes=total.minutes)
        for total in week.totals
        if _in_week(total.day, week.week_start)  # Q2b sums every stored session, whatever its day.
    )
    # Q2a gives no order, and a run and its resume must ask and report the same way.
    still_open = sorted(week.open, key=lambda event: (event.day, event.start, event.event_id))
    facts = TimesheetFacts(
        week_start=week.week_start,
        entries=entries,
        confirmed_minutes=sum(entry.minutes for entry in entries),
        open_items=tuple(event.event_id for event in still_open),
    )
    if week.existing:
        # The policy is silent and the service has no route to change a timesheet, so none is written.
        sheets = (sheet.timesheet_id for sheet in week.existing)
        return Ruling(
            "nothing_to_do", facts, findings=tuple(_finding("existing_timesheet", i, i) for i in sheets)
        )
    uncovered = (_finding("uncovered_event", event.event_id, event.event_id) for event in still_open)
    findings = (*uncovered, *week.unallocated)
    unasked = tuple(_question(event) for event in still_open if not event.asked)
    if unasked:  # C4
        return Ruling("ask", facts, needs=unasked, findings=findings)
    if still_open or week.unallocated or not entries:
        # C6: an entry still open is not submitted. C7 names no code for unallocated time, and the policy
        # is silent on a week submitted without it, or with no work at all, so those weeks wait too.
        return Ruling("clarify", facts, blockers=("unallocated_time",), findings=findings)
    return Ruling("submit", facts)


def _in_week(day: date, week_start: date) -> bool:
    """C1."""
    return week_start <= day <= week_start + _MONDAY_TO_FRIDAY


def _finding(
    kind: Literal["code_unresolved", "uncovered_event", "existing_timesheet"], subject_id: Id, support: Id
) -> Finding:
    return Finding(
        finding_id=f"{kind}:{subject_id}",
        agent="timesheet",
        kind=kind,
        subject_id=subject_id,
        support=(support,),
    )


def _question(event: OpenEvent) -> QuestionNeed:
    """C4. The entry is put to the employee by its ID, day and times."""
    return QuestionNeed(
        about=About(type="event", id=event.event_id),
        reason="hold" if event.is_hold else "uncovered_event",
        field="unallocated_time",
        template_vars=(
            ("event_id", event.event_id),
            ("day", event.day.isoformat()),
            ("start", event.start.isoformat("minutes")),
            ("end", event.end.isoformat("minutes")),
        ),
    )


def draft(ruling: Ruling, employee_id: Id) -> TimesheetDraft | None:
    """What the employee is asked to confirm. None for a result that writes nothing (C6)."""
    if ruling.result != "submit" or ruling.facts.week_start is None:
        return None
    return TimesheetDraft(
        employee_id=employee_id, week_start=ruling.facts.week_start, entries=ruling.facts.entries
    )
