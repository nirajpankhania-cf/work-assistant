"""Q1 to Q7 through the port, on the real store, over the hand-built graph.

The expected rows for Q1 to Q4 follow the cases in scripts/check_graph_queries.py. The Q5, Q1b, Q6 and Q7
rows are new and need Julian's review. Q1b is a Timesheet rule, so its rows are his to confirm.
"""

from typing import Any

import pytest

from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import ALL_QUERIES, Query
from tests.graph.graphs import CASES, EMPLOYEE, GRAPH_A, A, Rows, in_order, load


@pytest.mark.parametrize(("question", "expected"), [(c[0], c[3]) for c in CASES.values()], ids=list(CASES))
def test_query_for_task_a_on_the_hand_built_graph_gives_the_expected_rows(
    store: SqliteGraphStore, question: Query[Any], expected: Rows
) -> None:
    load(store, GRAPH_A)

    rows = store.task(A, EMPLOYEE).query(question)

    assert in_order([row.model_dump(mode="json") for row in rows]) == in_order(expected)


def test_every_query_the_port_names_has_a_case_on_the_hand_built_graph() -> None:
    assert {type(case[0]) for case in CASES.values()} == set(ALL_QUERIES)
