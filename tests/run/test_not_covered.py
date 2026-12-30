"""What a request that the pilot does not cover ends with: the policies that say so, and nothing else (D-76).

Fast: the service is a function in this process. Every policy here is invented.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.run.task import Settings, run_task
from tests.run.conftest import NOW
from tests.run.standins import ON, TASK, agents, frame

POLICIES = {
    "ZP-1": "# ZP-1 Records\nEffective 2026-01-01. Applies to every request.\n\n1. Keep a record of each.",
    "ZP-7": "# ZP-7 Holidays\nEffective 2026-01-01. Out of scope for this pilot.\n\nHolidays go by post.",
}
HOLIDAY = "I want to book a holiday."
Work = Callable[..., c.Outcome]


def _service(request: httpx.Request, broken: httpx.Response | None = None) -> httpx.Response:
    """Serves the policies. Every other list is empty. `broken` is the reply for the cities."""
    [*_, last] = request.url.path.split("/")
    if last in POLICIES:
        return httpx.Response(200, json={"policy_id": last, "text": POLICIES[last]})
    if last == "cities" and broken is not None:
        return broken
    rows = [{"policy_id": each} for each in POLICIES] if last == "policies" else []
    return httpx.Response(200, json={last: rows})


@pytest.fixture
def work(tmp_path: Path) -> Work:
    def work_it(
        why: str | None = "out_of_scope", said: str = HOLIDAY, broken: httpx.Response | None = None
    ) -> c.Outcome:
        def framer(task: Mapping[str, Any]) -> c.RequestFrame:
            return c.RequestFrame.model_validate({**frame(task).model_dump(), "unsupported": why})

        connect = partial(TaskGateway, transport=httpx.MockTransport(partial(_service, broken=broken)))
        settings = Settings(
            "http://service.test", tmp_path, ON, True, lambda: NOW, lambda _: None, connect=connect
        )
        given = replace(agents(framer=framer), served_policies=POLICIES)
        return run_task({**TASK, "utterance": said}, given, settings).outcome

    return work_it


def test_run_task_not_covered_cites_the_policy_that_rules_it_out_and_the_one_for_every_request(
    work: Work,
) -> None:
    assert [each.source_id for each in work().citations] == ["ZP-1", "ZP-7"]


def test_run_task_not_covered_lists_the_policy_that_rules_it_out(work: Work) -> None:
    assert work().policy_ids == ("ZP-1", "ZP-7")


@pytest.mark.parametrize("why", ["for_someone_else", "undo", "unclear"])
def test_run_task_not_covered_for_another_reason_names_no_policy(work: Work, why: str) -> None:
    assert work(why).policy_ids == ()


def test_run_task_not_covered_with_no_policy_certain_names_none(work: Work) -> None:
    assert work(said="Please book my parking space.").policy_ids == ()


def test_run_task_covered_is_never_given_the_policies_of_a_request_that_is_not(work: Work) -> None:
    outcome = work(None, "Please do my timesheet for the week before my holiday.")

    assert (outcome.policy_ids, outcome.citations) == ((), ())


BROKEN = {
    "down": httpx.Response(503, json={"error": "down"}),
    "a record of another shape": httpx.Response(200, json={"cities": [{"name": 7}]}),
}


@pytest.mark.parametrize("broken", BROKEN.values(), ids=BROKEN)
def test_run_task_not_covered_with_a_list_that_cannot_be_read_still_takes_no_action(
    work: Work, broken: httpx.Response
) -> None:
    outcome = work(broken=broken)

    assert (outcome.action, outcome.policy_ids) == ("no_action", ())
