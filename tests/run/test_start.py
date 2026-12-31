"""What a run reads and checks before its first request."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core.gateway.client import ScopeRefused, TaskGateway
from core.ports.service import ServiceFailure, ServiceRead
from core.run import start
from core.run.queue import Received
from core.run.worker import RunStopped
from tests.llm.fakes import OnlySmallAnswers
from tests.run.test_not_covered import TWO_ITEMS
from tests.workflows.reader_model import Model

HEALTHY = {"status": "ok", "as_of": "2031-03-07"}


class Router:
    """The Router's handle. Answers by path, and fails where it has no answer."""

    def __init__(self, bodies: dict[str, Any]) -> None:
        self._bodies = bodies

    def read(self, call: ServiceRead) -> dict[str, Any]:
        path = call.route.replace("{id}", call.id or "")
        if path not in self._bodies:
            raise ServiceFailure("unavailable")
        found: dict[str, Any] = self._bodies[path]
        return found


# ---------- three tries ----------
class Shaky:
    """Fails so many times, and then answers."""

    def __init__(self, failures: int) -> None:
        self._left, self.waited = failures, list[float]()

    def __call__(self) -> str:
        self._left -= 1
        if self._left >= 0:
            raise ServiceFailure("unavailable")
        return "answer"


def test_tried_read_that_fails_twice_gives_the_third_answer() -> None:
    read = Shaky(failures=2)

    assert start.tried(read, read.waited.append) == "answer"


def test_tried_read_that_fails_three_times_fails() -> None:
    read = Shaky(failures=3)

    with pytest.raises(ServiceFailure):
        start.tried(read, read.waited.append)

    assert len(read.waited) == 2


# ---------- the day ----------
def test_day_of_the_run_is_the_one_the_service_gives() -> None:
    assert start.day_of_the_run(Router({"/health": HEALTHY})) == date(2031, 3, 7)


@pytest.mark.parametrize("bodies", [{"/health": {}}, {}], ids=["no day", "no answer"])
def test_day_of_the_run_that_the_service_does_not_give_stops_the_run(bodies: dict[str, Any]) -> None:
    with pytest.raises(RunStopped, match="the service"):
        start.day_of_the_run(Router(bodies))


# ---------- the policies ----------
LISTED = {"/v1/policies": {"policies": [{"policy_id": "P-1", "title": "One"}]}}


def test_served_policies_are_their_texts_by_id() -> None:
    router = Router({**LISTED, "/v1/policies/P-1": {"policy_id": "P-1", "text": "# P-1 One"}})

    assert start.served_policies(router) == {"P-1": "# P-1 One"}


@pytest.mark.parametrize(
    "bodies",
    [{}, LISTED, {"/v1/policies": {}}, {**LISTED, "/v1/policies/P-1": {}}],
    ids=["no list", "no text", "a list of another shape", "a text of another shape"],
)
def test_served_policies_that_cannot_all_be_read_stop_the_run(bodies: dict[str, Any]) -> None:
    # Nothing has been asked yet. Going on would leave every outcome of the run without its policies.
    with pytest.raises(RunStopped, match="the policies cannot be read"):
        start.served_policies(Router(bodies))


# ---------- the readers ----------
TASK = {"task_id": "T-1", "employee_id": "E-1", "received_at": "2031-03-07T09:00:00Z", "utterance": "Hello"}


def _as_it_is(task: Received) -> Received:
    return task


def test_check_readers_with_none_answering_stops_the_run() -> None:
    with pytest.raises(RunStopped, match="no reader model answers"):
        start.check_readers([TASK], date(2031, 3, 7), Model(None), _as_it_is)


def test_check_readers_first_request_unreadable_tries_the_next() -> None:
    with pytest.raises(RunStopped, match="no reader model answers"):
        start.check_readers([{"task_id": "T-0"}, TASK], date(2031, 3, 7), Model(None), _as_it_is)


def test_check_readers_first_request_with_no_words_tries_the_next() -> None:
    # The Router asks no model about a message with no words, so it proves nothing.
    with pytest.raises(RunStopped, match="no reader model answers"):
        start.check_readers([{**TASK, "utterance": "..."}, TASK], date(2031, 3, 7), Model(None), _as_it_is)


def test_check_readers_gives_the_reader_the_request_as_it_was_checked() -> None:
    models = Model(None)

    with pytest.raises(RunStopped):
        start.check_readers(
            [TASK], date(2031, 3, 7), models, lambda task: {**task, "utterance": "Open [withheld]"}
        )

    [call] = models.asked
    assert "<request>\nOpen [withheld]\n</request>" in call.input


def test_check_readers_first_request_with_ids_the_gateway_refuses_tries_the_next() -> None:
    def checked(task: Received) -> Received:
        if "/" in task["task_id"]:
            raise ScopeRefused
        return task

    with pytest.raises(RunStopped, match="no reader model answers"):
        start.check_readers([{**TASK, "task_id": "T/0"}, TASK], date(2031, 3, 7), Model(None), checked)


def test_check_readers_goes_on_when_only_the_models_of_m9_are_down() -> None:
    provider = OnlySmallAnswers(TWO_ITEMS)
    models = provider.ladder()
    gateway = TaskGateway("http://service.test", "T-1", "E-1", models=models)

    start.check_readers([TASK], date(2031, 3, 7), models, gateway.checked_request)

    assert provider.asked == ["mid"] * 3 + ["large"] * 2 + ["small"]


# ---------- the state folder ----------
def test_check_state_folder_that_takes_no_file_stops_the_run(tmp_path: Path) -> None:
    (tmp_path / "state").write_text("a file, not a folder", encoding="utf-8")

    with pytest.raises(RunStopped, match="the state folder cannot be used"):
        start.check_state_folder(tmp_path / "state", writes_enabled=True)


def test_check_state_folder_with_its_journal_lost_stops_a_run_that_may_write(tmp_path: Path) -> None:
    (tmp_path / "graph.sqlite").touch()  # an earlier run was here, and nobody knows what it sent

    with pytest.raises(RunStopped, match="ASSISTANT_WRITES_ENABLED=false"):
        start.check_state_folder(tmp_path, writes_enabled=True)
