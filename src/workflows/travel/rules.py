"""The Travel rules: pure functions over the frozen records, one policy clause each.

The policy is AQ-TRAVEL-2026. Its clauses are cited as C2 to C6, numbered as the policy numbers them.
The numbers in a rule come from PolicyParams, never from a literal here (D-08).
"""

from core import records as r
from core.contracts import Usd


def estimate(option: r.TravelOption) -> Usd:
    """C2. Fare, lodging for every night including taxes, and ground. Taxes are per stay, the open default."""
    stay = option.lodging
    lodging = stay.nights * stay.nightly_rate_usd + stay.taxes_usd if stay else 0
    return option.fare_usd + lodging + option.ground_usd
