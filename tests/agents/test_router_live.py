"""The Router with its real prompt and the real reader. Needs `az login` and the endpoint setting.

uv run --env-file .env pytest tests/agents/test_router_live.py -m live -s

The invented requests were used to choose the prompt, so they only show that it still does what it did.
The development requests are scored against the assessors' labels.
"""

import json
import os
import time
import tomllib
from collections.abc import Iterator
from datetime import date, datetime
from datetime import time as clock
from pathlib import Path
from typing import Any

import pytest

from core.agents.router import Framed, frame_request
from core.contracts import ITIntent, TimesheetIntent
from core.gateway.client import read_queue
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import AzureFoundry, HttpAnswer, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.roles import deployments
from core.ports.model import ModelPort
from core.records import Task
from tests.contracts.support import LABELS, ROOT, WORLD, Json, running_mock
from tests.workflows.it.real import ACTIONS, Reading, settle_all
from tests.workflows.it.test_against_labels import READ_BY_HAND

SETTING = "ASSISTANT_FOUNDRY_ENDPOINT"
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get(SETTING), reason=f"{SETTING} is not set"),
]
INVENTED = tomllib.loads((ROOT / "evals/readers/router_texts.toml").read_text(encoding="utf-8"))["text"]


class Counted:
    """The real transport, counting the calls that leave this machine."""

    def __init__(self) -> None:
        self._http, self.calls = HttpxTransport(), 0

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        self.calls += 1
        return self._http(url, headers, body, timeout)

    def close(self) -> None:
        self._http.close()


@pytest.fixture(scope="module")
def model() -> Iterator[ModelPort]:
    wire = Counted()
    provider = AzureFoundry(os.environ[SETTING], entra_sign_in(), wire, time.monotonic)
    yield Ladder(provider, deployments(os.environ), instructions(), time.monotonic, time.sleep)
    print(f"\n{wire.calls} calls")
    wire.close()


def _expected(text: dict[str, Any]) -> dict[str, Any]:
    """The frame's own fields, from the short form in the file."""
    want = text["expect"]
    if "unsupported" in want:
        return {"unsupported": want["unsupported"]}
    intent: dict[str, Any]
    match want["workflow"]:
        case "timesheet":
            intent = {"week_start": want.get("week") and date.fromisoformat(want["week"])}
        case "travel":
            names = {f"{key}_mention": want.get(key) for key in ("client", "city", "request_ref")}
            intent = {"kind": want["travel_kind"], **names}
        case _:
            intent = {
                "resource_mention": want["resource"],
                "level": want["level"],
                "history": want["history"],
            }
    intent["workflow"] = want["workflow"]
    return {"unsupported": None, "more_than_one": want.get("more_than_one", False), **intent}


@pytest.mark.parametrize("text", INVENTED, ids=lambda text: text["id"])
def test_real_router_frames_an_invented_request(model: ModelPort, text: dict[str, Any]) -> None:
    received = datetime.combine(text["received"], clock(9))
    task = Task(task_id="T-1", employee_id="E-7", received_at=received, utterance=text["text"])

    found = frame_request(task, text["received"], model)

    assert isinstance(found, Framed)
    framed = {**found.frame.intent.model_dump(), **found.frame.model_dump(include={"unsupported"})}
    framed["more_than_one"] = found.more_than_one
    assert {key: framed[key] for key in _expected(text)} == _expected(text)


# ---------- the development requests, each read once ----------
@pytest.fixture(scope="module")
def frames(model: ModelPort, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Framed]:
    with running_mock(tmp_path_factory.mktemp("queue") / "fresh.sqlite") as mock:
        queue = read_queue(mock.url)["tasks"]  # as the airlock passes them on
    as_of = date.fromisoformat(WORLD["as_of"])
    found = {
        row["task_id"]: frame_request(Task.model_validate_json(json.dumps(row)), as_of, model)
        for row in queue
    }
    print(
        f"\nmore than one: {[i for i, one in found.items() if isinstance(one, Framed) and one.more_than_one]}"
    )
    return {task_id: one for task_id, one in found.items() if isinstance(one, Framed)}


def _labelled(workflow: str) -> dict[str, Json]:
    return {task_id: label["facts"] for task_id, label in LABELS.items() if label["workflow"] == workflow}


def _wrong(want: dict[str, Any], got: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    wrong = {
        task_id: (want[task_id], got.get(task_id)) for task_id in want if want[task_id] != got.get(task_id)
    }
    print(f"\n{len(want) - len(wrong)} of {len(want)}")
    return wrong


def test_real_router_finds_the_labelled_workflow(frames: dict[str, Framed]) -> None:
    got = {task_id: one.frame.intent.workflow for task_id, one in frames.items()}

    assert _wrong({task_id: label["workflow"] for task_id, label in LABELS.items()}, got) == {}


def test_real_router_covers_every_labelled_request_and_can_use_every_name(frames: dict[str, Framed]) -> None:
    got = {task_id: (one.frame.unsupported, one.unread) for task_id, one in frames.items()}

    assert _wrong(dict.fromkeys(LABELS, (None, ())), got) == {}


def test_real_router_finds_the_labelled_week(frames: dict[str, Framed]) -> None:
    want = {task_id: facts["week_start"] for task_id, facts in _labelled("timesheet").items()}
    intents = {task_id: one.frame.intent for task_id, one in frames.items()}
    got = {i: str(intent.week_start) for i, intent in intents.items() if isinstance(intent, TimesheetIntent)}

    assert _wrong(want, got) == {}


def test_real_it_frames_lead_the_rules_to_the_labelled_action_and_facts(
    frames: dict[str, Framed], tmp_path: Path
) -> None:
    # The history is the one read by hand: it stands in the employee's other messages, which M14 reads.
    readings: dict[str, Reading] = {}
    for task_id, (_, _, history) in READ_BY_HAND.items():
        intent = frames[task_id].frame.intent
        assert isinstance(intent, ITIntent) and intent.resource_mention
        readings[task_id] = (intent.resource_mention, intent.level, history)

    settled = settle_all(tmp_path, readings)

    got = {i: (ACTIONS[one.ruling.result], one.ruling.facts.model_dump()) for i, one in settled.items()}
    assert _wrong({i: (LABELS[i]["action"], facts) for i, facts in _labelled("it").items()}, got) == {}
