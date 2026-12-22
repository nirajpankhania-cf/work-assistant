"""What a travel request proposes: the facts, the draft and the words that go with it.

Every string comes from a template here and is filled with cities, dates, IDs and amounts, never with the
words of the employee or of a calendar entry.
"""

from dataclasses import dataclass
from datetime import date

from core.contracts import (
    Id,
    Proposal,
    TravelDraft,
    TravelFacts,
    TripExtras,
)
from workflows.travel.rules import Choice, Itinerary

TravelProposal = Proposal[TravelFacts, TravelDraft]
PURPOSE = "Business purpose: client meeting in {city} on {day}. Estimated total USD {estimate}."
EXCEPTION = " No suitable option is within the USD {limit} limit, so this asks for an exception."


@dataclass(frozen=True, slots=True)
class Trip:
    task_id: Id
    employee_id: Id
    origin: str
    destination: str
    meeting: date
    dates: Itinerary


def priced(trip: Trip, choice: Choice, limit: int, code: Id) -> TravelProposal:
    words = PURPOSE.format(city=trip.destination, day=trip.meeting, estimate=choice.estimate)
    words += EXCEPTION.format(limit=limit) if choice.exception else ""
    draft = TravelDraft(
        employee_id=trip.employee_id,
        request_id="",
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
    facts = _facts(trip, choice, code)
    return TravelProposal(facts=facts, draft=draft, write_extras=new)


def _facts(trip: Trip, choice: Choice, code: str) -> TravelFacts:
    return TravelFacts(
        request_ref="",
        depart_date=trip.dates.depart_date,
        return_date=trip.dates.return_date,
        option_id=choice.option.option_id,
        estimate_usd=choice.estimate,
        exception_required=choice.exception,
        charge_code=code,
    )
