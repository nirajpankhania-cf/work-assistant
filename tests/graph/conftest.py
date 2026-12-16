"""A real store on a file in the test's own temporary folder. No network, no shared state."""

from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from core.contracts import Shape
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Query

TASK = "WA-D003"
OTHER_TASK = "WA-D008"
EMPLOYEE = "E-1042"


class NodeRecord(Shape):
    scope: str
    id: str
    type: str
    props: str
    raw: str | None


class EdgeRecord(Shape):
    scope: str
    src: str
    type: str
    dst: str
    valid_from: str | None
    valid_to: str | None
    props: str


class AllNodes(Query[NodeRecord]):
    name = "nodes"


class AllEdges(Query[EdgeRecord]):
    name = "edges"


# Statements no agent could run. They have no scope predicate, so they show what a handle can see at all.
PROBES = {
    "nodes": "SELECT scope, id, type, props, raw FROM nodes ORDER BY scope, id",
    "edges": "SELECT scope, src, type, dst, valid_from, valid_to, props FROM edges"
    " ORDER BY scope, src, dst, valid_from",
}


def statement(name: str) -> Query[Any]:
    """A question for the catalogue entry `name`, for a statement that has no typed query of its own."""
    question: Query[Any] = type("Statement", (Query[NodeRecord],), {"name": name})()
    return question


StoreWith = Callable[[Mapping[str, str]], SqliteGraphStore]


@pytest.fixture
def graph_path(tmp_path: Path) -> Path:
    return tmp_path / "graph.sqlite"


@pytest.fixture
def store_with(graph_path: Path) -> Iterator[StoreWith]:
    """Build a store whose catalogue is the given statements."""
    opened: list[SqliteGraphStore] = []

    def build(queries: Mapping[str, str]) -> SqliteGraphStore:
        opened.append(SqliteGraphStore(graph_path, queries))
        return opened[-1]

    yield build
    for store in opened:
        store.close()


@pytest.fixture
def probe_store(store_with: StoreWith) -> SqliteGraphStore:
    return store_with(PROBES)


@pytest.fixture
def store(graph_path: Path) -> Iterator[SqliteGraphStore]:
    """A store with the real catalogue, queries.sql."""
    store = SqliteGraphStore(graph_path)
    yield store
    store.close()
