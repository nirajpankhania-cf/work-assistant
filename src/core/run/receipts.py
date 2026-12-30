"""The last read of every receipt, just before the file is written (ARCHITECTURE.md §6.1).

An approver can move a record after the assistant sent it, and the file must show what the system shows.
"""

from collections.abc import Callable, Mapping, Sequence

from core.contracts import Outcome, Workflow
from core.gateway.client import TaskGateway
from core.ports.service import GetRoute, ServiceFailure, ServiceRead
from core.report.message import moved_on
from core.report.outcome import CUT_SECRET_NOTICE, read_state, with_notice
from core.run.queue import Received
from core.run.start import Patient

_LISTS: Mapping[Workflow, GetRoute] = {
    "timesheet": "/v1/timesheets",
    "travel": "/v1/travel/requests",
    "it": "/v1/it/tickets",
}
Connect = Callable[[str, str], TaskGateway]  # a gateway for one request: its task ID and its employee ID


def fresh_states(
    outcomes: Sequence[Outcome],
    tasks: Sequence[Received],
    connect: Connect,
    wait: Callable[[float], None],
) -> tuple[Sequence[Outcome], bool]:
    """The same outcomes, each with a receipt showing the state its record has now. False: not every receipt
    could be read again, so some states may be old."""
    employees = {task["task_id"]: str(task.get("employee_id")) for task in tasks}
    last, all_read = list(outcomes), True
    for place, outcome in enumerate(outcomes):
        if outcome.receipt_ref:
            try:
                state = _state_now(outcome, connect(outcome.task_id, employees[outcome.task_id]), wait)
                if state is None:
                    all_read = False
                elif state != outcome.workflow_state:  # the message told the old state
                    was_told = outcome.employee_message.endswith(CUT_SECRET_NOTICE)
                    told = with_notice(moved_on(outcome.receipt_ref, state), is_secret_cut=was_told)
                    last[place] = outcome.model_copy(
                        update={"workflow_state": state, "employee_message": told}
                    )
            except ServiceFailure as failed:
                all_read = False
                if failed.kind in ("unavailable", "timeout"):
                    break  # the service has gone. The other states stay as they were read.
    return last, all_read


def _state_now(outcome: Outcome, gateway: TaskGateway, wait: Callable[[float], None]) -> str | None:
    # The gateway gives a record by its ID only after the employee's own list has shown it (§5.2).
    Patient(gateway.client("evidence"), wait).read(ServiceRead(route=_LISTS[outcome.workflow]))
    return read_state(Patient(gateway.client("reporter"), wait), outcome.workflow, outcome.receipt_ref)
