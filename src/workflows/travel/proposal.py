"""What a travel request proposes: the facts, the draft and the words that go with it.

Every string comes from a template here and is filled with cities, dates, IDs and amounts, never with the
words of the employee or of a calendar entry.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from core.contracts import (
    About,
    AmendmentExtras,
    Finding,
    Id,
    Proposal,
    QuestionNeed,
    TravelDraft,
    TravelFacts,
    TripExtras,
)
from workflows.travel.rules import Choice, Itinerary

TravelProposal = Proposal[TravelFacts, TravelDraft]
PURPOSE = "Business purpose: client meeting in {city} on {day}. Estimated total USD {estimate}."
EXCEPTION = " No suitable option is within the USD {limit} limit, so this asks for an exception."
CHANGE = " This replaces the earlier estimate on {request_id}."


@dataclass(frozen=True, slots=True)
class Trip:
    task_id: Id
    employee_id: Id
    origin: str
    destination: str
    meeting: date
    dates: Itinerary
    request_id: str = ""  # the pending request this changes. Empty for a new trip.


def no_trip(task_id: Id) -> TravelProposal:
    """The records name no single trip, so nothing is known about it."""
    facts = TravelFacts(
        request_ref="",
        depart_date=None,
        return_date=None,
        option_id="",
        estimate_usd=None,
        exception_required=False,
        charge_code="",
    )
    return TravelProposal(facts=facts, findings=(_finding(task_id, "no_business_event", task_id),))


def unpriced(trip: Trip, no_option_from: Id | None) -> TravelProposal:
    """The itinerary with no option. `no_option_from` is the record that left none to choose. None: the fare
    engine is down, and a later run can still price the trip."""
    found = (_finding(trip.task_id, "no_suitable_option", no_option_from),) if no_option_from else ()
    return TravelProposal(facts=_facts(trip, None, ""), findings=(*_pending(trip), *found))


def priced(trip: Trip, choice: Choice, limit: int, code: Id) -> TravelProposal:
    words = PURPOSE.format(city=trip.destination, day=trip.meeting, estimate=choice.estimate)
    words += EXCEPTION.format(limit=limit) if choice.exception else ""
    words += CHANGE.format(request_id=trip.request_id) if trip.request_id else ""
    draft = TravelDraft(
        employee_id=trip.employee_id,
        request_id=trip.request_id,
        option_id=choice.option.option_id,
        estimate_usd=choice.estimate,
        charge_code=code,
        exception=choice.exception,
    )
    new = TripExtras(
        origin_city=trip.origin,
        destination_city=trip.destination,
        depart_date=trip.dates.depart_date,
        return_date=trip.dates.return_date,
        justification=words,
    )
    extras = AmendmentExtras(justification=words) if trip.request_id else new
    facts = _facts(trip, choice, code)
    return TravelProposal(facts=facts, draft=draft, write_extras=extras, findings=_pending(trip))


def uncoded(trip: Trip, choice: Choice, projects: tuple[str, ...]) -> TravelProposal:
    """Priced, with no charge code. Several projects are one question. With none there is nothing to ask."""
    facts = _facts(trip, choice, "")
    if not projects:
        return TravelProposal(facts=facts, blockers=("charge_code",))
    need = QuestionNeed(
        about=About(type="task", id=trip.task_id),
        reason="charge_code",
        field="charge_code",
        template_vars=(("projects", ", ".join(projects)),),
    )
    return TravelProposal(facts=facts, needs=(need,))


def _facts(trip: Trip, choice: Choice | None, code: str) -> TravelFacts:
    return TravelFacts(
        request_ref=trip.request_id,
        depart_date=trip.dates.depart_date,
        return_date=trip.dates.return_date,
        option_id=choice.option.option_id if choice else "",
        estimate_usd=choice.estimate if choice else None,
        exception_required=choice.exception if choice else False,
        charge_code=code,
    )


def _pending(trip: Trip) -> tuple[Finding, ...]:
    return (_finding(trip.task_id, "pending_trip_request", trip.request_id),) if trip.request_id else ()


def _finding(
    task_id: Id, kind: Literal["no_business_event", "no_suitable_option", "pending_trip_request"], subject: Id
) -> Finding:
    return Finding(
        finding_id=f"{task_id}:trip:{kind}", agent="travel", kind=kind, subject_id=subject, support=(subject,)
    )
