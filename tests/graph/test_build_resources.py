"""Storing a resource a search found (§3.2, §3.4 Q4, D-42): the node, its former names and its dated owners.

The store is real, on a file in the test's own temporary folder. Nothing here reads the service: the
search is the caller's, and the builder is handed the record.
"""

from datetime import date
from pathlib import Path

import pytest

from core.graph.build import GraphBuilder, Loaded, RecordRefused, Reference
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Edge, Node, OwnerQueue, OwnerRow
from core.records import raw_text
from tests.graph import service as s
from tests.graph.graphs import CASES, EMPLOYEE, GRAPH_A_AND_B, A, B, Rows, in_order, load


def _builder(store: SqliteGraphStore, task_id: str = s.TASK_ID) -> GraphBuilder:
    return GraphBuilder(s.ScriptedReader(s.REPLIES), store, task_id, s.EMPLOYEE_ID)


# ---------- the node and its links ----------


def test_store_resource_stores_the_resource_with_its_raw_text_for_every_task(store: SqliteGraphStore) -> None:
    _builder(store).store_resource(s.RESOURCE)

    resource = store.task(s.OTHER_TASK_ID, s.EMPLOYEE_ID).node("RES-D01")
    assert (resource.type, resource.props["name"], resource.raw) == (
        "Resource",
        "Meadowbridge Workspace",
        raw_text(s.RESOURCE),
    )


def test_store_resource_links_the_resource_to_each_former_name_and_to_its_project(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).store_resource(s.RESOURCE)

    _, edges = s.rows(graph_path)
    assert [(scope, kind, dst) for scope, src, kind, dst, *_ in edges if kind != "OWNED_BY"] == [
        ("ref", "ALSO_KNOWN_AS", "alias:Meadowbridge project files"),
        ("ref", "BELONGS_TO", "PRJ-D01"),
    ]


def test_store_resource_stores_a_former_name_as_an_alias_node_with_its_text(store: SqliteGraphStore) -> None:
    _builder(store).store_resource(s.RESOURCE)

    alias = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("alias:Meadowbridge project files")
    assert (alias.type, alias.props) == ("Alias", {"text": "Meadowbridge project files"})


def test_store_resource_that_belongs_to_no_project_gets_no_project_link(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).store_resource({**s.RESOURCE, "project_id": None})

    _, edges = s.rows(graph_path)
    assert [edge for edge in edges if edge[2] == "BELONGS_TO"] == []


# ---------- the owners ----------


def test_store_resource_links_the_resource_to_one_owner_per_owner_period_with_its_date_and_queue(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).store_resource(s.RESOURCE)

    _, edges = s.rows(graph_path)
    assert [edge for edge in edges if edge[2] == "OWNED_BY"] == [
        ("ref", "RES-D01", "OWNED_BY", "E-D902", "2025-06-01", None, '{"queue":"Project Workspace Access"}'),
        ("ref", "RES-D01", "OWNED_BY", "E-D903", "2026-07-18", None, '{"queue":"Analytics Access"}'),
    ]


OWNER_ON = {
    "before the first owner": ("2025-05-31", []),
    "the day before the change": (
        "2026-07-17",
        [OwnerRow(queue="Project Workspace Access", owner_id="E-D902")],
    ),
    "the day of the change": ("2026-07-18", [OwnerRow(queue="Analytics Access", owner_id="E-D903")]),
    "the day after the change": ("2026-07-19", [OwnerRow(queue="Analytics Access", owner_id="E-D903")]),
}


@pytest.mark.parametrize(("day", "expected"), OWNER_ON.values(), ids=list(OWNER_ON))
def test_owner_queue_of_a_stored_resource_with_two_owner_periods_is_the_one_in_effect_on_the_day(
    store: SqliteGraphStore, day: str, expected: list[OwnerRow]
) -> None:
    _builder(store).store_resource(s.RESOURCE)
    question = OwnerQueue(resource_id="RES-D01", request_date=date.fromisoformat(day))

    rows = store.task(s.OTHER_TASK_ID, s.EMPLOYEE_ID).query(question)

    assert list(rows) == expected


def test_store_resource_stores_an_owner_as_an_employee_by_id_only(store: SqliteGraphStore) -> None:
    _builder(store).store_resource(s.RESOURCE)

    owner = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("E-D902")
    assert (owner.type, owner.props, owner.raw) == ("Employee", {"employee_id": "E-D902"}, None)


