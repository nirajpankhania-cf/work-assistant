import sqlite3
from datetime import date
from typing import Any

import pytest

from core.contracts import ContractError
from core.graph.sqlite_store import EdgeRefused, QueryNotBuilt, SqliteGraphStore, named_statements
from core.ports.graph_store import (
    Edge,
    EffectiveAccess,
    GraphStore,
    Node,
    Query,
    TaskCitations,
    TravelDayCode,
    TripProjects,
    UnknownNode,
)
from tests.graph.conftest import (
    EMPLOYEE,
    OTHER_TASK,
    PROBES,
    TASK,
    AllEdges,
    AllNodes,
    StoreWith,
    statement,
)

RESOURCE = Node(
    id="RES-D01", type="Resource", props={"name": "Meadowbridge Workspace", "kind": "w"}, raw="{}"
)
TICKET = Node(id="IT-1901", type="Ticket", props={"state": "pending_owner_approval"})


def _as_the_port(store: SqliteGraphStore) -> GraphStore:
    """Not called. mypy fails here if the store stops fitting the frozen port."""
    return store


# ---------- query ----------

NOT_BUILT: list[Query[Any]] = [
    TravelDayCode(day=date(2026, 7, 14)),
    TripProjects(client_id="CL-D01", depart_date=date(2026, 7, 28), return_date=date(2026, 7, 29)),
    TaskCitations(),
]


@pytest.mark.parametrize("question", NOT_BUILT, ids=[question.name for question in NOT_BUILT])
def test_query_with_no_statement_in_the_catalogue_raises_query_not_built(
    store: SqliteGraphStore, question: Query[Any]
) -> None:
    with pytest.raises(QueryNotBuilt):
        store.task(TASK, EMPLOYEE).query(question)


def test_query_binds_the_task_and_the_employee_of_its_handle(store_with: StoreWith) -> None:
    store = store_with(
        {"nodes": "SELECT :task AS scope, :employee AS id, '' AS type, '' AS props, NULL AS raw"}
    )

    rows = store.task(TASK, EMPLOYEE).query(AllNodes())

    assert [(row.scope, row.id) for row in rows] == [(TASK, EMPLOYEE)]


def test_query_row_that_does_not_fit_its_shape_raises_contract_error(store: SqliteGraphStore) -> None:
    graph = store.task(TASK, EMPLOYEE)
    graph.put_edge(
        Edge(src=EMPLOYEE, type="GRANTS", dst="RES-D01", props={"level": "owner", "grant_id": "GR-D001"})
    )

    with pytest.raises(ContractError):
        graph.query(EffectiveAccess(resource_id="RES-D01"))


# ---------- node ----------


def test_node_put_as_reference_is_read_back_unchanged_by_any_task(probe_store: SqliteGraphStore) -> None:
    probe_store.put_reference(RESOURCE)

    assert probe_store.task(TASK, EMPLOYEE).node("RES-D01") == RESOURCE


def test_node_put_by_a_task_is_read_back_unchanged_by_that_task(probe_store: SqliteGraphStore) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)

    graph.put_node(TICKET)

    assert graph.node("IT-1901") == TICKET


def test_node_put_by_another_task_raises_unknown_node(probe_store: SqliteGraphStore) -> None:
    probe_store.task(OTHER_TASK, EMPLOYEE).put_node(TICKET)

    with pytest.raises(UnknownNode):
        probe_store.task(TASK, EMPLOYEE).node("IT-1901")


def test_node_with_an_id_in_both_scopes_is_the_task_own_record(probe_store: SqliteGraphStore) -> None:
    probe_store.put_reference(Node(id="IT-1901", type="Ticket", props={"state": "from the reference scope"}))
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(TICKET)

    assert graph.node("IT-1901") == TICKET


# ---------- put_node ----------


def test_put_node_stores_its_props_as_canonical_json_in_the_task_scope(probe_store: SqliteGraphStore) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)

    graph.put_node(RESOURCE)

    assert [(row.scope, row.props) for row in graph.query(AllNodes())] == [
        (TASK, '{"kind":"w","name":"Meadowbridge Workspace"}')
    ]


def test_put_reference_node_is_stored_in_the_shared_scope(probe_store: SqliteGraphStore) -> None:
    probe_store.put_reference(RESOURCE)

    assert [row.scope for row in probe_store.task(TASK, EMPLOYEE).query(AllNodes())] == ["ref"]


