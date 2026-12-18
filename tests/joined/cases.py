"""One labelled development task for each of the five write kinds, and the reads each needs first.

Tests may read data/ and feedback/. Nothing here is used under src/.
"""

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from core import contracts as c
from core.contracts import Agent, Draft, WriteExtras, WriteKind
from core.ports.service import ServiceRead
from tests.contracts.support import LABELS, WORLD
from tests.guards.drafts import EXTRAS, KINDS

Read = tuple[Agent, ServiceRead]
_EMPLOYEE_OF = {task["task_id"]: task["employee_id"] for task in WORLD["tasks"]}


@dataclass(frozen=True)
class Case:
    kind: WriteKind
    task_id: str
    employee_id: str
    draft: Draft  # the labelled draft, which the employee agrees to
    extras: WriteExtras
    expected: dict[str, Any]  # the label's expected write: its kind and its material


def _itinerary(option_id: str) -> tuple[tuple[str, str], ...]:
    """The quotes query that lists this option: the service keys its quotes by employee and itinerary."""
    [key] = [
        key
        for key, options in WORLD["quotes"].items()
        if key.count("|") == 4 and any(option["option_id"] == option_id for option in options)
    ]
    _, origin, destination, depart, back = key.split("|")
    return (("origin", origin), ("destination", destination), ("depart", depart), ("return", back))


def labelled(task_id: str) -> Case:
    """The case of a task whose label expects a write."""
    expected = LABELS[task_id]["expected_write"]
    kind = KINDS[expected["system"], expected["kind"]]
    draft = c.load(c.DRAFT, json.dumps(expected["material"]))
    return Case(kind, task_id, _EMPLOYEE_OF[task_id], draft, _extras(kind, draft), expected)


def _extras(kind: WriteKind, draft: Draft) -> WriteExtras:
    """A new trip is sealed with the itinerary that quotes its option: the write boundary reads the quotes
    again from the sealed extras (D-46), and the service has no fares for any other trip."""
    extras = EXTRAS[kind]
    if not (isinstance(extras, c.TripExtras) and isinstance(draft, c.TravelDraft)):
        return extras
    trip = dict(_itinerary(draft.option_id))
    return c.TripExtras(
        origin_city=trip["origin"],
        destination_city=trip["destination"],
        depart_date=date.fromisoformat(trip["depart"]),
        return_date=date.fromisoformat(trip["return"]),
        justification=extras.justification,
    )


def _labelled_tasks() -> dict[WriteKind, list[str]]:
    """The tasks that expect a write, by kind. One with a planted fault is left to the tests that name it."""
    found: dict[WriteKind, list[str]] = {}
    for task_id, label in LABELS.items():
        expected = label["expected_write"]
        if expected and task_id not in WORLD["faults"]["lost_ack"]:
            found.setdefault(KINDS[expected["system"], expected["kind"]], []).append(task_id)
    return found


CASES: dict[WriteKind, Case] = {kind: labelled(tasks[0]) for kind, tasks in sorted(_labelled_tasks().items())}


def reads_before(draft: Draft) -> tuple[Read, ...]:
    """The smallest set of reads after which the gateway lets this draft be shown and written (D-39).

    Measured on the live mock, one read removed at a time (test_reads.py). A timesheet and a new ticket
    name nothing the gateway must have listed.
    """
    match draft:
        case c.TravelDraft(request_id="", option_id=option_id):
            return (("travel", ServiceRead(route="/v1/travel/quotes", query=_itinerary(option_id))),)
        case c.TravelDraft(request_id=request_id):
            return (
                ("evidence", ServiceRead(route="/v1/travel/requests")),
                ("travel", ServiceRead(route="/v1/travel/requests/{id}/requote", id=request_id)),
            )
        case c.ITDraft(existing_ticket=ticket) if ticket:
            return (("evidence", ServiceRead(route="/v1/it/tickets")),)
        case _:
            return ()


def changed(draft: Draft) -> Draft:
    """The draft with one material field changed: one the gateway lets through and the employee declines."""
    match draft:
        case c.TimesheetDraft(entries=(first, *rest)):
            longer = first.model_copy(update={"minutes": first.minutes + 15})
            return c.TimesheetDraft.model_validate({**draft.model_dump(), "entries": (longer, *rest)})
        case c.TravelDraft():
            return c.TravelDraft.model_validate(
                {**draft.model_dump(), "estimate_usd": draft.estimate_usd + 1}
            )
        case c.ITDraft():
            other = "edit" if draft.access_level == "read" else "read"
            return c.ITDraft.model_validate({**draft.model_dump(), "access_level": other})
    raise AssertionError("not a draft")
