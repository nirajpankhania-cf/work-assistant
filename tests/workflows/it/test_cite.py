"""What an IT result is cited to, read back through Q7 from a real store. Every value is invented."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core.contracts import Span
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Node, TaskCitations, TaskGraph
from workflows.it.cite import cite


@pytest.fixture
def graph(tmp_path: Path) -> Iterator[TaskGraph]:
    store = SqliteGraphStore(tmp_path / "graph.sqlite")
    task = store.task("T-7", "E-7")
    task.put_node(Node(id="RES-A", type="Resource", raw="{}"))
    task.put_node(Node(id="GRANT-E", type="Grant", raw="{}"))
    task.put_node(Node(id="POL-1", type="Policy", raw="Policy text"))
    task.put_node(Node(id="MSG-1", type="Message", raw="{}"))
    yield task
    store.close()


def _cited(graph: TaskGraph) -> set[tuple[str, str | None]]:
    return {(row.source_id, row.quote) for row in graph.query(TaskCitations())}


# ---------- cite ----------
def test_cite_records_that_decided_the_result_are_cited_whole(graph: TaskGraph) -> None:
    cite(graph, "T-7", records=("RES-A", "GRANT-E"), policies=(), said=())

    assert _cited(graph) == {("RES-A", None), ("GRANT-E", None)}


def test_cite_policies_that_govern_the_result_are_cited(graph: TaskGraph) -> None:
    cite(graph, "T-7", records=("RES-A",), policies=("POL-1",), said=())

    assert ("POL-1", None) in _cited(graph)


def test_cite_employee_message_is_cited_by_its_words(graph: TaskGraph) -> None:
    # The stored record holds an author_role the gateway added, so the checker refuses the record as a quote.
    said = (Span(source_id="MSG-1", quote="words the employee wrote"),)

    cite(graph, "T-7", records=("RES-A",), policies=(), said=said)

    assert ("MSG-1", "words the employee wrote") in _cited(graph)


def test_cite_message_and_answer_are_both_cited(graph: TaskGraph) -> None:
    graph.put_node(Node(id="ANS-1", type="Answer", raw="{}"))
    said = tuple(Span(source_id=source, quote="words they wrote") for source in ("MSG-1", "ANS-1"))

    cite(graph, "T-7", records=(), policies=(), said=said)

    assert _cited(graph) == {("MSG-1", "words they wrote"), ("ANS-1", "words they wrote")}
