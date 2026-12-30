"""What a request that the pilot does not cover ends with: the policies that say so, and nothing else (D-74).

Fast: the service is a function in this process, and the reader is scripted. Every policy here is invented.
"""

import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.graph.sqlite_store import SqliteGraphStore
from core.journal import JOURNAL_FILE
from core.orchestration.state import TaskState
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelReply
from core.report.message import UNCLEAR_REQUEST
from core.run.deadline import Deadline
from core.run.task import GRAPH_FILE, Settings, run_task, task_run
from tests.run.conftest import NOW
from tests.run.standins import ON, TASK, agents, frame

POLICIES = {
    "ZP-1": "# ZP-1 Records\nEffective 2026-01-01. Applies to every request.\n\n1. Keep a record of each.",
    "ZP-7": "# ZP-7 Holidays\nEffective 2026-01-01. Out of scope for this pilot.\n\nHolidays go by post.",
    "ZP-8": "# ZP-8 Parking\nEffective 2026-01-01. Out of scope for this pilot.\n\nPermits are at the desk.",
}
ASKED = "Could you sort me a space for the car?"
PARKING = 1  # the place of ZP-8 among the policies out of scope
Work = Callable[..., c.Outcome]
# The graph file takes one citation of a decision and refuses the next one.
ONE_CITATION = """
CREATE TRIGGER one_citation BEFORE INSERT ON edges
WHEN (SELECT count(*) FROM edges WHERE type='SUPPORTED_BY') > 0
BEGIN SELECT RAISE(ABORT, 'no room'); END
"""


def _refuse_a_second_citation(path: Path) -> None:
    SqliteGraphStore(path).close()  # makes the tables
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(ONE_CITATION)


