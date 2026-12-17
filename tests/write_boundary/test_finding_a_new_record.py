"""Experiment (a): how to find a new record after a lost reply. Run with -s to see the table.

Each scenario is played on the stand-in: our task lists the employee's records, posts, and loses the reply.
The write either landed (the service saved it and the 504 came after) or did not (the test-only drop).
Three matchers then read the listing:

  (i)   a record not listed before that reduces to the sealed material. The first wins.
  (ii)  the same, and exactly one such record, else no match.
  (iii) the same, and the record also carries the sealed extras the route stores (trip cities, dates and
        justification; ticket summary). Exactly one, else no match.

A wrong "recovered" names another record as ours and is worse than "uncertain", which ends the task as
clarify with nothing written twice.
"""

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from core.agents.submitter import find_change
from core.contracts import SealedDraft, WriteKind
from core.guards.material import MaterialRefused, material
from core.ports.service import AcknowledgmentLost, ServiceRead
from tests.write_boundary.standin import StandIn, world
from tests.write_boundary.world import EMPLOYEE, sealed
from tests.write_boundary.writes import body

OURS, FIRST, SOMEONE = "T-2", "T-1", "T-X"
CREATES: tuple[WriteKind, ...] = ("timesheet_create", "travel_create", "ticket_create")
LISTED_AT = {"timesheet": "/v1/timesheets", "travel": "/v1/travel/requests", "it": "/v1/it/tickets"}
LIST_KEY = {"timesheet": "timesheets", "travel": "requests", "it": "tickets"}
ID_FIELD = {"timesheet": "timesheet_id", "travel": "request_id", "it": "ticket_id"}
# What someone else would write by hand: the same material, their own words.
THEIR_WORDS: dict[WriteKind, dict[str, Any]] = {
    "timesheet_create": {},
    "travel_create": {"justification": "Booked by hand"},
    "ticket_create": {"summary": "Please give me access"},
}
STORED_EXTRAS: dict[WriteKind, tuple[str, ...]] = {
    "timesheet_create": (),
    "travel_create": ("origin_city", "destination_city", "depart_date", "return_date", "justification"),
    "ticket_create": ("summary",),
}

Listing = dict[str, dict[str, Any]]
Table = dict[tuple[str, str, bool], dict[str, tuple[str | None, str]]]


class Played(NamedTuple):
    before: tuple[str, ...]
    after: Listing
    ours: str | None  # the record our write saved, if it landed


def _listing(service: StandIn, workflow: str) -> Listing:
    read = service.read(ServiceRead(route=LISTED_AT[workflow], query=(("employee_id", EMPLOYEE),)))  # type: ignore[arg-type]
    records: list[dict[str, Any]] = read[LIST_KEY[workflow]]  # type: ignore[assignment]
    return {record[ID_FIELD[workflow]]: record for record in records}


def _play(state: Path, kind: WriteKind, scenario: str, landed: bool) -> Played:
    workflow = sealed(kind).material.workflow
    faults = {"lost_ack": frozenset({OURS})} if landed else {"dropped": frozenset({OURS})}
    service = {task: StandIn(state, world(**faults), task, EMPLOYEE) for task in (OURS, FIRST, SOMEONE)}
    if scenario == "two requests, the first written before our listing":
        service[FIRST].post(kind, None, body(kind))
    before = tuple(_listing(service[OURS], workflow))
    if scenario.startswith("someone adds the same material"):
        words = THEIR_WORDS[kind] if "own words" in scenario else {}
        service[SOMEONE].post(kind, None, {**body(kind), **words})
    after_before_post = set(_listing(service[OURS], workflow))
    with suppress(AcknowledgmentLost):
        service[OURS].post(kind, None, body(kind))
    after = _listing(service[OURS], workflow)
    new = sorted(set(after) - after_before_post)
    return Played(before, after, new[0] if new else None)


