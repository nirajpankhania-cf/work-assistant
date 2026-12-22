"""The Travel plug-in through `run_task` on the live mock, scored by the assessors' checker.

The Router's reading of the request and the reading of the preferences (M5) are stand-ins, in real.py.
"""

from pathlib import Path

import pytest

from tests.contracts.support import LABELS, WORLD
from tests.workflows.travel.real import (
    KIND,
    TASKS,
    Json,
    Ran,
    changed_world,
    one,
    renamed,
)

pytestmark = pytest.mark.slow
IDS = [f"{task_id}-{kind}" for task_id, kind in KIND.items()]
WORLDS: dict[str, tuple[Json, Json]] = {
    "development": (WORLD, LABELS),
    "renamed": (renamed(WORLD), renamed(LABELS)),
}
NEW, CHANGE = one("tr_refpref"), one("tr_amend_compliant")


def _quotes_key(task_id: str) -> str:
    facts, employee_id = LABELS[task_id]["facts"], TASKS[task_id]["employee_id"]
    home = WORLD["employees"][employee_id]["home_office"]
    trip = (facts["destination_city"], facts["depart_date"], facts["return_date"])
    return "|".join((employee_id, home, *trip))


def _event_of(world: Json, task_id: str) -> Json:
    cited = (source for group in LABELS[task_id]["evidence_groups"] for source in group)
    event: Json = world["events"][next(each for each in cited if each.startswith("EV-"))]
    return event


# ---------- the first trip ----------
def test_real_new_trip_within_the_limit_is_confirmed_and_submitted_once(tmp_path: Path) -> None:
    task_id = [each for each, kind in KIND.items() if kind == "tr_cheapest"][-1]
    world = changed_world()
    world["faults"]["quotes_unavailable"] = {}

    ran = Ran(tmp_path, task_id, world=world)

    assert ran.outcome.action == "submit"
    assert [write["material"] for write in ran.mock.writes()] == [
        LABELS[task_id]["expected_write"]["material"]
    ]
