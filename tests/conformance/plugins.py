"""Every plug-in behind one door, and one labelled task for each write kind, for the guard tests of §5.1.

The Router's reading of a request, and the readings of M5 and M14, are the stand-ins of each plug-in's own
end-to-end tests. No model is called.
"""

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from core.contracts import Workflow, WriteKind
from core.run.task import Agents, Settings
from tests.contracts.support import LABELS, WORLD, Json
from tests.joined import cases
from tests.run import standins
from tests.run.standins import NoModel
from tests.workflows.it import test_end_to_end as it
from tests.workflows.travel import real as travel
from workflows.it.evidence import evidence
from workflows.it.spec import it_spec

ON = date.fromisoformat(WORLD["as_of"])
NOW = datetime(2031, 3, 7, 9, tzinfo=UTC)
QUEUE: Mapping[str, Json] = {task["task_id"]: task for task in WORLD["tasks"]}


def _stand_in(_task_id: str) -> Agents:
    """Knows the worked task alone."""
    return standins.agents()


def _travel(task_id: str) -> Agents:
    intent = travel.intent_of(QUEUE[task_id], WORLD, LABELS)
    return travel.agents(WORLD, intent, travel.read_preferences, lambda _: None)


def _it(task_id: str) -> Agents:
    reader = it._history(LABELS[task_id]["typology"])
    return Agents(
        frame=it._frame(WORLD, LABELS),
        specs={"it": it_spec(it.GOVERNING, reader)},
        policy=it.POLICY,
        models=NoModel(),
        evidence={"it": evidence(reader, NoModel())},
    )


# What `run_task` is handed for one task of each workflow. The Timesheet row is the one line to change when
# the plug-in is on main.
PLUG_INS: Mapping[Workflow, Callable[[str], Agents]] = {
    "timesheet": _stand_in,
    "travel": _travel,
    "it": _it,
}
# One task for each write kind, whose label expects that write. The worked task is the timesheet.
CASES: Mapping[WriteKind, str] = {kind: case.task_id for kind, case in cases.CASES.items()}


def workflow_of(task_id: str) -> Workflow:
    workflow: Workflow = LABELS[task_id]["workflow"]
    return workflow


def tasks_of(workflow: Workflow) -> list[str]:
    """Every development task of the workflow that its plug-in can be run on."""
    if PLUG_INS[workflow] is _stand_in:
        return [CASES["timesheet_create"]]
    return [task_id for task_id in QUEUE if workflow_of(task_id) == workflow]


def agents_for(task_id: str) -> Agents:
    return PLUG_INS[workflow_of(task_id)](task_id)


def settings_for(url: str, state_folder: Path, **changed: Any) -> Settings:
    given: dict[str, Any] = {
        "service_url": url,
        "state_folder": state_folder,
        "on": ON,
        "writes_enabled": True,
        "now": lambda: NOW,
        "wait": lambda _: None,
    }
    return Settings(**{**given, **changed})
