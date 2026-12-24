"""The `faults` world: flags on the development data, and kills. No answer is changed."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from evals.worlds.case import Case
from evals.worlds.check import broken_references
from evals.worlds.faults import BUDGET, cases

ROOT = Path(__file__).resolve().parents[2]
WORLD: dict[str, Any] = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
LABELS: dict[str, Any] = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))
CASES = {case.name: case for case in cases(WORLD, LABELS, seed=1)}
FARES = {key for key in WORLD["quotes"] if ":" not in key}
NEW_TRIPS = {i for i, x in LABELS.items() if x["workflow"] == "travel" and not x["facts"]["request_ref"]}


def _kind(task_id: str) -> str:
    write = LABELS[task_id]["expected_write"]
    return f"{write['system']} {write['kind']}" if write else "none"


@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_cases_change_the_faults_and_nothing_else(case: Case) -> None:
    without = [{k: v for k, v in world.items() if k != "faults"} for world in (case.world, WORLD)]

    assert without[0] == without[1] and case.labels == LABELS


@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_cases_break_no_reference(case: Case) -> None:
    assert broken_references(case.world, case.labels) == []


def test_lost_replies_cover_every_kind_of_write() -> None:
    lost = CASES["lost-replies"].world["faults"]["lost_ack"]

    assert {_kind(task_id) for task_id in lost} == {
        "timesheet create", "travel create", "travel amend", "it create", "it comment",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("name", "failures"),
    [("fares-fail-1", 1), ("fares-fail-2", 2), ("fares-fail-5", BUDGET), ("fares-fail-6", BUDGET + 1)],
    ids=["one", "two", "the whole budget", "one more"],
)
def test_fare_outages_hit_every_fare(name: str, failures: int) -> None:
    assert CASES[name].world["faults"]["quotes_unavailable"] == dict.fromkeys(FARES, failures)


def test_a_fare_outage_past_the_budget_leaves_each_new_trip_to_a_person() -> None:
    assert set(CASES["fares-fail-6"].unsettled) == NEW_TRIPS


def test_a_fare_outage_within_the_budget_keeps_every_answer() -> None:
    assert [CASES[f"fares-fail-{n}"].unsettled for n in (1, 2, 5)] == [{}, {}, {}]


def test_budget_is_the_number_of_retries_of_the_travel_plug_in() -> None:
    source = (ROOT / "src/workflows/travel/quotes.py").read_text(encoding="utf-8")

    assert re.findall(r"^RETRIES = (\d+)$", source, re.MULTILINE) == [str(BUDGET)]


def test_kills_after_a_write_arrived_cover_every_kind_a_question_and_a_confirmation() -> None:
    case = CASES["killed-after"]
    routes = ("/v1/timesheets", "/v1/travel/requests", "/v1/travel/requests/TR-1/amendments",
              "/v1/it/tickets",
              "/v1/it/tickets/IT-1/comments", "/v1/employees/E-1/questions", "/v1/confirmations")  # fmt: skip

    hit = [sum(bool(re.fullmatch(kill.route, route)) for kill in case.kills) for route in routes]

    assert hit == [1] * len(routes) and all(kill.arrives for kill in case.kills)


def test_a_kill_before_a_write_arrived_leaves_that_request_to_a_person() -> None:
    case = CASES["killed-before"]

    kinds = sorted(_kind(task_id) for task_id in case.unsettled)
    assert (kinds, len(case.kills)) == (["it create", "timesheet create", "travel create"], 3)


@pytest.mark.parametrize("name", ["killed-after", "killed-before"])
def test_kills_come_in_the_order_the_queue_is_worked(name: str) -> None:
    # Each kill waits for its own call. One whose request was worked already would wait for ever.
    case = CASES[name]
    received = {task["task_id"]: task["received_at"] for task in WORLD["tasks"]}

    assert list(case.tasks) == sorted(case.tasks, key=lambda i: received[i])


def test_another_seed_kills_other_requests() -> None:
    other = {case.name: case for case in cases(WORLD, LABELS, seed=2)}

    assert other["killed-after"].tasks != CASES["killed-after"].tasks
