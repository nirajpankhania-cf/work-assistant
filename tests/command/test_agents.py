"""What the assistant is made of: the composition root."""

import json
from collections.abc import Callable
from datetime import date, time
from pathlib import Path

import pytest

from assistant.agents import Setup, agents_for, models_for, start
from core.contracts import ITIntent, RequestFrame, Shape
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import NoAnswer
from core.llm.recording import Recorder
from core.llm.roles import deployments
from core.llm.schemas import RequestReading
from core.ports.model import ModelCall, ModelFailure, ModelPort, ModelReply
from core.ports.service import ServiceFailure
from core.run.worker import RunStopped
from tests.command.readings import Readings
from tests.contracts.support import LABELS, WORLD
from tests.joined.mock import serving
from tests.llm.fakes import ENDPOINT, Clock, Tokens, Wire, reply
from tests.run.standins import TASK as QUEUED
from tests.run.standins import NoModel
from tests.workflows.reader_model import Model

ON = date.fromisoformat(WORLD["as_of"])


Fallback = Callable[[str, int], None]


class _FallsBack:
    """Reports the next model for every call and then has none to answer with."""

    def __init__(self, fell_back: Fallback) -> None:
        self._fell_back = fell_back

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self._fell_back(call.call_id, 3)
        raise ModelFailure(call.call_id, "server_error")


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
    return agents_for(model, ON, WORLD["policies"], wait=lambda _: None).frame(TASK)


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

    with pytest.raises(RunStopped, match="no reply recorded for M9"):
        start(setup)(TASK, 1)


# ---------- the fallbacks in the trace (§7.2) ----------
def test_models_for_has_the_ladder_report_each_rung(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    wire = Wire(clock, NoAnswer("server_error"), reply(json.dumps(READING)))
    monkeypatch.setattr("assistant.agents.HttpxTransport", lambda: wire)
    monkeypatch.setattr("assistant.agents.entra_sign_in", Tokens)
    monkeypatch.setattr("assistant.agents.sleep", clock.sleep)
    rungs: list[tuple[str, int]] = []
    models = models_for(
        "http://127.0.0.1:9",
        None,
        {"ASSISTANT_FOUNDRY_ENDPOINT": ENDPOINT},
        lambda *rung: rungs.append(rung),
    )
    call = ModelCall(call_id="M1", role="reader.small", prompt_version="v1", input="x")

    models.ask(call, RequestReading)

    assert rungs == [("M1", 2)]


def test_start_puts_a_fallback_of_the_models_in_the_trace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def falling_back(_url: str, _replay: Path | None, _settings: object, fell_back: Fallback) -> ModelPort:
        return _FallsBack(fell_back)

    monkeypatch.setattr("assistant.agents.models_for", falling_back)
    with serving(tmp_path / "mock.sqlite") as mock:
        work = start(Setup(mock.url, tmp_path / "state", ON, WORLD["policies"], False, None))

        work(QUEUED, 1)

    text = (tmp_path / "state" / "traces" / f"{QUEUED['task_id']}.jsonl").read_text("utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert [line["attributes"] for line in lines if line["kind"] == "fallback"] == [
        {"assistant.fallback_id": "M9", "assistant.rung": 3},  # M9 reads the request before M1 does
        {"assistant.fallback_id": "M1", "assistant.rung": 3},
    ]


# ---------- the secrets that no pattern knows (M9, §5.4) ----------
SECRET = "juniper"
PLANTED = f" The side door opens with {SECRET}."


class _FindsTheSecret(Readings):
    """The stand-in readings, and an M9 that quotes the planted secret wherever it stands."""

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        if call.call_id != "M9":
            return super().ask(call, output)
        found = [{"text": 1, "quote": SECRET}] if SECRET in call.input else []
        read = output.model_validate_json(json.dumps({"secrets": found}))
        return ModelReply[OutputT](output=read, model="stand-in", input_tokens=1, output_tokens=1)


@pytest.fixture
def worked(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The state folder after one timesheet request was worked by the parts that `start` builds. Each note of
    the employee's holds the secret."""
    world = json.loads(json.dumps(WORLD))
    task = next(each for each in world["tasks"] if LABELS[each["task_id"]]["workflow"] == "timesheet")
    for note in world["notes"].values():
        if note["employee_id"] == task["employee_id"]:
            note["text"] += PLANTED
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "dataset.json").write_text(json.dumps(world), "utf-8")
    monkeypatch.setattr("assistant.agents.models_for", lambda *_: _FindsTheSecret())
    with serving(tmp_path / "mock.sqlite", tmp_path / "data") as mock:
        start(Setup(mock.url, tmp_path / "state", ON, WORLD["policies"], False, None))(task, 1)
    return tmp_path / "state"


def test_start_gives_the_gateway_models_so_a_secret_no_pattern_knows_is_kept_nowhere(worked: Path) -> None:
    files = {file.name: file.read_bytes() for file in worked.rglob("*") if file.is_file()}

    assert [name for name, held in files.items() if SECRET.encode() in held] == []
    assert b"The side door opens with [withheld]" in files["graph.sqlite"]  # so the note was read and kept


def test_start_gives_the_gateway_models_that_leave_a_span_for_each_text(worked: Path) -> None:
    [trace] = (worked / "traces").glob("*.jsonl")
    lines = [json.loads(line) for line in trace.read_text("utf-8").splitlines()]

    assert "M9" in {line["name"] for line in lines if line["kind"] == "model"}
