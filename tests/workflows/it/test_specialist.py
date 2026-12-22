"""The Access agent over a real graph store. Every value is invented."""

from collections.abc import Iterator
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.graph.sqlite_store import SqliteGraphStore
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import Edge, Node, TaskCitations, TaskGraph
from workflows.it.evidence import Found, Said, leave
from workflows.it.proposal import ITProposal
from workflows.it.specialist import specialist

POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Desk",
)
WORKED = c.HistoryClaim(history="worked_before", span=c.Span(source_id="M-1", quote="opened fine"))


def _no_history(*_: object) -> None:
    return None


@pytest.fixture
def graph(tmp_path: Path) -> Iterator[TaskGraph]:
    """One resource whose owner changes on the day after the request, and two policies."""
    store = SqliteGraphStore(tmp_path / "graph.sqlite")
    store.put_reference(Node(id="RES-L", type="Resource", raw="{}"))
    for owner, queue, day in (("E-1", "First queue", 1), ("E-2", "Second queue", 15)):
        since = date(2031, 3, day)
        store.put_reference(
            Edge(src="RES-L", type="OWNED_BY", dst=owner, valid_from=since, props={"queue": queue})
        )
    for policy, status in (("POL-NOW", "in_force"), ("POL-OLD", "superseded")):
        store.put_reference(Node(id=policy, type="Policy", props={"status": status}, raw="Policy text"))
    yield store.task("T-7", "E-7")
    store.close()


def _hold(graph: TaskGraph) -> None:
    graph.put_node(Node(id="GRANT-E", type="Grant", raw="{}"))
    props: dict[str, Any] = {"level": "edit", "grant_id": "GRANT-E"}
    graph.put_edge(Edge(src="E-7", type="GRANTS", dst="RES-L", props=props))


def _propose(graph: TaskGraph, found: Found, history: Any = _no_history, said: c.History = "unknown") -> Any:
    leave(graph, "T-7", found)
    received = datetime(2031, 3, 14, 9)
    intent = c.ITIntent(resource_mention="the ledger", level="edit", history=said)
    frame = c.RequestFrame(
        task_id="T-7", employee_id="E-7", received_at=received, as_of=date(2031, 3, 20), intent=intent
    )
    given: Any = {"frame": frame, "policy": POLICY, "graph": graph, "service": None, "models": None}
    return specialist(("POL-NOW", "POL-OLD"), history)(SpecialistInput(**given))


# ---------- specialist ----------
def test_specialist_access_not_held_drafts_a_request_to_the_owner_on_that_day(graph: TaskGraph) -> None:
    proposal: ITProposal = _propose(graph, Found(resource_id="RES-L"))

    assert proposal.draft is not None
    assert (proposal.draft.ticket_type, proposal.draft.queue) == ("access_request", "First queue")


def test_specialist_words_that_fit_no_single_resource_are_unresolved(graph: TaskGraph) -> None:
    proposal = _propose(graph, Found(resource_id=None))

    assert [finding.kind for finding in proposal.findings] == ["resource_unresolved"]


def test_specialist_access_that_worked_before_is_an_incident(graph: TaskGraph) -> None:
    _hold(graph)

    proposal = _propose(graph, Found(resource_id="RES-L", claim=WORKED))

    assert proposal.facts.ticket_type == "incident"


def test_specialist_history_stated_in_the_request_is_used(graph: TaskGraph) -> None:
    _hold(graph)

    proposal = _propose(graph, Found(resource_id="RES-L"), said="worked_before")

    assert proposal.facts.ticket_type == "incident"


def _answer(graph: TaskGraph, text: str) -> None:
    graph.put_node(Node(id="ANS-1", type="Answer", props={"answer_id": "ANS-1", "text": text}, raw=text))
    about = c.About(type="task", id="T-7")
    graph.put_node(Node(id=answer_pointer(about), type="Finding", props={"answer_id": "ANS-1"}))


def _reads_the_answer(_mention: str, said: tuple[Said, ...]) -> c.HistoryClaim:
    [answer] = said
    return c.HistoryClaim(history="worked_before", span=c.Span(source_id="ANS-1", quote=answer.text))


def test_specialist_answer_settles_the_history(graph: TaskGraph) -> None:
    _hold(graph)
    _answer(graph, "Fine until Monday.")

    proposal = _propose(graph, Found(resource_id="RES-L"), _reads_the_answer)

    assert proposal.facts.ticket_type == "incident"


def test_specialist_answer_that_settles_nothing_drafts_nothing(graph: TaskGraph) -> None:
    _hold(graph)
    _answer(graph, "Not sure.")

    assert _propose(graph, Found(resource_id="RES-L")).draft is None


def test_specialist_cites_its_records_the_policies_in_force_and_the_words(graph: TaskGraph) -> None:
    _hold(graph)
    graph.put_node(Node(id="M-1", type="Message", props={"author_role": "employee"}, raw="{}"))

    _propose(graph, Found(resource_id="RES-L", claim=WORKED))

    assert {(row.source_id, row.quote) for row in graph.query(TaskCitations())} == {
        ("RES-L", None),
        ("GRANT-E", None),
        ("POL-NOW", None),
        ("M-1", "opened fine"),
    }
