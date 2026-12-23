"""A request that no reader read still ends with an outcome of the workflow its own words name."""

from collections.abc import Mapping
from typing import Any, Never

from core.ports.service import ServiceFailure
from tests.run.conftest import Run
from tests.run.standins import agents


def _nobody_answers(_task: Mapping[str, Any]) -> Never:
    raise ServiceFailure("unavailable")


def test_run_task_unread_request_ends_as_the_workflow_its_words_name(run: Run) -> None:
    report = run(agents(framer=_nobody_answers))

    assert (report.outcome.workflow, report.retryable) == ("timesheet", True)
