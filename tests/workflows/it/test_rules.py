"""The IT access rules, against AQ-IT-ACCESS-2026. Each test names the clause it checks.

Clauses of AQ-IT-ACCESS-2026, numbered as the policy numbers them:
  C2 effective access   C3 new access   C4 access that stopped working   C5 access never tried
  C6 existing tickets
C1 (which resource) and C7 (ticket text) are not rules over these facts.
Every value below is invented. None comes from the development data.
"""

from datetime import time
from typing import Any

from core import contracts as c
from core.ports.graph_store import AccessRow, OwnerRow
from workflows.it.rules import Case, Ruling, settle

POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Desk",
)
RESOURCE = "RES-A"
OWNER = OwnerRow(queue="Owner queue", owner_id="E-OWNER")
READ = AccessRow(level="read", source_id="GROUP-R")
EDIT = AccessRow(level="edit", source_id="GRANT-E")


def _case(**known: Any) -> Case:
    """Nothing held, no ticket, read needed, with an owner."""
    return Case(**{"resource_id": RESOURCE, "needed": "read", "history": "unknown", "owner": OWNER, **known})


def _facts(level: Any, ticket_type: Any = "none", queue: str = "", existing: str = "") -> c.ITFacts:
    return c.ITFacts(
        resource_id=RESOURCE,
        access_level=level,
        ticket_type=ticket_type,
        queue=queue,
        existing_ticket=existing,
    )


# ---------- C3: access not held ----------
def test_access_not_held_is_requested_from_the_owners_queue() -> None:
    assert settle(_case(), POLICY) == Ruling(
        "access_request", _facts("read", "access_request", "Owner queue"), cites=(RESOURCE,)
    )
