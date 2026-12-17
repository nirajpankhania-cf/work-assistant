"""Another task's rows never change a task's answers.

Two layers are attacked apart, because each hides a hole in the other:
- "raw sql": queries.sql on a plain connection, as the document script and a second engine run it.
  Only the scope predicates in the SQL protect it.
- "port": a typed question through the task's handle. Its connection cannot see another task's rows at all.
"""

import re
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from core.graph.sqlite_store import SqliteGraphStore, named_statements
from tests.graph.conftest import PROBES, AllEdges, AllNodes, StoreWith
from tests.graph.graphs import (
    B_EDGES,
    B_NODES,
    CASES,
    EMPLOYEE,
    GRAPH_A,
    GRAPH_A_AND_B,
    ORACLE_COLUMNS,
    A,
    B,
    Case,
    Rows,
    in_order,
    load,
)
from tests.graph.oracle import ORACLE, Graph

QUERIES = named_statements(
    (Path(__file__).parents[2] / "src/core/graph/queries.sql").read_text(encoding="utf-8")
)
SCOPE_PREDICATE = re.compile(
    r"(?:\b\w+\.)?scope\s*(?:=\s*(?::task|'ref'|\w+\.scope)|IN\s*\('ref',\s*:task\))"
)
UNSCOPED = {name: SCOPE_PREDICATE.sub("1=1", sql) for name, sql in QUERIES.items()}
ONLY_B = Graph(B_NODES, B_EDGES)

Run = Callable[[str, Case], Rows]


def _raw(graph_path: Path, catalogue: dict[str, str]) -> Run:
    def run(task: str, case: Case) -> Rows:
        connection = sqlite3.connect(graph_path)
        connection.row_factory = sqlite3.Row
        try:
            found = connection.execute(catalogue[case[1]], {**case[2], "task": task}).fetchall()
            return in_order([dict(row) for row in found])
        finally:
            connection.close()

    return run


@pytest.fixture(params=["raw sql", "port"])
def run(request: pytest.FixtureRequest, store: SqliteGraphStore, graph_path: Path) -> Run:
    if request.param == "raw sql":
        return _raw(graph_path, QUERIES)
    return lambda task, case: in_order(
        [row.model_dump(mode="json") for row in store.task(task, EMPLOYEE).query(case[0])]
    )


def _oracle(task: str, case: Case) -> Rows:
    columns = ORACLE_COLUMNS[case[1]]
    return in_order(
        [dict(zip(columns, row, strict=True)) for row in ORACLE[case[1]](GRAPH_A_AND_B, task, **case[2])]
    )


# ---------- task A is not changed by task B ----------


@pytest.mark.parametrize("case", CASES.values(), ids=list(CASES))
def test_task_a_answer_is_the_same_after_task_b_rows_arrive(
    store: SqliteGraphStore, run: Run, case: Case
) -> None:
    load(store, GRAPH_A)
    before = run(A, case)

    load(store, ONLY_B)

    assert run(A, case) == before


def test_task_b_rows_change_every_query_when_the_scope_predicates_are_removed(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    # Sanity check of the poison: without the predicates, every query has an answer that moves.
    unscoped = _raw(graph_path, UNSCOPED)
    load(store, GRAPH_A)
    before = [unscoped(A, case) for case in CASES.values()]

    load(store, ONLY_B)

    after = [unscoped(A, case) for case in CASES.values()]
    moved = {case[1] for case, was, now in zip(CASES.values(), before, after, strict=True) if was != now}
    assert moved == set(QUERIES)


# ---------- task B sees nothing of task A ----------


def test_task_b_handle_sees_no_row_in_task_a_scope(store_with: StoreWith) -> None:
    store = store_with(PROBES)
    load(store, GRAPH_A_AND_B)
    handle = store.task(B, EMPLOYEE)

    scopes = {row.scope for row in handle.query(AllNodes())} | {row.scope for row in handle.query(AllEdges())}

    assert scopes == {B, "ref"}


# ---------- the SQL agrees with the plain-Python oracle, for both tasks ----------


@pytest.mark.parametrize("task", [A, B], ids=["task A", "task B"])
@pytest.mark.parametrize("case", CASES.values(), ids=list(CASES))
def test_query_gives_the_rows_the_plain_python_oracle_gives(
    store: SqliteGraphStore, run: Run, task: str, case: Case
) -> None:
    load(store, GRAPH_A_AND_B)

    assert run(task, case) == _oracle(task, case)
