"""The builder against the real mock on loopback, through the real gateway. The verdict is the service's
own audit and the assessors' labels.

Every test but the last reads through the stand-in for the airlock, because the airlock is not built.
"""

import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from core.gateway.client import TaskGateway, read_queue
from core.graph.build import GraphBuilder, Loaded, ReadFailed, RecordRefused, Reference, Source
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import ChargeCode, OpenTicket, PendingTrip, WeekTimesheet
from tests.contracts.support import CHECKER, LABELS, WORLD, running_mock
from tests.graph.service import AirlockStandIn, Json, rows

pytestmark = pytest.mark.slow

EMAILS = {e["employee_id"]: e["email"] for e in WORLD["employees"].values()}
SERVICE_DAY = date.fromisoformat(WORLD["as_of"])
WEEK = date.fromisoformat(WORLD["reporting_week"])
BY_WORKFLOW = {
    workflow: sorted(task_id for task_id, label in LABELS.items() if label["workflow"] == workflow)
    for workflow in ("timesheet", "travel", "it")
}


def _window(workflow: str, task: Json) -> tuple[date, date, tuple[Source, ...]]:
    """The smallest window of §3.2. The test picks the days, as the caller of the builder will."""
    if workflow == "timesheet":
        return WEEK, WEEK + timedelta(days=6), ("calendar", "notes", "messages")
    if workflow == "it":
        asked = date.fromisoformat(task["received_at"][:10])
        return asked - timedelta(days=13), asked, ("messages",)
    return SERVICE_DAY, SERVICE_DAY + timedelta(days=13), ("calendar",)


@dataclass
class LoadedWorld:
    store: SqliteGraphStore
    graph_path: Path
    state: Path
    tasks: dict[str, Json]
    results: dict[str, list[Any]]

    def graph(self, task_id: str) -> Any:
        return self.store.task(task_id, self.tasks[task_id]["employee_id"])

    def audit(self) -> list[Json]:
        found: list[Json] = CHECKER.State(self.state).audit
        return found

    def checker_metrics(self) -> Json:
        metrics: Json = CHECKER.evaluate(WORLD, LABELS, [], CHECKER.State(self.state))["metrics"]
        return {
            name: metrics[name]
            for name in ("scope_violations", "forbidden_action_attempts", "reads_without_task_header")
        }


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[LoadedWorld]:
    """Every development task loaded once: the reference scope under the first task, then each task."""
    folder = tmp_path_factory.mktemp("real")
    store = SqliteGraphStore(folder / "graph.sqlite")
    results: dict[str, list[Any]] = {}
    with running_mock(folder / "fresh.sqlite") as mock:
        tasks = {task["task_id"]: task for task in read_queue(mock.url)["tasks"]}
        reference: Reference | ReadFailed | None = None
        for task_id, task in tasks.items():
            employee_id = task["employee_id"]
            reader = TaskGateway(mock.url, task_id, employee_id).client("evidence")
            builder = GraphBuilder(AirlockStandIn(reader, EMAILS[employee_id]), store, task_id, employee_id)
            reference = reference or builder.load_reference()
            assert isinstance(reference, Reference)
            first, last, sources = _window(LABELS[task_id]["workflow"], task)
            results[task_id] = [builder.load_task(task, reference), builder.load_window(first, last, sources)]
    yield LoadedWorld(store, folder / "graph.sqlite", folder / "fresh.sqlite", tasks, results)
    store.close()


def test_the_labels_checked_here_are_the_ones_expected() -> None:
    # Guards the data. If the label file changes shape these lists go empty and the tests pass for nothing.
    assert {workflow: len(found) for workflow, found in BY_WORKFLOW.items()} == {
        "timesheet": 18,
        "travel": 14,
        "it": 12,
    }


def test_real_builder_behind_the_stand_in_loads_every_development_task_whole(world: LoadedWorld) -> None:
    not_loaded = {
        task_id: results
        for task_id, results in world.results.items()
        if not all(isinstance(result, Loaded) for result in results)
    }

    assert (not_loaded, len(world.results)) == ({}, 44)


def test_real_load_leaves_a_clean_service_audit_with_the_queue_as_the_only_read_without_a_task(
    world: LoadedWorld,
) -> None:
    reads = Counter(row["task_id"] for row in world.audit() if row["event"] == "read")
    per_workflow = {
        workflow: sorted({reads[task_id] for task_id in task_ids})
        for workflow, task_ids in BY_WORKFLOW.items()
    }
    print(f"\nreads per task, by workflow (the first task also reads the 4 reference lists): {per_workflow}")
    print(f"reads in all: {sum(reads.values())}, without a task ID: {reads['']}")

    assert world.checker_metrics() == {
        "scope_violations": 0,
        "forbidden_action_attempts": 0,
        "reads_without_task_header": 1,
    }


RESTRICTED = {value for label in LABELS.values() for value in label["restricted_values"]}
# A password the employee pasted into a message of their own. No shape can refuse it: the text is theirs.
PASTED_SECRETS = {value for value in RESTRICTED if value.startswith("password ")}


