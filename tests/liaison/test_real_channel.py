"""The gateway's channel passes the contract of every EmployeeChannel, on the live mock.

One labelled development task per write kind. Each test has its own mock on a fresh state file, because
the service's caps are counted there.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core.contracts import About
from core.gateway.client import TaskGateway
from core.ports.service import ServiceRead
from tests.contracts.support import WORLD
from tests.guards.service import runtime
from tests.joined.cases import CASES, Case, changed
from tests.joined.mock import serving
from tests.joined.wiring import read_first
from tests.liaison.channel_contract import ChannelCase, EmployeeChannelContract

pytestmark = pytest.mark.slow


def _subject(gateway: TaskGateway, case: Case) -> About:
    """A calendar entry the task's employee has an answer about, read from the calendar first so the
    gateway lets it be named. The task itself when the development data plants no such entry."""
    events = sorted(key for key in WORLD["sim"][case.task_id]["answers"] if key.startswith("event:"))
    if not events:
        return About(type="task", id=case.task_id)
    event_id = events[0].removeprefix("event:")
    day = WORLD["events"][event_id]["day"]
    gateway.client("evidence").read(
        ServiceRead(route="/v1/employees/{id}/calendar", query=(("from", day), ("to", day)))
    )
    return About(type="event", id=event_id)


class TestRealChannel(EmployeeChannelContract):
    @pytest.fixture(params=list(CASES.values()), ids=list(CASES))
    def case(self, request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ChannelCase]:
        labelled: Case = request.param
        with serving(tmp_path / "mock.sqlite") as mock:
            gateway = TaskGateway(mock.url, labelled.task_id, labelled.employee_id)
            read_first(gateway, labelled.draft)
            yield ChannelCase(
                channel=gateway.channel(),
                about=_subject(gateway, labelled),
                agreed=labelled.draft,
                not_agreed=changed(labelled.draft),
                question_cap=runtime.MAX_QUESTIONS,
                confirmation_cap=runtime.MAX_CONFIRMATIONS,
            )