def _matches(draft: SealedDraft, listing: Listing, before: tuple[str, ...], extras: bool) -> list[str]:
    kind = draft.write_extras.kind
    want = material(draft.material.model_dump(mode="json"))
    sent = draft.write_extras.model_dump(mode="json")
    found = []
    for record_id in sorted(listing):
        record = listing[record_id]
        try:
            reduced = material(
                {**record, "workflow": want["workflow"], "request_id": "", "existing_ticket": ""}
            )
        except MaterialRefused:
            continue
        same_words = all(record.get(name) == sent[name] for name in STORED_EXTRAS[kind])
        if record_id not in before and reduced == want and (same_words or not extras):
            found.append(record_id)
    return found


def _first(draft: SealedDraft, listing: Listing, before: tuple[str, ...]) -> str | None:
    return next(iter(_matches(draft, listing, before, extras=False)), None)


def _exactly_one(draft: SealedDraft, listing: Listing, before: tuple[str, ...]) -> str | None:
    found = _matches(draft, listing, before, extras=False)
    return found[0] if len(found) == 1 else None


def _exactly_one_with_extras(draft: SealedDraft, listing: Listing, before: tuple[str, ...]) -> str | None:
    found = _matches(draft, listing, before, extras=True)
    return found[0] if len(found) == 1 else None


def _production(draft: SealedDraft, listing: Listing, before: tuple[str, ...]) -> str | None:
    receipt = find_change(draft, listing, before)
    return receipt.record_id if receipt else None


OPTIONS: dict[str, Callable[[SealedDraft, Listing, tuple[str, ...]], str | None]] = {
    "(i) first": _first,
    "(ii) exactly one": _exactly_one,
    "(iii) one, with extras": _exactly_one_with_extras,
}
SCENARIOS = (
    "two requests, the first written before our listing",
    "someone adds the same material in their own words",
    "someone adds the same material in our words",
)


def _verdict(got: str | None, ours: str | None) -> str:
    if got == ours:
        return "right"
    return "uncertain" if got is None else "WRONG"


def _table(tmp_path: Path) -> Table:
    rows: Table = {}
    for kind in CREATES:
        for scenario in SCENARIOS:
            for landed in (True, False):
                state = tmp_path / f"{kind}-{SCENARIOS.index(scenario)}-{landed}.sqlite"
                played = _play(state, kind, scenario, landed)
                draft = sealed(kind, OURS)
                looked = {**OPTIONS, "production": _production}
                rows[(kind, scenario, landed)] = {
                    name: (got, _verdict(got, played.ours))
                    for name, matcher in looked.items()
                    for got in [matcher(draft, played.after, played.before)]
                }
    return rows


def _print(rows: Table) -> None:
    print("\nkind | scenario | our write | " + " | ".join(OPTIONS) + " | production")
    for (kind, scenario, landed), found in rows.items():
        cells = [f"{got or '-'} {verdict}" for got, verdict in found.values()]
        print(f"{kind} | {scenario} | {'landed' if landed else 'not landed'} | " + " | ".join(cells))


@pytest.fixture
def table(tmp_path: Path) -> Table:
    rows = _table(tmp_path)
    _print(rows)
    return rows


def test_find_change_after_a_lost_reply_matches_the_picked_option(
    table: Table,
) -> None:
    disagree = [row for row, found in table.items() if found["production"] != found["(iii) one, with extras"]]

    assert disagree == []


def test_picked_option_is_wrong_only_when_someone_adds_our_very_words_and_ours_did_not_land(
    table: Table,
) -> None:
    # A timesheet stores no extras, so for it "their own words" are our words too.
    wrong = {row for row, found in table.items() if found["(iii) one, with extras"][1] == "WRONG"}

    assert wrong == {
        ("timesheet_create", "someone adds the same material in their own words", False),
        ("timesheet_create", "someone adds the same material in our words", False),
        ("travel_create", "someone adds the same material in our words", False),
        ("ticket_create", "someone adds the same material in our words", False),
    }
