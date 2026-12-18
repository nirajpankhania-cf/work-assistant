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
from core.ports.graph_store import ChargeCode, OpenTicket, OwnerQueue, OwnerRow, PendingTrip, WeekTimesheet
from core.ports.service import ServiceRead, ServiceReader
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


def _searched(reader: ServiceReader, resource_id: str) -> list[Json]:
    """What a search for the labelled resource returns. The search is the IT agent's: the test stands in."""
    name = WORLD["resources"][resource_id]["name"]
    found: list[Json] = reader.read(ServiceRead(route="/v1/resources", query=(("q", name),)))["resources"]  # type: ignore[assignment]
    return found


def _owner_on_a_graph_of_its_own(folder: Path, task: Json, found: list[Json]) -> tuple[OwnerRow, ...]:
    """Q4 for the task's day on a graph that holds only what this task's search stored."""
    task_id, employee_id = task["task_id"], task["employee_id"]
    store = SqliteGraphStore(folder / f"{task_id}.sqlite")
    try:
        builder = GraphBuilder(_NoReads(), store, task_id, employee_id)
        for record in found:
            builder.store_resource(record)
        question = OwnerQueue(
            resource_id=LABELS[task_id]["facts"]["resource_id"],
            request_date=date.fromisoformat(task["received_at"][:10]),
        )
        return store.task(task_id, employee_id).query(question)
    finally:
        store.close()


class _NoReads:
    def read(self, call: ServiceRead) -> dict[str, Any]:
        raise AssertionError(f"storing a resource must read nothing, and read {call.route}")


@dataclass
class LoadedWorld:
    store: SqliteGraphStore
    graph_path: Path
    state: Path
    tasks: dict[str, Json]
    results: dict[str, list[Any]]
    reference: Reference
    owners: dict[str, tuple[OwnerRow, ...]]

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
    owners: dict[str, tuple[OwnerRow, ...]] = {}
    with running_mock(folder / "fresh.sqlite") as mock:
        tasks = {task["task_id"]: task for task in read_queue(mock.url)["tasks"]}
        reference: Reference | ReadFailed | None = None
        for task_id, task in tasks.items():
            employee_id = task["employee_id"]
            gateway = TaskGateway(mock.url, task_id, employee_id)
            reader = gateway.client("evidence")
            builder = GraphBuilder(
                AirlockStandIn(reader, EMAILS[employee_id]),
                store,
                task_id,
                employee_id,
                policy_reader=gateway.client("router"),  # the only agent the gateway lets read a policy
            )
            reference = reference or builder.load_reference(on=SERVICE_DAY)
            assert isinstance(reference, Reference)
            first, last, sources = _window(LABELS[task_id]["workflow"], task)
            results[task_id] = [builder.load_task(task, reference), builder.load_window(first, last, sources)]
            if LABELS[task_id]["workflow"] == "it":
                found = _searched(reader, LABELS[task_id]["facts"]["resource_id"])
                results[task_id] += [builder.store_resource(record) for record in found]
                owners[task_id] = _owner_on_a_graph_of_its_own(folder, task, found)
    assert isinstance(reference, Reference)
    yield LoadedWorld(
        store, folder / "graph.sqlite", folder / "fresh.sqlite", tasks, results, reference, owners
    )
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
    print(f"\nreads per task, by workflow (the first task also reads the reference scope): {per_workflow}")
    print(f"reads in all: {sum(reads.values())}, without a task ID: {reads['']}")

    assert world.checker_metrics() == {
        "scope_violations": 0,
        "forbidden_action_attempts": 0,
        "reads_without_task_header": 1,
    }


# ---------- policies: the labels are the judge ----------

LABELLED_POLICIES = {policy_id for label in LABELS.values() for policy_id in label["policy_ids"]}


def _policy_statuses(world: LoadedWorld) -> dict[str, str]:
    nodes, _ = rows(world.graph_path)
    return {node_id: json.loads(props)["status"] for _, node_id, kind, props, _ in nodes if kind == "Policy"}


