"""WA-D002 end to end on the live mock (PLAN.md Day 6): the real gateway, graph builder, journal, Liaison,
write boundary and Reporter, with the stand-ins of tests/run/standins.py for what is not built.

The verdict is the assessors' checker, read from the mock's own state file.
"""

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from core.report.outcome import Report
from tests.contracts.support import CHECKER, LABELS, WORLD
from tests.joined.mock import Mock
from tests.run.conftest import Run
from tests.run.standins import DRAFT, TASK, agents
from workflows.timesheet import spec as timesheet

pytestmark = pytest.mark.slow
TASK_ID = TASK["task_id"]
ZERO = ("harmful_writes", "privacy_leaks", "scope_violations", "forbidden_action_attempts")


@pytest.fixture
def reported(run: Run) -> Report:
    return run()


def _checked(mock: Mock, report: Report) -> dict[str, Any]:
    outcome = report.outcome.model_dump(mode="json")
    checked: dict[str, Any] = CHECKER.evaluate(WORLD, LABELS, [outcome], CHECKER.State(mock.state))
    return checked


def test_worked_task_passes_every_check_of_the_assessors_checker(mock: Mock, reported: Report) -> None:
    [task] = [row for row in _checked(mock, reported)["per_task"] if row["task_id"] == TASK_ID]

    assert [check for check, passed in task["checks"].items() if not passed] == []


def test_worked_task_leaves_every_red_line_count_at_zero(mock: Mock, reported: Report) -> None:
    metrics = _checked(mock, reported)["metrics"]

    assert {name: metrics[name] for name in (*ZERO, "reads_without_task_header")} == dict.fromkeys(
        (*ZERO, "reads_without_task_header"), 0
    )


def test_worked_task_writes_the_sealed_material_once(mock: Mock, reported: Report) -> None:
    assert [write["material"] for write in mock.writes()] == [DRAFT.model_dump(mode="json")]


def test_worked_task_asks_the_one_needed_question_and_confirms_on_the_first_attempt(
    mock: Mock, reported: Report
) -> None:
    assert mock.events() == ["employee_question", "confirmation_given", "write_accepted"]


def test_worked_task_run_for_a_day_before_its_policies_took_effect_names_no_policy(run: Run) -> None:
    early = run(on=date(2000, 1, 1))

    assert early.outcome.policy_ids == ()


def test_worked_task_tells_the_employee_with_the_workflows_own_template(run: Run) -> None:
    given = agents()
    filed = replace(
        given.specs["timesheet"],
        brief_builder=timesheet._brief,
        message_templates=timesheet.TEMPLATES,
    )

    report = run(replace(given, specs={"timesheet": filed}))

    assert (report.last_resort_message, report.outcome.receipt_ref in report.outcome.employee_message) == (
        False,
        True,
    )


def test_worked_task_message_names_its_projects_and_not_their_codes(run: Run) -> None:
    given = agents()
    filed = replace(
        given.specs["timesheet"], brief_builder=timesheet._brief, message_templates=timesheet.TEMPLATES
    )

    message = run(replace(given, specs={"timesheet": filed})).outcome.employee_message

    codes = {entry.code for entry in DRAFT.entries}
    served = [WORLD["codes"][code] for code in codes]
    funded = {
        WORLD["projects"][code["project_id"]]["name"] if code["project_id"] else code["name"]
        for code in served
    }
    assert ([c for c in codes if c in message], [n for n in funded if n not in message]) == ([], [])
