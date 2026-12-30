"""What the assistant is made of: the composition root."""

from datetime import date, time
from pathlib import Path

import pytest

from assistant.agents import Setup, agents_for, models_for, start
from core.contracts import ITIntent, RequestFrame
from core.llm.instructions import instructions
from core.llm.recording import Recorder
from core.llm.roles import deployments
from core.llm.schemas import RequestReading
from core.ports.model import ModelCall
from core.ports.service import ServiceFailure
from core.run.worker import RunStopped
from tests.contracts.support import WORLD
from tests.run.standins import NoModel
from tests.workflows.reader_model import Model

ON = date.fromisoformat(WORLD["as_of"])


# ---------- the plug-ins ----------
def test_agents_for_registers_every_plug_in_with_its_evidence() -> None:
    agents = agents_for(NoModel(), ON, WORLD["policies"], wait=lambda _: None)

    assert set(agents.specs) == set(agents.evidence) == {"it", "timesheet", "travel"}


# ---------- the policies ----------
OTHERS = {"it", "timesheet"}
TRAVEL_POLICY = next(i for i, text in WORLD["policies"].items() if "starts before 12:00" in text)


def _travel_policy(old: str, new: str) -> dict[str, str]:
    """The served policies with one change in the travel policy."""
    return {**WORLD["policies"], TRAVEL_POLICY: WORLD["policies"][TRAVEL_POLICY].replace(old, new)}


def test_agents_for_takes_the_policy_numbers_from_the_served_text() -> None:
    agents = agents_for(NoModel(), ON, _travel_policy("12:00", "11:00"), wait=lambda _: None)

    assert agents.policy.same_day_departure_from == time(11)


def test_agents_for_hands_the_kernel_the_policies_as_they_were_served() -> None:
    served = _travel_policy("12:00", "11:00")

    agents = agents_for(NoModel(), ON, served, wait=lambda _: None)

    assert agents.served_policies == served


def test_agents_for_leaves_out_a_workflow_whose_policy_cannot_be_read() -> None:
    served = _travel_policy("Fly from", "Those are for the fare only. Fly from")

    agents = agents_for(NoModel(), ON, served, wait=lambda _: None)

    assert (set(agents.specs), set(agents.evidence), agents.estimate) == (OTHERS, OTHERS, None)


# ---------- the request ----------
TASK = {
    "task_id": "T-1",
    "employee_id": "E-1",
    "received_at": "2031-03-07T09:00:00Z",
    "utterance": "I need to read Quillon Ledger.",
}
NOTHING_ELSE = dict.fromkeys(
    ["week_words", "week_is", "week_monday", "travel_kind", "client", "city", "request_ref"]
)
READING = {
    **NOTHING_ELSE,
    "workflow": "it",
    "coverage": "covered",
    "more_than_one": False,
    "resource": "Quillon Ledger",
    "level": "read",
    "history": "unknown",
}


def _frame(model: Model) -> RequestFrame:
    return agents_for(model, ON, WORLD["policies"], wait=lambda _: None).frame(TASK).frame


def test_agents_for_tells_the_kernel_that_the_message_asks_for_more_than_one_thing() -> None:
    model = Model({**READING, "more_than_one": True})

    read = agents_for(model, ON, WORLD["policies"], wait=lambda _: None).frame(TASK)

    assert read.more_than_one


def test_frame_of_a_covered_request_is_the_routers_frame() -> None:
    frame = _frame(Model(READING))

    assert (frame.as_of, frame.intent) == (
        ON,
        ITIntent(resource_mention="Quillon Ledger", level="read", history="unknown"),
    )


def test_frame_with_no_reader_answering_is_a_failed_dependency() -> None:
    # The task graph marks a failed dependency as retryable. Any other error would close the request.
    with pytest.raises(ServiceFailure) as failed:
        _frame(Model(None))

    assert failed.value.kind == "unavailable"


# ---------- the models ----------
URL = "http://127.0.0.1:8775"


def test_models_for_no_endpoint_names_the_setting() -> None:
    with pytest.raises(RunStopped, match="ASSISTANT_FOUNDRY_ENDPOINT is not set"):
        models_for(URL, None, {})


def test_models_for_a_blank_deployment_names_the_setting() -> None:
    settings = {"ASSISTANT_FOUNDRY_ENDPOINT": "https://planted.invalid", "ASSISTANT_MODEL_READER_MID": " "}

    with pytest.raises(RunStopped, match="ASSISTANT_MODEL_READER_MID is blank"):
        models_for(URL, None, settings)


CALL = ModelCall(call_id="M1", role="reader.small", prompt_version="v1", input="I need Quillon Ledger.")


@pytest.fixture
def recording(tmp_path: Path) -> Path:
    path = tmp_path / "replies.jsonl"
    Recorder(Model(READING), path, deployments({}), instructions()).ask(CALL, RequestReading)
    return path


def test_models_for_a_recording_plays_it_back(recording: Path) -> None:
    reply = models_for(URL, recording, {}).ask(CALL, RequestReading)

    assert reply.output.resource == "Quillon Ledger"


def test_models_for_a_recording_and_a_remote_service_stops_the_run(recording: Path) -> None:
    with pytest.raises(RunStopped, match="only against a service on this machine"):
        models_for("http://assessors.invalid", recording, {})


# ---------- the work of a worker ----------
def test_start_with_a_call_that_was_not_recorded_stops_the_run(tmp_path: Path, recording: Path) -> None:
    # The task graph turns every exception into a clarify, which would hide that the score is not a score.
    setup = Setup(
        service_url="http://127.0.0.1:9",
        state_folder=tmp_path / "state",
        on=ON,
        policies=WORLD["policies"],
        writes_enabled=True,
        replay=recording,
    )

    with pytest.raises(RunStopped, match="no reply recorded for M1"):
        start(setup)(TASK, 1)
