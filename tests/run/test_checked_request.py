"""Every use of the request text gets it as M9 left it (ARCHITECTURE.md §5.4, D-92).

Fast: the service and the reader are functions in this process. Every name and secret here is invented.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from assistant.agents import agents_for
from core.contracts import Outcome, RequestFrame
from core.gateway.client import TaskGateway
from core.ports.model import ModelPort
from core.report.outcome import CUT_SECRET_NOTICE
from core.run.queue import Received
from core.run.task import Settings, run_task
from core.telemetry.tracing import TracedModels, Tracing
from tests.gateway.finds import FindsSecrets
from tests.llm.fakes import OnlySmallAnswers
from tests.run import standins
from tests.run.conftest import NOW
from tests.run.test_not_covered import POLICIES, TWO_ITEMS, Picks
from tests.run.test_restart import QUEUED, Service

SECRET = "juniper"
TOLD = "Please do my timesheet. The side door opens with juniper."
CUT = "Please do my timesheet. The side door opens with [withheld]."
Work = Callable[..., Outcome]


@pytest.fixture
def reader() -> FindsSecrets:
    return FindsSecrets({TOLD: [SECRET]})


@pytest.fixture
def work(tmp_path: Path, reader: FindsSecrets) -> Work:
    """Works the one request in a process of its own, on the same state folder each time."""

    def work_it(
        framer: Callable[[Received], RequestFrame] = standins.frame,
        attempt: int = 1,
        m9: ModelPort = reader,
        **changed: Any,
    ) -> Outcome:
        tracing = Tracing()
        connect = partial(
            TaskGateway, transport=httpx.MockTransport(Service()), models=TracedModels(m9, tracing)
        )
        settings = Settings(
            "http://service.test",
            tmp_path,
            standins.ON,
            True,
            lambda: NOW,
            lambda _: None,
            connect=connect,
            tracing=tracing,
            run_attempt=attempt,
        )
        given = replace(standins.agents(framer=framer), **changed)
        return run_task({**QUEUED, "utterance": TOLD}, given, settings).outcome

    return work_it


def _files_with(folder: Path, words: str) -> list[str]:
    return [each.name for each in folder.rglob("*") if each.is_file() and words.encode() in each.read_bytes()]


def test_run_task_frames_the_request_without_its_secret(work: Work) -> None:
    framed: list[Received] = []

    def framer(task: Received) -> RequestFrame:
        framed.append(task)
        return standins.frame(task)

    work(framer)

    assert [task["utterance"] for task in framed] == [CUT]


def test_run_task_saves_the_request_without_its_secret(work: Work, tmp_path: Path) -> None:
    work()

    assert (_files_with(tmp_path, CUT[:40]), _files_with(tmp_path, SECRET)) == (["graph.sqlite"], [])


def test_run_task_tells_the_employee_to_change_the_secret_of_the_request(work: Work) -> None:
    assert work().employee_message.endswith(CUT_SECRET_NOTICE)


def test_run_task_not_covered_picks_the_policy_without_the_secret(work: Work) -> None:
    models = Picks(None)

    work(standins.not_covered, models=models, served_policies=POLICIES)

    [call] = models.calls
    assert call.input.endswith(f"<request>\n{CUT}\n</request>")


# The request is worked all the same: nothing quotes it, so a secret that stays in it reaches no citation.
def test_run_task_when_the_reader_fails_frames_the_request_as_the_patterns_left_it(
    work: Work, reader: FindsSecrets
) -> None:
    framed: list[Received] = []
    reader.fails = "timeout"

    def framer(task: Received) -> RequestFrame:
        framed.append(task)
        return standins.frame(task)

    work(framer)

    assert [task["utterance"] for task in framed] == [TOLD]


def test_run_task_when_the_reader_breaks_frames_the_request_as_the_patterns_left_it(
    work: Work, reader: FindsSecrets, tmp_path: Path
) -> None:
    framed: list[Received] = []
    reader.fails = RuntimeError("the words of a fault")

    def framer(task: Received) -> RequestFrame:
        framed.append(task)
        return standins.frame(task)

    work(framer)

    assert [task["utterance"] for task in framed] == [TOLD]
    assert _files_with(tmp_path, "the words of a fault") == []


def test_run_task_with_only_the_models_of_m9_down_has_m1_read_the_request(work: Work) -> None:
    provider = OnlySmallAnswers(TWO_ITEMS)
    models = provider.ladder()

    outcome = work(agents_for(models, standins.ON, {}, lambda _: None).frame, m9=models)

    assert provider.asked == ["mid"] * 3 + ["large"] * 2 + ["small"]
    assert outcome.action == "no_action"  # as M1 read it. A request that nobody read ends as `clarify`.


def test_run_task_again_with_the_reader_down_does_not_save_the_secret(
    work: Work, reader: FindsSecrets, tmp_path: Path
) -> None:
    work()
    reader.fails = "timeout"

    work(attempt=2)

    assert _files_with(tmp_path, SECRET) == []


def test_run_task_writes_the_reading_of_the_request_in_the_trace(work: Work, tmp_path: Path) -> None:
    work()

    text = (tmp_path / "traces" / f"{QUEUED['task_id']}.jsonl").read_text("utf-8")
    spans = [json.loads(line) for line in text.splitlines()]
    assert [span["name"] for span in spans if span["parent"] == "1.1" and span["kind"] == "model"] == ["M9"]