class Picks:
    """The reader of M6. It gives its picks in turn, and the last one from then on."""

    def __init__(self, *replies: int | FailureKind | None) -> None:
        self._replies, self.calls = list(replies), list[ModelCall]()

    def ask[OutputT: c.Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.calls.append(call)
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        if isinstance(reply, str):
            raise ModelFailure(call.call_id, reply)
        read = output.model_validate({"index": reply})
        return ModelReply[OutputT](output=read, model="fake", input_tokens=1, output_tokens=1)


def _service(
    request: httpx.Request,
    policies: Mapping[str, str],
    broken: httpx.Response | None,
    posted: list[str],
) -> httpx.Response:
    """Serves the policies. Every other list is empty. `broken` is the reply for the cities."""
    if request.method != "GET":
        posted.append(request.url.path)
    [*_, last] = request.url.path.split("/")
    if last in policies:
        return httpx.Response(200, json={"policy_id": last, "text": policies[last]})
    if last == "cities" and broken is not None:
        return broken
    rows = [{"policy_id": each} for each in policies] if last == "policies" else []
    return httpx.Response(200, json={last: rows})


@pytest.fixture
def posted() -> list[str]:
    """The paths of the requests that would change something or ask the employee."""
    return []


@pytest.fixture
def work(tmp_path: Path, posted: list[str]) -> Work:
    def work_it(
        why: str | None = "out_of_scope",
        models: Picks | None = None,
        broken: httpx.Response | None = None,
        policies: Mapping[str, str] = POLICIES,
        framing_takes: float = 0,  # seconds of the 60 that the task has
        framed_before: bool = False,  # by a process that died before the step was saved
        second_citation_fails: bool = False,
        plug_ins: bool = True,  # False: the policy of every workflow could not be read (D-62)
    ) -> c.Outcome:
        clock = [0.0]

        def framer(task: Mapping[str, Any]) -> c.RequestFrame:
            clock[0] += framing_takes
            return c.RequestFrame.model_validate({**frame(task).model_dump(), "unsupported": why})

        service = partial(_service, policies=policies, broken=broken, posted=posted)
        connect = partial(TaskGateway, transport=httpx.MockTransport(service))
        settings = Settings(
            "http://service.test", tmp_path, ON, True, lambda: NOW, lambda _: None, connect=connect
        )
        settings = replace(settings, deadline=Deadline(lambda: clock[0], seconds=60))
        given = replace(agents(framer=framer), served_policies=policies, models=models or Picks(PARKING))
        if not plug_ins:
            given = replace(given, specs={})
        task = {**TASK, "utterance": ASKED}
        if second_citation_fails:
            _refuse_a_second_citation(tmp_path / GRAPH_FILE)
        if framed_before:
            with task_run(task, given, settings) as died:
                died.bodies().frame(TaskState(task_id="T", employee_id="E", run_attempt=1))
        return run_task(task, given, settings).outcome

    return work_it


def test_run_task_not_covered_cites_the_picked_policy_and_the_one_for_every_request(work: Work) -> None:
    assert sorted(each.source_id for each in work().citations) == ["ZP-1", "ZP-8"]


def test_run_task_not_covered_lists_the_picked_policy_and_the_one_for_every_request(work: Work) -> None:
    assert work().policy_ids == ("ZP-1", "ZP-8")


def test_run_task_not_covered_gives_the_reader_the_policies_out_of_scope_and_the_request(work: Work) -> None:
    models = Picks(None)

    work(models=models)

    [call] = models.calls
    assert call.input == (
        "<policies>\n0: Holidays\nHolidays go by post.\n1: Parking\nPermits are at the desk.\n</policies>\n"
        f"<request>\n{ASKED}\n</request>"
    )


def test_run_task_that_cannot_be_told_what_it_asks_ends_as_a_clarify(work: Work) -> None:
    outcome = work("unclear")

    assert (outcome.action, outcome.workflow_state, outcome.missing_information) == ("clarify", "draft", ())


def test_run_task_that_cannot_be_told_what_it_asks_tells_the_employee_to_say_it_again(work: Work) -> None:
    assert work("unclear").employee_message == UNCLEAR_REQUEST


def test_run_task_that_cannot_be_told_with_no_plug_in_still_asks_the_employee_to_say_it_again(
    work: Work,
) -> None:
    outcome = work("unclear", plug_ins=False)

    assert (outcome.action, outcome.employee_message) == ("clarify", UNCLEAR_REQUEST)


def test_run_task_that_cannot_be_told_what_it_asks_is_final_and_puts_no_question(
    work: Work, posted: list[str], tmp_path: Path
) -> None:
    work("unclear")

    with closing(sqlite3.connect(tmp_path / JOURNAL_FILE)) as journal:
        stored = journal.execute("SELECT final, retryable FROM outcomes").fetchone()
    assert (stored, posted) == ((1, 0), [])


@pytest.mark.parametrize("why", ["out_of_scope", "for_someone_else", "undo"])
def test_run_task_the_pilot_does_not_cover_still_takes_no_action(work: Work, why: str) -> None:
    assert work(why, models=Picks(None)).action == "no_action"


NO_POLICY: dict[str, int | FailureKind | None] = {
    "none of them": None,
    "an index past the list": 2,
    "a failed call": "timeout",
}


@pytest.mark.parametrize("reply", NO_POLICY.values(), ids=NO_POLICY)
def test_run_task_not_covered_with_no_sure_pick_takes_no_action_and_names_no_policy(
    work: Work, reply: int | FailureKind | None
) -> None:
    outcome = work(models=Picks(reply))

    assert (outcome.action, outcome.workflow_state, outcome.policy_ids) == ("no_action", "no_request", ())


NOTHING_TO_NAME = {"no policy for every request": "ZP-1", "no policy out of scope": "ZP-7 ZP-8"}


@pytest.mark.parametrize("gone", NOTHING_TO_NAME.values(), ids=NOTHING_TO_NAME)
def test_run_task_not_covered_with_nothing_to_name_asks_no_reader(work: Work, gone: str) -> None:
    served = {i: text for i, text in POLICIES.items() if i not in gone.split()}
    models = Picks(0)

    outcome = work(models=models, policies=served)

    assert (models.calls, outcome.policy_ids) == ([], ())


@pytest.mark.parametrize("why", [None, "for_someone_else", "undo", "unclear"])
def test_run_task_not_read_as_outside_the_pilot_asks_no_reader_for_its_policies(
    work: Work, why: str | None
) -> None:
    models = Picks(PARKING)

    outcome = work(why, models=models)

    assert (models.calls, outcome.policy_ids) == ([], ())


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


def test_run_task_not_covered_past_its_deadline_after_framing_asks_no_reader(work: Work) -> None:
    models = Picks(PARKING)

    work(models=models, framing_takes=61)

    assert models.calls == []


def test_run_task_frame_run_again_keeps_the_policies_of_the_first_reading(work: Work) -> None:
    models = Picks(PARKING, 0)  # a second reading that would name another policy

    outcome = work(models=models, framed_before=True)

    assert outcome.policy_ids == ("ZP-1", "ZP-8")


def test_run_task_not_covered_with_a_failed_second_write_keeps_the_picked_policy_not_the_general_one(
    work: Work,
) -> None:
    outcome = work(second_citation_fails=True)

    assert outcome.policy_ids == ("ZP-8",)


def test_run_task_frame_run_again_after_no_pick_asks_again(work: Work) -> None:
    models = Picks(None, PARKING)  # an answer of none is not stored, so there is nothing to keep

    outcome = work(models=models, framed_before=True)

    assert outcome.policy_ids == ("ZP-1", "ZP-8")