def test_put_node_twice_leaves_one_node(probe_store: SqliteGraphStore) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(TICKET)

    graph.put_node(TICKET)

    assert [row.id for row in graph.query(AllNodes())] == ["IT-1901"]


def test_put_node_again_with_a_new_state_keeps_the_newer_record(probe_store: SqliteGraphStore) -> None:
    # §3.2: systems of record are re-read before a write, because an earlier task may have changed them.
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(TICKET)
    closed = Node(id="IT-1901", type="Ticket", props={"state": "closed"}, raw="new")

    graph.put_node(closed)

    assert graph.node("IT-1901") == closed


# ---------- put_edge ----------

ASSIGNMENT = Edge(src=EMPLOYEE, type="ASSIGNED_TO", dst="PRJ-D01", valid_from=date(2026, 2, 1))


def test_put_edge_is_stored_with_iso_dates_and_canonical_props_in_the_task_scope(
    probe_store: SqliteGraphStore,
) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)

    graph.put_edge(ASSIGNMENT.model_copy(update={"props": {"b": 1, "a": 2}}))

    assert [row.model_dump() for row in graph.query(AllEdges())] == [
        {
            "scope": TASK,
            "src": EMPLOYEE,
            "type": "ASSIGNED_TO",
            "dst": "PRJ-D01",
            "valid_from": "2026-02-01",
            "valid_to": None,
            "props": '{"a":2,"b":1}',
        }
    ]


def test_put_reference_edge_is_stored_in_the_shared_scope(probe_store: SqliteGraphStore) -> None:
    probe_store.put_reference(Edge(src="CODE-1", type="FUNDS", dst="PRJ-D01"))

    assert [row.scope for row in probe_store.task(TASK, EMPLOYEE).query(AllEdges())] == ["ref"]


# Each has no date in at least one column, as every edge built from the development records does.
# A plain unique index would not stop these repeating, because SQLite treats NULLs as distinct.
REPEATABLE_EDGES = [
    Edge(src="CODE-1", type="FUNDS", dst="PRJ-D01"),
    ASSIGNMENT,
    Edge(src=EMPLOYEE, type="GRANTS", dst="RES-D05", props={"level": "edit", "grant_id": "GR-D001"}),
    Edge(src="RES-D01", type="OWNED_BY", dst="E-D902", valid_to=date(2026, 7, 17)),
]


@pytest.mark.parametrize("edge", REPEATABLE_EDGES, ids=[edge.type for edge in REPEATABLE_EDGES])
def test_put_edge_twice_leaves_one_edge(probe_store: SqliteGraphStore, edge: Edge) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_edge(edge)

    graph.put_edge(edge)

    assert len(graph.query(AllEdges())) == 1


def test_put_reference_edge_twice_leaves_one_edge(probe_store: SqliteGraphStore) -> None:
    probe_store.put_reference(REPEATABLE_EDGES[0])

    probe_store.put_reference(REPEATABLE_EDGES[0])

    assert len(probe_store.task(TASK, EMPLOYEE).query(AllEdges())) == 1


def test_put_edge_same_ends_with_another_start_date_keeps_both(probe_store: SqliteGraphStore) -> None:
    # An owner who hands a resource over and later takes it back owns it twice.
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_edge(ASSIGNMENT)

    graph.put_edge(ASSIGNMENT.model_copy(update={"valid_from": date(2026, 7, 18)}))

    assert [row.valid_from for row in graph.query(AllEdges())] == ["2026-02-01", "2026-07-18"]


def test_put_edge_same_ends_with_another_end_date_keeps_both(probe_store: SqliteGraphStore) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_edge(ASSIGNMENT)

    graph.put_edge(ASSIGNMENT.model_copy(update={"valid_to": date(2026, 7, 14)}))

    assert [row.valid_to for row in graph.query(AllEdges())] == [None, "2026-07-14"]


def test_put_edge_again_with_props_keys_in_another_order_leaves_one_edge(
    probe_store: SqliteGraphStore,
) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_edge(
        Edge(src=EMPLOYEE, type="GRANTS", dst="RES-D05", props={"level": "edit", "grant_id": "GR-D001"})
    )

    graph.put_edge(
        Edge(src=EMPLOYEE, type="GRANTS", dst="RES-D05", props={"grant_id": "GR-D001", "level": "edit"})
    )

    assert len(graph.query(AllEdges())) == 1