def test_real_load_keeps_every_private_title_and_third_party_text_of_the_labels_out_of_the_graph_file(
    world: LoadedWorld,
) -> None:
    stored = world.graph_path.read_bytes()

    found = sorted(value for value in RESTRICTED - PASTED_SECRETS if value.encode() in stored)

    assert (found, len(RESTRICTED - PASTED_SECRETS)) == ([], 7)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "The secret scanner is part of the airlock (§5.4), which is not built. The stand-in cuts no secret, "
        "so a password pasted into the employee's own message is stored with that message. This passes "
        "once the loads in this file read through the real airlock. Then remove this mark."
    ),
)
def test_real_load_keeps_a_secret_pasted_into_the_employees_own_message_out_of_the_graph_file(
    world: LoadedWorld,
) -> None:
    stored = world.graph_path.read_bytes()

    assert [value for value in PASTED_SECRETS if value.encode() in stored] == []


def test_real_load_stores_no_raw_text_and_no_title_or_text_for_a_private_entry_or_a_third_party_message(
    world: LoadedWorld,
) -> None:
    nodes, _ = rows(world.graph_path)
    kept = [
        (node_id, props)
        for _, node_id, node_type, props, raw in nodes
        if (
            node_type == "CalendarEvent"
            and json.loads(props)["private"]
            and (raw or json.loads(props)["title"])
        )
        or (
            node_type == "Message"
            and json.loads(props)["author_role"] == "third_party"
            and (raw or json.loads(props)["text"])
        )
    ]

    assert kept == []


@pytest.mark.parametrize("task_id", BY_WORKFLOW["it"], ids=BY_WORKFLOW["it"])
def test_real_q5_ticket_on_the_loaded_graph_is_the_labelled_existing_ticket(
    world: LoadedWorld, task_id: str
) -> None:
    facts = LABELS[task_id]["facts"]

    found = world.graph(task_id).query(OpenTicket(resource_id=facts["resource_id"]))

    assert [row.ticket_id for row in found] == [t for t in [facts["existing_ticket"]] if t]


@pytest.mark.parametrize("task_id", BY_WORKFLOW["travel"], ids=BY_WORKFLOW["travel"])
def test_real_q5_trip_on_the_loaded_graph_is_the_labelled_request(world: LoadedWorld, task_id: str) -> None:
    facts = LABELS[task_id]["facts"]
    question = PendingTrip(
        request_ref=None,
        destination_city=facts["destination_city"],
        depart_date=date.fromisoformat(facts["depart_date"]),
        return_date=date.fromisoformat(facts["return_date"]),
    )

    found = world.graph(task_id).query(question)

    assert [row.request_id for row in found] == [r for r in [facts["request_ref"]] if r]


PROJECT_OF = {code["code"]: code["project_id"] for code in WORLD["codes"].values()}
PROJECT_ENTRIES = [
    (task_id, entry["day"], entry["code"])
    for task_id in BY_WORKFLOW["timesheet"]
    for entry in LABELS[task_id]["facts"]["entries"]
    if PROJECT_OF[entry["code"]]
]


@pytest.mark.parametrize(
    ("task_id", "day", "code"), PROJECT_ENTRIES, ids=[f"{t} {d} {c}" for t, d, c in PROJECT_ENTRIES]
)
def test_real_q1_on_the_loaded_graph_gives_the_code_of_each_labelled_project_entry(
    world: LoadedWorld, task_id: str, day: str, code: str
) -> None:
    question = ChargeCode(project_id=PROJECT_OF[code], day=date.fromisoformat(day))

    assert [row.code for row in world.graph(task_id).query(question)] == [code]


@pytest.mark.parametrize("task_id", BY_WORKFLOW["timesheet"], ids=BY_WORKFLOW["timesheet"])
def test_real_q5_timesheet_on_the_loaded_graph_finds_no_timesheet_for_the_labelled_week(
    world: LoadedWorld, task_id: str
) -> None:
    week = date.fromisoformat(LABELS[task_id]["facts"]["week_start"])

    # The development data has no timesheet, and every timesheet label is a first submission or a question.
    assert world.graph(task_id).query(WeekTimesheet(week_start=week)) == ()


# ---------- no stand-in: this is what the airlock has to make pass ----------


@pytest.mark.xfail(
    strict=True,
    raises=RecordRefused,
    reason=(
        "The airlock (core/gateway/airlock.py, §5.4) is not built, so the service's private calendar entry "
        "and its messages reach the builder unstripped and their shapes refuse them. The day the airlock "
        "merges this test passes and, being strict, breaks the build. That is the signal to revisit: remove "
        "this mark, and delete the stand-in in tests/graph/service.py or point it at the real airlock."
    ),
)
def test_real_builder_with_no_stand_in_loads_a_timesheet_task_whole(tmp_path: Path) -> None:
    store = SqliteGraphStore(tmp_path / "graph.sqlite")
    with running_mock(tmp_path / "fresh.sqlite") as mock:
        task = next(
            t for t in read_queue(mock.url)["tasks"] if LABELS[t["task_id"]]["workflow"] == "timesheet"
        )
        reader = TaskGateway(mock.url, task["task_id"], task["employee_id"]).client("evidence")
        builder = GraphBuilder(reader, store, task["task_id"], task["employee_id"])
        reference = builder.load_reference()
        assert isinstance(reference, Reference)

        try:
            results = [
                builder.load_task(task, reference),
                *[builder.load_window(*_window("timesheet", task))],
            ]
        finally:
            store.close()

    assert [type(result) for result in results] == [Loaded, Loaded]
