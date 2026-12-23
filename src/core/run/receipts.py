"""The last read of every receipt, just before the file is written (ARCHITECTURE.md §6.1).

An approver can move a record after the assistant sent it, and the file must show what the system shows.
"""

from collections.abc import Callable, Mapping, Sequence

from core.contracts import Outcome, Workflow
from core.gateway.client import TaskGateway
from core.ports.service import GetRoute, ServiceFailure, ServiceRead
from core.report.outcome import read_state
from core.run.queue import Received

_LISTS: Mapping[Workflow, GetRoute] = {
    "timesheet": "/v1/timesheets",
    "travel": "/v1/travel/requests",
    "it": "/v1/it/tickets",
}
Connect = Callable[[str, str], TaskGateway]  # a gateway for one request: its task ID and its employee ID


def fresh_states(
    outcomes: Sequence[Outcome], tasks: Sequence[Received], connect: Connect
) -> Sequence[Outcome]:
    """The same outcomes, each with a receipt showing the state its record has now."""
    employees = {task["task_id"]: str(task.get("employee_id")) for task in tasks}
    last = list(outcomes)
    for place, outcome in enumerate(outcomes):
        if outcome.receipt_ref:
            try:
                last[place] = _fresh(outcome, connect(outcome.task_id, employees[outcome.task_id]))
            except ServiceFailure as failed:
                if failed.kind in ("unavailable", "timeout"):
                    break  # the service has gone. The other states stay as they were read.
    return last


def _fresh(outcome: Outcome, gateway: TaskGateway) -> Outcome:
    # The gateway gives a record by its ID only after the employee's own list has shown it (§5.2).
    gateway.client("evidence").read(ServiceRead(route=_LISTS[outcome.workflow]))
    state = read_state(gateway.client("reporter"), outcome.workflow, outcome.receipt_ref)
    return outcome.model_copy(update={"workflow_state": state}) if state else outcome
