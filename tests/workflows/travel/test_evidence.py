"""What gather reads for a travel request. Every value is invented."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.graph.build import GraphBuilder
from core.graph.sqlite_store import SqliteGraphStore
from tests.workflows.travel.world import NOTE, Service, event, frame, request
from workflows.travel.evidence import Found, Stated, evidence, found_for

READ = c.Preferences(source_id="PREF-7", prefer_refundable=True)
STATED = Stated(preferences=READ)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteGraphStore]:
    opened = SqliteGraphStore(tmp_path / "graph.sqlite")
    yield opened
    opened.close()


def _gather(store: SqliteGraphStore, service: Service, read: Any = lambda _: STATED, **intent: Any) -> Found:
    graph = store.task("T-7", "E-7")
    evidence(read)(service, GraphBuilder(service, store, "T-7", "E-7"), graph, frame(**intent))
    return found_for(graph, "T-7")


# ---------- the trip ----------
def test_evidence_event_in_a_later_window_is_found(store: SqliteGraphStore) -> None:
    found = _gather(store, Service(events=(event(day="2031-04-20"),)))

    assert found.event_id == "EV-1"


def test_evidence_calendar_is_read_no_further_than_the_first_window_that_fits(
    store: SqliteGraphStore,
) -> None:
    service = Service(events=(event(day="2031-03-20"),))

    _gather(store, service)

    assert sorted({(each["from"], each["to"]) for each in service.windows()}) == [
        ("2031-03-03", "2031-03-16"),
        ("2031-03-17", "2031-03-30"),
    ]


def test_evidence_calendar_is_read_for_four_windows_at_most(store: SqliteGraphStore) -> None:
    service = Service()

    _gather(store, service)

    assert len({each["from"] for each in service.windows()}) == 4


def test_evidence_client_that_no_record_holds_is_not_replaced_by_another(store: SqliteGraphStore) -> None:
    found = _gather(store, Service(events=(event(),)), client_mention="Nobody Ltd", city_mention="Quillon")

    assert found == Found()


def test_evidence_city_alone_gives_the_clients_who_are_there(store: SqliteGraphStore) -> None:
    found = _gather(store, Service(events=(event(),)), client_mention=None, city_mention="Quillon")

    assert (found.event_id, found.client_ids) == ("EV-1", ("CL-O",))


# ---------- a change ----------
def test_evidence_change_finds_the_pending_request_and_its_event(store: SqliteGraphStore) -> None:
    held = Service(events=(event(),), requests=(request("TR-1"),))

    found = _gather(store, held, kind="change", client_mention=None)

    assert (found.request_id, found.event_id, found.city_id) == ("TR-1", "EV-1", "C-Q")


def test_evidence_change_with_no_pending_request_is_not_a_new_trip(store: SqliteGraphStore) -> None:
    assert _gather(store, Service(events=(event(),)), kind="change") == Found()


# ---------- the preferences ----------
def test_evidence_reading_of_the_preferences_is_kept(store: SqliteGraphStore) -> None:
    found = _gather(store, Service(events=(event(),)))

    assert (found.preference_id, found.preferences) == ("PREF-7", READ)


def test_evidence_words_that_state_the_refundable_wish_are_kept(store: SqliteGraphStore) -> None:
    stated = Stated(preferences=READ, refundable_quote="before nine, please")

    found = _gather(store, Service(events=(event(),)), lambda _: stated)

    assert found.refundable_quote == "before nine, please"


@pytest.mark.parametrize("quote", ["never written", "", None])
def test_evidence_unfit_words_for_the_refundable_wish_leave_the_reading_as_it_is(
    store: SqliteGraphStore, quote: str | None
) -> None:
    stated = Stated(preferences=READ, refundable_quote=quote)

    found = _gather(store, Service(events=(event(),)), lambda _: stated)

    assert (found.preferences, found.refundable_quote) == (READ, None)


def test_evidence_employee_with_no_preferences_has_none_to_read(store: SqliteGraphStore) -> None:
    found = _gather(store, Service(events=(event(),), note=None))

    assert (found.event_id, found.preference_id) == ("EV-1", None)


def test_evidence_constraint_with_words_not_in_the_note_leaves_it_unread(store: SqliteGraphStore) -> None:
    span = c.Span(source_id=str(NOTE["source_id"]), quote="never written")
    invented = c.PreferenceConstraint(kind="other", time=None, span=span)
    reading = Stated(preferences=READ.model_copy(update={"constraints": (invented,)}))

    found = _gather(store, Service(events=(event(),)), lambda _: reading)

    assert (found.preference_id, found.preferences) == ("PREF-7", None)
