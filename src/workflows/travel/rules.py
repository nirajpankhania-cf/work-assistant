"""The Travel rules: pure functions over the frozen records, one policy clause each.

The policy is AQ-TRAVEL-2026. Its clauses are cited as C2 to C6, numbered as the policy numbers them.
The numbers in a rule come from PolicyParams, never from a literal here (D-08).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal

from core import records as r
from core.contracts import PolicyParams, Preferences, Usd


def estimate(option: r.TravelOption) -> Usd:
    """C2. Fare, lodging for every night including taxes, and ground. Taxes are per night (D-34)."""
    stay = option.lodging
    lodging = stay.nights * (stay.nightly_rate_usd + stay.taxes_usd) if stay else 0
    return option.fare_usd + lodging + option.ground_usd


def limit(destination: r.City, policy: PolicyParams) -> Usd | None:
    """C3. The approval limit for the destination's tier. None if the policy names no limit for that tier."""
    return dict(policy.limit_usd_by_tier).get(destination.tier)


@dataclass(frozen=True, slots=True)
class Itinerary:
    depart_date: date
    return_date: date


def itinerary(event: r.CalendarEvent, policy: PolicyParams) -> Itinerary:
    """C4. Travel the day before an event that starts before the policy's hour. Return the next day after
    an event that ends after the policy's hour."""
    early = event.start < policy.same_day_departure_from
    late = event.end > policy.same_day_return_until
    return Itinerary(
        depart_date=event.day - timedelta(days=1) if early else event.day,
        return_date=event.day + timedelta(days=1) if late else event.day,
    )


def _at(day: date, clock: time) -> datetime:
    """A clock time on a day. Legs carry clock times only, so the day comes from the itinerary."""
    return datetime.combine(day, clock)


def _overnight(leg: r.Leg) -> bool:
    """A leg that lands earlier on the clock than it took off lands the next day."""
    return leg.arrive < leg.depart


def _lands(day: date, leg: r.Leg) -> datetime:
    """When a leg that takes off on `day` lands."""
    return _at(day + timedelta(days=1) if _overnight(leg) else day, leg.arrive)


def fits(
    option: r.TravelOption,
    trip: Itinerary,
    event: r.CalendarEvent,
    policy: PolicyParams,
    preferences: Preferences,
) -> bool:
    """C4. The outbound arrives at least the policy's buffer before the event starts, and the return leaves at
    least the policy's buffer after it ends. A return on the next day meets the second by its date."""
    arrival = timedelta(minutes=policy.arrival_buffer_minutes)
    departure = timedelta(minutes=policy.departure_buffer_minutes)
    arrives = _lands(trip.depart_date, option.outbound) <= _at(event.day, event.start) - arrival
    leaves = _at(trip.return_date, option.inbound.depart) >= _at(event.day, event.end) + departure
    return arrives and leaves and _meets_constraints(option, preferences)


# C5. What each kind of stated constraint asks of one flight. A flight is either leg.
_HOLDS: dict[str, Callable[[r.Leg, time], bool]] = {
    "earliest_departure": lambda leg, limit: leg.depart >= limit,
    "latest_arrival": lambda leg, limit: not _overnight(leg) and leg.arrive <= limit,
}


def _meets_constraints(option: r.TravelOption, preferences: Preferences) -> bool:
    """C5. The employee's stated personal constraints, on every flight. A constraint of kind "other" has no
    time, so code cannot check it and it is not applied."""
    return all(
        _HOLDS[constraint.kind](leg, constraint.time)
        for constraint in preferences.constraints
        if constraint.time is not None
        for leg in (option.outbound, option.inbound)
    )


def _refundable(option: r.TravelOption) -> bool:
    """C5. Fare and room both refundable. With no room only the fare counts: an open question for the team."""
    return option.fare_refundable and (option.lodging is None or option.lodging.refundable)


def _rank(option: r.TravelOption) -> tuple[Usd, bool]:
    """C5. Lowest estimate first. On a tie, a refundable option first, since False sorts before True."""
    return estimate(option), not _refundable(option)


@dataclass(frozen=True, slots=True)
class Choice:
    option: r.TravelOption
    estimate: Usd
    exception: bool


def choose(options: Sequence[r.TravelOption], limit: Usd, prefer_refundable: bool) -> Choice | None:
    """C5 and C6. `options` are the ones that fit. Among those within the limit, take the lowest estimate.
    If none is within it, propose the lowest estimate as an exception. A tie goes to a refundable option
    (D-35), then to the fare engine's order."""
    if not options:
        return None
    within = [option for option in options if estimate(option) <= limit]
    refundable = [option for option in within if _refundable(option)] if prefer_refundable else []
    best = min(refundable or options, key=_rank)
    return Choice(option=best, estimate=estimate(best), exception=not within)


def waiting_state(exception: bool) -> Literal["pending_manager", "pending_exception_approval"]:
    """C6. A request within the limit waits for the manager. An exception waits for exception approval."""
    return "pending_exception_approval" if exception else "pending_manager"