# ---------- put_edge: only the employee's words make a work claim (§5.3) ----------

CLAIM = Node(id="WC-1", type="WorkClaim")
STATES = Edge(src="NT-D0001", type="STATES", dst="WC-1", props={"span": "6h"})


def _note(author_role: str) -> Node:
    return Node(id="NT-D0001", type="Note", props={"author_role": author_role})


def test_put_edge_states_a_work_claim_from_the_employee_own_note_is_stored(
    probe_store: SqliteGraphStore,
) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(CLAIM)
    graph.put_node(_note("employee"))

    graph.put_edge(STATES)

    assert [row.type for row in graph.query(AllEdges())] == ["STATES"]


REFUSED_SOURCES = {
    "a third party wrote it": [CLAIM, _note("third_party")],
    "it has no author role": [CLAIM, Node(id="NT-D0001", type="Note")],
    "it is not in the graph": [CLAIM],
}


@pytest.mark.parametrize("stored", REFUSED_SOURCES.values(), ids=REFUSED_SOURCES.keys())
def test_put_edge_states_a_work_claim_from_a_source_not_known_as_the_employee_is_refused(
    probe_store: SqliteGraphStore, stored: list[Node]
) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    for node in stored:
        graph.put_node(node)

    with pytest.raises(EdgeRefused):
        graph.put_edge(STATES)


def test_put_edge_states_a_claim_that_is_not_in_the_graph_is_refused(probe_store: SqliteGraphStore) -> None:
    # The store cannot tell what the edge points at, so it cannot tell that the rule does not apply.
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(_note("third_party"))

    with pytest.raises(EdgeRefused):
        graph.put_edge(STATES)


def test_put_edge_refused_leaves_no_edge(probe_store: SqliteGraphStore) -> None:
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(CLAIM)
    graph.put_node(_note("third_party"))

    with pytest.raises(EdgeRefused):
        graph.put_edge(STATES)

    assert graph.query(AllEdges()) == ()


def test_put_edge_states_something_other_than_a_work_claim_is_not_held_to_the_rule(
    probe_store: SqliteGraphStore,
) -> None:
    # Preference -- STATES --> Constraint (§3.1). The rule is about work claims only.
    graph = probe_store.task(TASK, EMPLOYEE)
    graph.put_node(Node(id="PREF-1", type="Preference"))
    graph.put_node(Node(id="CON-1", type="Constraint"))

    graph.put_edge(Edge(src="PREF-1", type="STATES", dst="CON-1"))

    assert len(graph.query(AllEdges())) == 1


# ---------- a resumed run ----------


def test_second_store_on_the_same_file_putting_the_same_rows_leaves_them_unchanged(
    probe_store: SqliteGraphStore, store_with: StoreWith
) -> None:
    probe_store.put_reference(RESOURCE)
    probe_store.task(TASK, EMPLOYEE).put_edge(ASSIGNMENT)
    first = probe_store.task(TASK, EMPLOYEE)
    before = (first.query(AllNodes()), first.query(AllEdges()))
    probe_store.close()

    resumed = store_with(PROBES)
    resumed.put_reference(RESOURCE)
    resumed.task(TASK, EMPLOYEE).put_edge(ASSIGNMENT)

    again = resumed.task(TASK, EMPLOYEE)
    assert (again.query(AllNodes()), again.query(AllEdges())) == before


# ---------- a task's handle: what it can see ----------
# The probes have no scope predicate at all. They stand for a query written carelessly later.


def _three_scopes(store: SqliteGraphStore) -> None:
    store.put_reference(Node(id="N-ref", type="Ticket"))
    store.put_reference(Edge(src="S-ref", type="ABOUT", dst="RES-D01"))
    for task in (TASK, OTHER_TASK):
        store.task(task, EMPLOYEE).put_node(Node(id=f"N-{task}", type="Ticket"))
        store.task(task, EMPLOYEE).put_edge(Edge(src=f"S-{task}", type="ABOUT", dst="RES-D01"))


def test_task_unscoped_query_over_nodes_returns_ref_and_its_own_task_only(
    probe_store: SqliteGraphStore,
) -> None:
    _three_scopes(probe_store)

    rows = probe_store.task(TASK, EMPLOYEE).query(AllNodes())

    assert [row.scope for row in rows] == [TASK, "ref"]


