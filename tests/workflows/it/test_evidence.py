"""What gather reads for an IT request. Every value is invented."""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.graph.build import GraphBuilder
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import TaskGraph
from core.ports.service import ServiceFailure, ServiceRead
from workflows.it.evidence import Said, evidence, found_for

LEDGER = {
    "resource_id": "RES-L",
    "name": "Quillon Ledger",
    "aliases": [],
    "type": "workspace",
    "levels": ["read", "edit"],
    "project_id": None,
    "owner_history": [{"owner_id": "E-OWNER", "queue": "Owner queue", "effective": "2030-01-01"}],
}


def _message(msg_id: str, text: str | None, role: str = "employee") -> dict[str, Any]:
    who = {"sender": "ann@firm.example", "author_role": role}
    return {"msg_id": msg_id, "employee_id": "E-7", "sent_at": "2031-03-02T10:00", "text": text, **who}


class Service:
    """Searches as the directory does: the whole term, inside a name. Keeps what it was asked."""

    def __init__(self, *messages: dict[str, Any]) -> None:
        self.messages, self.asked = messages, list[ServiceRead]()

    def read(self, call: ServiceRead) -> dict[str, Any]:
        self.asked.append(call)
        if call.route == "/v1/resources":
            term = dict(call.query)["q"].lower()
            return {"resources": [LEDGER] if term in str(LEDGER["name"]).lower() else []}
        return {"messages": list(self.messages)}


def _frame(mention: str | None = "the Quillon Ledger folder") -> c.RequestFrame:
    received = datetime(2031, 3, 14, 9)
    intent = c.ITIntent(resource_mention=mention, level="edit", history="unknown")
    return c.RequestFrame(
        task_id="T-7", employee_id="E-7", received_at=received, as_of=received.date(), intent=intent
    )


def _no_history(*_: object) -> None:
    return None


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteGraphStore]:
    opened = SqliteGraphStore(tmp_path / "graph.sqlite")
    yield opened
    opened.close()


def _gather(store: SqliteGraphStore, service: Service, history: Any = _no_history, **frame: Any) -> TaskGraph:
    graph = store.task("T-7", "E-7")
    evidence(history)(service, GraphBuilder(service, store, "T-7", "E-7"), graph, _frame(**frame))
    return graph


# ---------- the resource ----------
def test_evidence_resource_the_request_names_is_found_and_stored(store: SqliteGraphStore) -> None:
    graph = _gather(store, Service())

    assert found_for(graph, "T-7").resource_id == "RES-L"
    assert graph.node("RES-L").type == "Resource"


# ---------- the history ----------
WORKED = "The ledger opened fine in February."
CLAIM = c.HistoryClaim(history="worked_before", span=c.Span(source_id="M-1", quote="opened fine"))


def test_evidence_history_is_read_from_the_14_days_up_to_the_request(store: SqliteGraphStore) -> None:
    service = Service(_message("M-1", WORKED))

    _gather(store, service)

    windows = {call.query for call in service.asked if call.route == "/v1/employees/{id}/messages"}
    assert windows == {(("from", "2031-03-01"), ("to", "2031-03-14"))}


def test_evidence_claim_of_the_history_reader_is_kept(store: SqliteGraphStore) -> None:
    graph = _gather(store, Service(_message("M-1", WORKED)), lambda *_: CLAIM)

    assert found_for(graph, "T-7").claim == CLAIM


def test_evidence_message_of_someone_else_never_reaches_the_history_reader(store: SqliteGraphStore) -> None:
    given: list[tuple[Said, ...]] = []
    service = Service(_message("M-1", WORKED), _message("M-2", None, "third_party"))

    _gather(store, service, lambda _, said: given.append(said))

    assert given == [(Said(source_id="M-1", text=WORKED),)]


def test_evidence_claim_with_words_not_in_its_source_is_dropped(store: SqliteGraphStore) -> None:
    invented = c.HistoryClaim(history="worked_before", span=c.Span(source_id="M-1", quote="never written"))

    graph = _gather(store, Service(_message("M-1", WORKED)), lambda *_: invented)

    assert found_for(graph, "T-7").claim is None


def test_evidence_messages_that_cannot_be_loaded_stop_the_task(store: SqliteGraphStore) -> None:
    # The builder reports a failed load as a value. Unread, it would pass for an employee who said nothing.
    class Flaky(Service):
        def read(self, call: ServiceRead) -> dict[str, Any]:
            first = all(asked.route != call.route for asked in self.asked)
            body = super().read(call)
            if first and call.route == "/v1/employees/{id}/messages":
                raise ServiceFailure("unavailable")
            return body

    with pytest.raises(ServiceFailure):
        _gather(store, Flaky())


def test_evidence_history_reader_is_told_what_the_request_calls_the_resource(store: SqliteGraphStore) -> None:
    told: list[object] = []

    def read(*given: object) -> None:
        told.append(given[0])

    _gather(store, Service(_message("MSG-1", "It opened last week.")), read)

    assert told == ["the Quillon Ledger folder"]
