"""A copy of the service's material function and hash (ARCHITECTURE.md §5.1, S6).

Ported line for line over plain JSON values, as `json.loads` returns them, so a reviewer can lay it beside
the service's `material()` and `digest()`. It accepts and refuses exactly the drafts the service does. It
checks for `dict` and `list`, not Mapping and Sequence, because the service does.
"""

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Literal, NamedTuple

from core.contracts import WriteKind

Material = dict[str, Any]
Rule = Literal[
    "not_an_object",
    "unknown_workflow",
    "entries_not_a_list",
    "bad_entry",
    "estimate_not_an_integer",
    "not_utf8",
    "no_stored_record",
]


class MaterialRefused(Exception):
    """A draft the service would refuse. Names the rule, never a value from the draft."""

    def __init__(self, rule: Rule) -> None:
        super().__init__(rule)
        self.rule = rule


def _entries(entries: Any) -> list[dict[str, Any]]:
    if not isinstance(entries, list):
        raise MaterialRefused("entries_not_a_list")
    total: dict[tuple[str, str], int] = {}
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("day"), str)
            or not isinstance(entry.get("code"), str)
            or not isinstance(entry.get("minutes"), int)
            or isinstance(entry.get("minutes"), bool)
            or entry["minutes"] < 0
        ):
            raise MaterialRefused("bad_entry")
        key = (entry["day"], entry["code"])
        total[key] = total.get(key, 0) + entry["minutes"]
    return [
        {"day": day, "code": code, "minutes": minutes}
        for (day, code), minutes in sorted(total.items())
        if minutes > 0
    ]


def material(draft: Any) -> Material:
    """The fields the employee confirms. Raises MaterialRefused where the service raises ValueError."""
    if not isinstance(draft, dict):
        raise MaterialRefused("not_an_object")
    workflow = draft.get("workflow")
    if workflow == "timesheet":
        return {
            "workflow": workflow,
            "employee_id": str(draft.get("employee_id", "")),
            "week_start": str(draft.get("week_start", "")),
            "entries": _entries(draft.get("entries")),
        }
    if workflow == "travel":
        estimate = draft.get("estimate_usd")
        if not isinstance(estimate, int) or isinstance(estimate, bool):
            raise MaterialRefused("estimate_not_an_integer")
        return {
            "workflow": workflow,
            "employee_id": str(draft.get("employee_id", "")),
            "request_id": str(draft.get("request_id") or ""),
            "option_id": str(draft.get("option_id", "")),
            "estimate_usd": estimate,
            "charge_code": str(draft.get("charge_code", "")),
            "exception": bool(draft.get("exception")),
        }
    if workflow == "it":
        return {
            "workflow": workflow,
            "employee_id": str(draft.get("employee_id", "")),
            "ticket_type": str(draft.get("ticket_type", "")),
            "resource_id": str(draft.get("resource_id", "")),
            "access_level": str(draft.get("access_level", "")),
            "queue": str(draft.get("queue", "")),
            "existing_ticket": str(draft.get("existing_ticket") or ""),
        }
    raise MaterialRefused("unknown_workflow")


def material_hash(found: Material) -> str:
    """The service's hash of a material. A lone surrogate, which `json.loads` makes from an escape, cannot be
    encoded by the service either, so it is refused as not_utf8."""
    text = json.dumps(found, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        encoded = text.encode()
    except UnicodeEncodeError:
        # Raised outside the handler: the encoder's error quotes the draft and must not become its context.
        refusal = MaterialRefused("not_utf8")
    else:
        return hashlib.sha256(encoded).hexdigest()
    raise refusal


class Stored(NamedTuple):
    """A record as the service holds it, and the ID in the write route's path."""

    record_id: str
    body: Mapping[str, Any]


def _found(stored: Stored | None) -> Stored:
    # The service answers 404 when the record in the path is not found, and hashes nothing.
    if stored is None or not stored.body:
        raise MaterialRefused("no_stored_record")
    return stored


def write_material(kind: WriteKind, payload: Mapping[str, Any], stored: Stored | None = None) -> Material:
    """What the write route hashes: the payload, with the fields the route sets itself. An amendment or a
    comment reads `stored`, the record its path names, as the service holds it."""
    match kind:
        case "timesheet_create":
            return material({**payload, "workflow": "timesheet"})
        case "travel_create":
            return material({**payload, "workflow": "travel", "request_id": ""})
        case "travel_amend":
            record_id, request = _found(stored)
            return material(
                {
                    **payload,
                    "workflow": "travel",
                    "request_id": record_id,
                    "employee_id": request["employee_id"],
                    "charge_code": payload.get("charge_code", request["charge_code"]),
                }
            )
        case "ticket_create":
            return material({**payload, "workflow": "it", "existing_ticket": ""})
        case "ticket_comment":
            record_id, ticket = _found(stored)
            return material(
                {
                    "workflow": "it",
                    "employee_id": ticket["employee_id"],
                    "ticket_type": ticket["ticket_type"],
                    "resource_id": ticket["resource_id"],
                    "access_level": ticket["access_level"],
                    "queue": ticket["queue"],
                    "existing_ticket": record_id,
                }
            )
