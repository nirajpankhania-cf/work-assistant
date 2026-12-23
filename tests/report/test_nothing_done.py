import pytest

from core.contracts import Workflow
from core.report.outcome import nothing_done


@pytest.mark.parametrize("workflow", ["timesheet", "travel", "it"])
def test_nothing_done_is_a_clarify_with_no_receipt(workflow: Workflow) -> None:
    outcome = nothing_done("T-1", workflow)

    assert (
        outcome.task_id,
        outcome.workflow,
        outcome.action,
        outcome.receipt_ref,
        outcome.workflow_state,
    ) == (
        "T-1",
        workflow,
        "clarify",
        "",
        "draft",
    )
