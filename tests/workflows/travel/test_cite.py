"""What a travel result is cited to, read back through Q7 from a real store. Every value is invented."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Node, TaskCitations, TaskGraph
from workflows.travel.cite import cite

LIMIT, WISH = "No flights before 07:00", "Refundable fares, please"


@pytest.fixture
def graph(tmp_path: Path) -> Iterator[TaskGraph]:
    store = SqliteGraphStore(tmp_path / "graph.sqlite")
    yield store.task("T-7", "E-7")
    store.close()


def _quote(graph: TaskGraph, text: str, *picked: str | None) -> str | None:
    """What Q7 gives for preferences with this text, where a reader picked these words."""
    raw = json.dumps({"source_id": "PREF-7", "text": text}, ensure_ascii=False)
    graph.put_node(Node(id="PREF-7", type="Preference", raw=raw))
    cite(graph, "T-7", {"preferences": ("PREF-7",)}, {"PREF-7": picked})
    [row] = graph.query(TaskCitations())
    return row.quote


def test_cite_source_with_no_cut_is_quoted_whole_whatever_a_reader_picked(graph: TaskGraph) -> None:
    assert _quote(graph, f"{LIMIT}. {WISH}.", LIMIT, WISH) is None


def test_cite_source_with_a_cut_is_quoted_by_the_first_words_that_a_reader_picked(graph: TaskGraph) -> None:
    assert _quote(graph, f"{WISH}. {LIMIT}. My PIN is [withheld].", LIMIT, WISH) == LIMIT


@pytest.mark.parametrize(
    "unfit",
    [None, "", "Not in the text at all", "before 07:00", "My PIN is [withheld]", "My lounge PIN is"],
    ids=["none", "empty", "not_in_the_source", "too_short", "with_the_marker", "beside_the_marker"],
)
def test_cite_picked_words_that_cannot_be_cited_give_way_to_the_next(
    graph: TaskGraph, unfit: str | None
) -> None:
    assert _quote(graph, f"{WISH}. {LIMIT}. My lounge PIN is [withheld].", unfit, WISH) == WISH


def test_cite_source_with_a_cut_and_no_fit_words_has_no_quote(graph: TaskGraph) -> None:
    assert _quote(graph, "My lounge PIN is [withheld].", None) is None


def test_cite_words_of_a_record_are_quoted_as_its_json_text_writes_them(graph: TaskGraph) -> None:
    words = 'No "red-eye" flights,\nplease'

    assert _quote(graph, f"{words}. PIN [withheld].", words) == r"No \"red-eye\" flights,\nplease"