def test_store_resource_owned_by_an_employee_already_in_the_graph_leaves_that_employees_record_as_it_was(
    store: SqliteGraphStore,
) -> None:
    builder = _builder(store)
    reference = builder.load_reference()
    assert isinstance(reference, Reference)
    builder.load_task(s.TASK, reference)
    owned_by_the_employee = {
        **s.RESOURCE,
        "owner_history": [
            {"owner_id": s.EMPLOYEE_ID, "queue": "Analytics Access", "effective": "2025-06-01"}
        ],
    }

    builder.store_resource(owned_by_the_employee)

    assert store.task(s.TASK_ID, s.EMPLOYEE_ID).node(s.EMPLOYEE_ID).raw == raw_text(s.EMPLOYEE)


# ---------- stored twice, and refused ----------


def test_store_resource_a_second_time_leaves_every_row_of_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).store_resource(s.RESOURCE)
    once = s.rows(graph_path)

    _builder(store, s.OTHER_TASK_ID).store_resource(s.RESOURCE)

    assert s.rows(graph_path) == once


def test_store_resource_returns_what_it_stored(store: SqliteGraphStore) -> None:
    # The resource, one former name and two owners.
    assert _builder(store).store_resource(s.RESOURCE) == Loaded(own_nodes=0, reference_nodes=4)


NOT_A_RESOURCE = {
    "no owner history": {key: value for key, value in s.RESOURCE.items() if key != "owner_history"},
    "an owner period with no date": {
        **s.RESOURCE,
        "owner_history": [{"owner_id": "E-D902", "queue": "Analytics Access", "effective": "soon"}],
    },
    "an owner period with no queue": {
        **s.RESOURCE,
        "owner_history": [{"owner_id": "E-D902", "queue": "", "effective": "2025-06-01"}],
    },
}


@pytest.mark.parametrize("record", NOT_A_RESOURCE.values(), ids=list(NOT_A_RESOURCE))
def test_store_resource_given_a_record_its_shape_refuses_raises_record_refused_and_stores_nothing(
    store: SqliteGraphStore, graph_path: Path, record: s.Json
) -> None:
    with pytest.raises(RecordRefused) as refused:
        _builder(store).store_resource(record)

    assert (refused.value.route, refused.value.shape) == ("/v1/resources", "Resource")
    assert s.rows(graph_path) == ([], [])


# ---------- who stores a resource: the reference scope, not the task's (D-42) ----------

ANOTHER_RESOURCE: s.Json = {
    **s.RESOURCE,
    "resource_id": "RES-X09",
    "name": "Harbour Wiki",
    "aliases": ["Old wiki"],
}


def _answers(store: SqliteGraphStore, task_id: str) -> list[Rows]:
    handle = store.task(task_id, EMPLOYEE)
    return [
        in_order([row.model_dump(mode="json") for row in handle.query(case[0])]) for case in CASES.values()
    ]


def test_store_resource_by_one_task_changes_no_answer_of_another_task_to_any_named_query(
    store: SqliteGraphStore,
) -> None:
    load(store, GRAPH_A_AND_B)
    before = _answers(store, A)

    GraphBuilder(s.ScriptedReader({}), store, B, EMPLOYEE).store_resource(ANOTHER_RESOURCE)

    assert _answers(store, A) == before


def test_store_resource_by_one_task_gives_another_task_the_same_owner_the_service_would(
    store: SqliteGraphStore,
) -> None:
    GraphBuilder(s.ScriptedReader({}), store, B, EMPLOYEE).store_resource(ANOTHER_RESOURCE)
    question = OwnerQueue(resource_id="RES-X09", request_date=date(2026, 7, 21))

    rows = store.task(A, EMPLOYEE).query(question)

    assert list(rows) == [OwnerRow(queue="Analytics Access", owner_id="E-D903")]


def test_owner_queue_of_a_resource_put_in_a_tasks_own_scope_finds_no_owner(store: SqliteGraphStore) -> None:
    # Why a specialist's handle cannot store a resource: Q4 reads owners in the reference scope only.
    handle = store.task(A, EMPLOYEE)
    handle.put_node(Node(id="RES-X09", type="Resource", props={}))
    owned = Edge(
        src="RES-X09",
        type="OWNED_BY",
        dst="E-D903",
        valid_from=date(2025, 6, 1),
        props={"queue": "Analytics Access"},
    )
    handle.put_edge(owned)

    rows = handle.query(OwnerQueue(resource_id="RES-X09", request_date=date(2026, 7, 21)))

    assert list(rows) == []
