"""The Submitter's read side (ARCHITECTURE.md §5.5). It holds no writer.

It lists the employee's records in the draft's system, tells whether a listing shows the change a write
would make, and reads a travel write's quotes again. The write boundary uses the first two before it posts
and after a lost acknowledgment, and the third before it posts.
"""

from collections.abc import Collection, Mapping
from typing import Any, NamedTuple, TypeGuard

from core.contracts import (
    AmendmentExtras,
    CommentExtras,
    Draft,
    ITDraft,
    SealedDraft,
    TravelDraft,
    TripExtras,
    Workflow,
)
from core.guards.material import MaterialRefused, material
from core.ports.service import GetRoute, ServiceFailure, ServiceRead, ServiceReader, WriteReceipt

Records = dict[str, dict[str, Any]]


class _Listing(NamedTuple):
    route: GetRoute
    key: str  # the key of the list in the body
    id_field: str


_LISTINGS: dict[Workflow, _Listing] = {
    "timesheet": _Listing("/v1/timesheets", "timesheets", "timesheet_id"),
    "travel": _Listing("/v1/travel/requests", "requests", "request_id"),
    "it": _Listing("/v1/it/tickets", "tickets", "ticket_id"),
}


def _is_text(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and value != ""


def list_records(reader: ServiceReader, draft: Draft) -> Records:
    """The employee's records in the draft's system, by ID. Raises ServiceFailure, `bad_shape` for a body
    the lookup could not read safely."""
    listing = _LISTINGS[draft.workflow]
    body = reader.read(ServiceRead(route=listing.route, query=(("employee_id", draft.employee_id),)))
    records = body.get(listing.key)
    if not isinstance(records, list):
        raise ServiceFailure("bad_shape")
    found: Records = {}
    for record in records:
        if not isinstance(record, dict) or not _is_text(record.get("state")):
            raise ServiceFailure("bad_shape")
        record_id = record.get(listing.id_field)
        if not _is_text(record_id) or record_id in found:
            raise ServiceFailure("bad_shape")
        found[record_id] = record
    return found


def still_quoted(reader: ServiceReader, sealed: SealedDraft) -> bool:
    """Reads again, from the sealed row alone, the quotes that offer the option a travel write names, and
    tells whether they still offer it to the employee. A new process's gateway lets the write through only
    after this read (D-39, D-46). True for a write that names no option. Raises ServiceFailure."""
    match sealed.material, sealed.write_extras:
        case TravelDraft() as draft, TripExtras() as trip:
            itinerary = (
                ("employee_id", draft.employee_id),
                ("origin", trip.origin_city),
                ("destination", trip.destination_city),
                ("depart", trip.depart_date.isoformat()),
                ("return", trip.return_date.isoformat()),
            )
            call = ServiceRead(route="/v1/travel/quotes", query=itinerary)
        case TravelDraft() as draft, AmendmentExtras():
            # The gateway reads a requote only of a request it has listed: list_records comes first.
            call = ServiceRead(route="/v1/travel/requests/{id}/requote", id=draft.request_id)
        case _:
            return True
    options = reader.read(call).get("options")
    if not isinstance(options, list):
        raise ServiceFailure("bad_shape")
    return any(
        isinstance(option, dict)
        and option.get("option_id") == draft.option_id
        and option.get("employee_id") == draft.employee_id
        for option in options
    )


def target_of(draft: Draft) -> str:
    """The request or ticket a change names. Empty for a create."""
    match draft:
        case TravelDraft():
            return draft.request_id
        case ITDraft():
            return draft.existing_ticket
        case _:
            return ""


def _reduces_to(record: Mapping[str, Any], sealed: SealedDraft) -> bool:
    try:
        found = material({**record, "workflow": sealed.material.workflow})
    except MaterialRefused:
        return False
    return found == material(sealed.material.model_dump(mode="json"))


def _ours(record: Mapping[str, Any], sealed: SealedDraft) -> bool:
    """A new record is ours if it holds the sealed material and the extras the route stores as sent. The
    extras tell our record from one someone else made with the same material (experiment (a))."""
    sent = sealed.write_extras.model_dump(mode="json", exclude={"kind"})
    return _reduces_to({**record, "request_id": "", "existing_ticket": ""}, sealed) and all(
        record.get(name) == value for name, value in sent.items()
    )


def _shown(record: Mapping[str, Any], sealed: SealedDraft) -> bool:
    match sealed.write_extras:
        case CommentExtras(text=text):
            # The service copies a comment's material from the ticket, so only the text shows it landed.
            updates = record.get("updates")
            return isinstance(updates, list) and any(
                isinstance(update, dict) and update.get("text") == text for update in updates
            )
        case _:
            return _reduces_to(record, sealed)


def find_change(
    sealed: SealedDraft, listing: Mapping[str, Mapping[str, Any]], before: Collection[str]
) -> WriteReceipt | None:
    """The receipt of the change this write would make, if the listing shows it. `before` holds the IDs
    listed before the write. A create needs exactly one new record that is ours: with two, either could be
    someone else's, and a wrong receipt is worse than none."""
    target = target_of(sealed.material)
    if target:
        found = [target] if target in listing and _shown(listing[target], sealed) else []
    else:
        found = [rid for rid, record in listing.items() if rid not in before and _ours(record, sealed)]
    if len(found) != 1:
        return None
    return WriteReceipt(record_id=found[0], state=listing[found[0]]["state"])