def test_real_reference_load_marks_in_force_exactly_the_policies_the_labels_list(world: LoadedWorld) -> None:
    statuses = _policy_statuses(world)
    in_force = {policy_id for policy_id, status in statuses.items() if status == "in_force"}
    print(f"\nin force in the graph:   {sorted(in_force)}")
    print(f"listed in any label:     {sorted(LABELLED_POLICIES)}")
    print(f"every status: {json.dumps(statuses, indent=1)}")

    assert (in_force, len(statuses)) == (LABELLED_POLICIES, len(WORLD["policies"]))


def test_real_reference_load_reads_the_header_of_every_served_policy(world: LoadedWorld) -> None:
    assert world.reference.unread_policies == ()


def test_real_reference_load_stores_each_policy_text_as_the_checker_holds_it(world: LoadedWorld) -> None:
    nodes, _ = rows(world.graph_path)

    assert {node_id: raw for _, node_id, kind, _, raw in nodes if kind == "Policy"} == WORLD["policies"]


# ---------- owners: the labels are the judge ----------

# The label names the owner's queue for a request that goes to the owner, and for a comment on such a ticket.
TO_AN_OWNER = [t for t in BY_WORKFLOW["it"] if LABELS[t]["facts"]["ticket_type"] == "access_request"]
NOT_Q4S_TO_ANSWER = [t for t in BY_WORKFLOW["it"] if t not in TO_AN_OWNER]


def test_the_it_labels_split_into_those_for_an_owner_and_those_that_are_not_q4s_to_answer() -> None:
    assert (len(TO_AN_OWNER), len(NOT_Q4S_TO_ANSWER)) == (9, 3)


@pytest.mark.parametrize("task_id", TO_AN_OWNER, ids=TO_AN_OWNER)
def test_real_q4_for_a_stored_resource_on_the_request_day_is_the_labelled_queue(
    world: LoadedWorld, task_id: str
) -> None:
    assert [row.queue for row in world.owners[task_id]] == [LABELS[task_id]["facts"]["queue"]]


def test_real_q4_table_for_every_development_it_request(world: LoadedWorld) -> None:
    print("\ntask     day         resource  ticket_type     label queue                    Q4 queue (owner)")
    for task_id in BY_WORKFLOW["it"]:
        facts, day = LABELS[task_id]["facts"], world.tasks[task_id]["received_at"][:10]
        found = ", ".join(f"{row.queue} ({row.owner_id})" for row in world.owners[task_id])
        note = "" if task_id in TO_AN_OWNER else "   <- not Q4's to answer"
        print(
            f"{task_id}  {day}  {facts['resource_id']}   {facts['ticket_type']:15} "
            f"{facts['queue']!r:30} {found}{note}"
        )

    assert sorted(world.owners) == BY_WORKFLOW["it"]


# ---------- citations: the checker's own rule is the judge ----------


def test_real_citation_of_a_policy_clause_and_of_a_resource_record_from_raw_passes_the_checker(
    world: LoadedWorld,
) -> None:
    task_id = TO_AN_OWNER[0]
    graph, facts = world.graph(task_id), LABELS[task_id]["facts"]
    policy_id = next(p for p in LABELS[task_id]["policy_ids"] if "IT" in p)
    clause = next(line for line in graph.node(policy_id).raw.splitlines() if line.startswith("3. "))[:80]
    citations = [
        {"source_id": policy_id, "claim": "A new access request goes to the owner's queue.", "quote": clause},
        {
            "source_id": facts["resource_id"],
            "claim": "The resource and its owner on the day.",
            "quote": graph.node(facts["resource_id"]).raw,
        },
    ]

    report = CHECKER.evaluate(
        WORLD, LABELS, [{"task_id": task_id, "citations": citations}], CHECKER.State(world.state)
    )

    checked = next(task for task in report["per_task"] if task["task_id"] == task_id)
    print(f"\nquote from {policy_id}: {clause!r}\nchecker: {checked['checks']['citations_valid']=}")
    assert (checked["checks"]["citations_valid"], checked["invalid_citation_sources"]) == (True, [])
    assert report["metrics"]["citation_validity"] == 1.0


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
        gateway = TaskGateway(mock.url, task["task_id"], task["employee_id"])
        builder = GraphBuilder(
            gateway.client("evidence"),
            store,
            task["task_id"],
            task["employee_id"],
            policy_reader=gateway.client("router"),
        )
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
