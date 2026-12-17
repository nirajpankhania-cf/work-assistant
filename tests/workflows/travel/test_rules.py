"""The Travel rules, against AQ-TRAVEL-2026. Each test names the clause it checks.

Clauses of AQ-TRAVEL-2026, numbered as the policy numbers them:
  C2 estimate   C3 limit by tier   C4 itinerary   C5 choosing an option   C6 exceptions
C1 (what a request records), C7 (charge code) and C8 (changes) are not rules over an option.
Every value below is invented. None comes from the development data.
"""

from datetime import time

import pytest

from core import records as r
from workflows.travel import rules

FLIGHT = r.Leg(depart=time(8), arrive=time(9))


def _option(fare: int = 300, ground: int = 40, lodging: r.Lodging | None = None) -> r.TravelOption:
    return r.TravelOption(
        option_id="OPT-A",
        outbound=FLIGHT,
        inbound=FLIGHT,
        fare_usd=fare,
        fare_refundable=True,
        lodging=lodging,
        ground_usd=ground,
    )


# ---------- C2 estimate ----------
@pytest.mark.parametrize(
    ("option", "expected"),
    [
        (_option(300, 40, r.Lodging(nights=2, nightly_rate_usd=100, taxes_usd=30, refundable=True)), 570),
        (_option(300, 40), 340),
    ],
    ids=["two nights with taxes", "same-day trip with no room"],
)
def test_estimate_c2_is_fare_plus_every_night_plus_taxes_plus_ground(option: r.TravelOption, expected: int) -> None:
    assert rules.estimate(option) == expected
