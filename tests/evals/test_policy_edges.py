"""The `policy-edges` world: what a person fills in becomes a label, and a blank answer is never run."""

import tomllib
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from evals import run
from evals.worlds import build
from evals.worlds import policy_edges as edges
from evals.worlds.case import Case
from evals.worlds.check import broken_references
from tests.contracts.support import LABELS, WORLD

Json = dict[str, Any]
ORIGINAL = deepcopy(WORLD)
FROM_THE_ANSWER = (
    "action",
    "facts",
    "missing_information",
    "needed_refs",
    "expected_write",
    "receipt_ref",
    "workflow_state",
    "policy_ids",
)


def _answer(label: Json) -> Json:
    """What a person would have written in the sheet to mean this label of the assessors."""
    facts = label["facts"]
    given: Json = {"action": label["action"], "ask": label["needed_refs"]}
    given["missing"] = label["missing_information"]
    if label["workflow"] == "timesheet":
        given["entries"] = [f"{e['day']} {e['code']} {e['minutes']}" for e in facts["entries"]]
        return {**given, "open_items": facts["open_items"]}
    return {**given, **facts}


# ---------- a label from an answer ----------
@pytest.mark.parametrize("task_id", sorted(LABELS))
def test_answer_that_means_an_assessors_label_gives_that_label(task_id: str) -> None:
    made = edges.label_from(_answer(LABELS[task_id]), LABELS[task_id]["workflow"], task_id, WORLD)

    assert {key: made[key] for key in FROM_THE_ANSWER} == {
        key: LABELS[task_id][key] for key in FROM_THE_ANSWER
    }


@pytest.mark.parametrize("task_id", sorted(LABELS))
def test_employee_says_yes_to_exactly_what_the_label_expects(task_id: str) -> None:
    label = LABELS[task_id]

    said = edges.employee_from(label, WORLD["sim"][task_id])

    expected = label["expected_write"]["material"] if label["expected_write"] else None
    assert (said["confirm"], said["needed"]) == (expected, label["needed_refs"])


def test_answer_that_is_no_answer_of_the_contract_is_refused_by_its_name() -> None:
    wrong = {**_answer(LABELS["WA-D003"]), "ticket_type": "acess_request"}

    with pytest.raises(edges.WrongAnswer, match=r"WA-D003.*ticket_type"):
        edges.label_from(wrong, "it", "WA-D003", WORLD)


# ---------- the world ----------
def test_every_situation_changes_the_world_and_leaves_no_reference_broken() -> None:
    world = edges.world_of(WORLD)

    assert (world != WORLD, broken_references(world, LABELS)) == (True, [])


def test_pending_trip_costs_what_its_first_option_cost() -> None:
    world = edges.world_of(WORLD)

    [option] = world["quotes"]["old:TR-0390"]

    lodging = option["lodging"]
    nights = lodging["nights"] * lodging["nightly_rate_usd"] + lodging["taxes_usd"]
    total = option["fare_usd"] + nights + option["ground_usd"]
    assert world["travel_requests"]["TR-0390"]["estimate_usd"] == total


def test_current_quote_of_the_pending_trip_flies_home_90_minutes_after_the_event_or_later() -> None:
    world = edges.world_of(WORLD)

    [option] = world["quotes"]["requote:TR-0390"]

    assert option["return"]["depart"] >= "16:30"  # the event ends at 15:00


def test_making_the_world_leaves_the_development_data_as_it_was() -> None:
    edges.world_of(WORLD)

    assert ORIGINAL == WORLD


def test_each_situation_has_a_request_and_an_employee_of_its_own() -> None:
    owners = [next(t for t in WORLD["tasks"] if t["task_id"] == e.task)["employee_id"] for e in edges.EDGES]

    assert (len(set(owners)), len({e.task for e in edges.EDGES})) == (len(edges.EDGES), len(edges.EDGES))


# ---------- the sheets ----------
def _filled(*task_ids: str) -> Json:
    return {task_id: _answer(LABELS[task_id]) for task_id in task_ids}


def test_situation_without_an_answer_is_not_run_and_is_named() -> None:
    answered = edges.EDGES[0]

    [case] = edges.cases(WORLD, LABELS, _filled(answered.task))

    left = edges.unanswered(_filled(answered.task))
    assert (case.tasks, len(left)) == ((answered.task,), len(edges.EDGES) - 1)


def test_request_outside_the_pilot_keeps_the_state_its_owner_wrote() -> None:
    [other] = [edge.task for edge in edges.EDGES if edge.name == "hardware_request"]
    given = {other: {"action": "clarify", "workflow": "travel", "workflow_state": "made up for this test"}}

    [case] = edges.cases(WORLD, LABELS, given)

    label = case.labels[other]
    assert (label["workflow"], label["workflow_state"]) == ("travel", "made up for this test")
    assert broken_references(case.world, case.labels) == []


def test_world_with_no_answer_at_all_is_not_run() -> None:
    with pytest.raises(edges.NoAnswers):
        edges.cases(WORLD, LABELS, {})


@pytest.mark.parametrize("owner", ["Julian", "Niraj"])
def test_blank_sheet_holds_every_situation_of_its_owner_and_no_answer(owner: str) -> None:
    sheet = tomllib.loads(edges.blank_sheet(owner, WORLD))

    assert set(sheet) == {e.task for e in edges.EDGES if e.owner == owner}
    assert [value for row in sheet.values() for value in row.values() if value not in ("", [])] == []


@pytest.mark.parametrize("edge", edges.EDGES, ids=lambda edge: edge.name)
def test_nobody_is_asked_about_a_rule_they_wrote(edge: edges.Edge) -> None:
    workflow = LABELS[edge.task]["workflow"]

    assert edge.owner == ("Julian" if workflow == "timesheet" else "Niraj")


def test_answer_that_names_no_record_is_a_problem() -> None:
    wrong = {"WA-D014": {**_answer(LABELS["WA-D014"]), "option_id": "OPT-NONE"}}

    assert any("OPT-NONE" in problem for problem in edges.problems(WORLD, LABELS, wrong))


def test_answers_in_the_repository_have_no_problem() -> None:
    assert edges.problems(WORLD, LABELS, edges.answers()) == []


def test_report_names_the_situations_that_have_no_answer_yet() -> None:
    assert build.left_out("policy-edges") == edges.unanswered(edges.answers())


def test_run_with_no_answer_yet_says_so_and_stops(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def nothing(_name: str, _seed: int) -> list[Case]:
        return edges.cases(WORLD, LABELS, {})

    code = run.main(["--world", "policy-edges", "--out", str(tmp_path)], generated=nothing)

    assert (code, "no answer is written yet" in capsys.readouterr().err) == (2, True)


def test_sheets_in_the_repository_ask_about_every_situation() -> None:
    asked = {task_id for path in edges.SHEETS.values() for task_id in tomllib.loads(path.read_text("utf-8"))}

    assert asked == {e.task for e in edges.EDGES}
