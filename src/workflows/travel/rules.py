"""The Travel rules: pure functions over the frozen records, one policy clause each.

The policy is AQ-TRAVEL-2026. Its clauses are cited as C2 to C6, numbered as the policy numbers them.
The numbers in a rule come from PolicyParams, never from a literal here (D-08).
"""

from dataclasses import dataclass
from datetime import date, timedelta

from core import records as r
from core.contracts import PolicyParams, Usd


def estimate(option: r.TravelOption) -> Usd:
    """C2. Fare, lodging for every night including taxes, and ground. Taxes are per stay, the open default."""
    stay = option.lodging
    lodging = stay.nights * stay.nightly_rate_usd + stay.taxes_usd if stay else 0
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