def test_task_unscoped_query_over_edges_returns_ref_and_its_own_task_only(
    probe_store: SqliteGraphStore,
) -> None:
    _three_scopes(probe_store)

    rows = probe_store.task(TASK, EMPLOYEE).query(AllEdges())

    assert [row.scope for row in rows] == [TASK, "ref"]


def test_task_unscoped_query_over_a_typed_view_returns_ref_and_its_own_task_only(
    store_with: StoreWith,
) -> None:
    store = store_with(
        {"nodes": "SELECT scope, event_id AS id, '' AS type, '' AS props, NULL AS raw FROM v_event"}
    )
    event = Node(id="EV-D0001", type="CalendarEvent", props={"day": "2026-07-14"})
    store.put_reference(event)
    for task in (TASK, OTHER_TASK):
        store.task(task, EMPLOYEE).put_node(event)

    rows = store.task(TASK, EMPLOYEE).query(AllNodes())

    assert sorted(row.scope for row in rows) == [TASK, "ref"]


def test_task_handle_whose_task_attribute_is_overwritten_still_reads_no_other_task(
    probe_store: SqliteGraphStore,
) -> None:
    _three_scopes(probe_store)
    graph = probe_store.task(TASK, EMPLOYEE)

    graph._task_id = OTHER_TASK

    assert [row.scope for row in graph.query(AllNodes())] == [TASK, "ref"]


def test_task_named_as_the_shared_scope_is_refused(probe_store: SqliteGraphStore) -> None:
    # 'ref' is the shared scope. A task with that name would read and be read by every task.
    with pytest.raises(ValueError, match="ref"):
        probe_store.task("ref", EMPLOYEE)


# ---------- a task's handle: what its read connection refuses ----------
# No agent can reach these statements. They show what the connection behind a query refuses.

FORBIDDEN = {
    "insert": "INSERT INTO main.nodes VALUES('ref', 'N-NEW', 'Code', '{}', NULL)",
    "update": "UPDATE main.edges SET scope='ref'",
    "delete": "DELETE FROM main.nodes",
    "drop": "DROP TABLE main.edges",
    "widen its own scope": "INSERT INTO reader_scope VALUES('WA-D008')",
    "drop its own confinement": "DROP VIEW temp.nodes",
    "attach another file": "ATTACH ':memory:' AS other",
    "pragma": "PRAGMA query_only=OFF",
}


@pytest.mark.parametrize("name", sorted(FORBIDDEN), ids=sorted(FORBIDDEN))
def test_task_query_statement_that_is_not_a_read_is_refused_by_the_connection(
    store_with: StoreWith, name: str
) -> None:
    store = store_with(FORBIDDEN)

    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        store.task(TASK, EMPLOYEE).query(statement(name))


AROUND_THE_VIEWS = {
    "the real table by its full name": "SELECT scope FROM main.nodes",
    "a typed view in the file": "SELECT scope FROM main.v_event",
}


@pytest.mark.parametrize("name", sorted(AROUND_THE_VIEWS), ids=sorted(AROUND_THE_VIEWS))
def test_task_query_statement_that_goes_around_the_scoped_views_is_refused(
    store_with: StoreWith, name: str
) -> None:
    store = store_with(AROUND_THE_VIEWS)
    store.task(OTHER_TASK, EMPLOYEE).put_node(Node(id="EV-D0008", type="CalendarEvent"))

    with pytest.raises(sqlite3.DatabaseError, match="prohibited"):
        store.task(TASK, EMPLOYEE).query(statement(name))


# ---------- named_statements ----------


def test_named_statements_splits_the_text_at_each_name_line() -> None:
    text = "-- name: Q1\nSELECT 1\n  FROM nodes;\n\n-- name: Q2a\nSELECT 2;\n"

    assert named_statements(text) == {"Q1": "SELECT 1\n  FROM nodes;", "Q2a": "SELECT 2;"}


def test_named_statements_with_a_name_used_twice_raises() -> None:
    # The second would silently replace the first.
    with pytest.raises(ValueError, match="Q1"):
        named_statements("-- name: Q1\nSELECT 1;\n-- name: Q1\nSELECT 2;\n")
