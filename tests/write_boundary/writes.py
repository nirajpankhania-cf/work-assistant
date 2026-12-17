"""Payloads built by hand from docs/API.md, for the tests of the stand-in. Independent of the boundary."""

from typing import Any

from core.contracts import WriteKind
from tests.write_boundary.world import DRAFTS, EXTRAS

SENT_BY_HAND: dict[WriteKind, tuple[str, ...]] = {
    "timesheet_create": ("employee_id", "week_start", "entries"),
    "travel_create": ("employee_id", "option_id", "estimate_usd", "charge_code", "exception"),
    "travel_amend": ("option_id", "estimate_usd", "charge_code", "exception"),
    "ticket_create": ("employee_id", "ticket_type", "resource_id", "access_level", "queue"),
    "ticket_comment": (),
}


def body(kind: WriteKind) -> dict[str, Any]:
    draft = DRAFTS[kind].model_dump(mode="json")
    extras = EXTRAS[kind].model_dump(mode="json", exclude={"kind"})
    return {**{name: draft[name] for name in SENT_BY_HAND[kind]}, **extras, "confirmation_id": "CNF-1"}


def target(kind: WriteKind) -> str | None:
    return {"travel_amend": "TR-1", "ticket_comment": "IT-1"}.get(kind)
