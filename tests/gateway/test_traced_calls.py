"""Each call to the service leaves one span: who called, which route and what came back (§7.2, D-67)."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from core.contracts import About
from core.gateway.client import TaskGateway
from core.ports.employee_channel import ChannelClosed
from core.ports.service import ServiceFailure, ServiceRead
from core.telemetry.tracing import Tracing
from tests.gateway.conftest import EMPLOYEE_ID, SERVICE_URL, TASK_ID, FailingService, RecordingService

ABOUT = About(type="task", id=TASK_ID)
QUESTIONS = f"/v1/employees/{EMPLOYEE_ID}/questions"


def _traced(service: RecordingService, folder: Path, call: Any) -> list[dict[str, Any]]:
    """The attributes of every HTTP span that `call` left."""
    tracing = Tracing()
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)
    gateway.telemetry = tracing
    with tracing.task(folder, TASK_ID, 1, gateway.register):
        call(gateway)
    lines = (folder / "traces" / f"{TASK_ID}.jsonl").read_text("utf-8").splitlines()
    return [line["attributes"] for line in map(json.loads, lines) if line["kind"] == "http"]


def test_read_leaves_its_route_and_not_the_id_in_its_path(service: RecordingService, tmp_path: Path) -> None:
    read = ServiceRead(route="/v1/employees/{id}/notes")

    spans = _traced(service, tmp_path, lambda gateway: gateway.client("evidence").read(read))

    assert spans == [
        {
            "http.request.method": "GET",
            "http.route": "/v1/employees/{id}/notes",
            "assistant.x_client": "evidence",
            "http.response.status_code": 200,
        }
    ]


def test_read_that_failed_leaves_its_status_and_kind(service: RecordingService, tmp_path: Path) -> None:
    service.reply("/v1/codes", 503, {})

    def read(gateway: TaskGateway) -> None:
        with pytest.raises(ServiceFailure):
            gateway.client("evidence").read(ServiceRead(route="/v1/codes"))

    [span] = _traced(service, tmp_path, read)
    assert (span["http.response.status_code"], span["assistant.error_kind"]) == (503, "unavailable")


def test_question_leaves_its_status_and_neither_its_words_nor_the_answer(
    service: RecordingService, tmp_path: Path
) -> None:
    answer = {"answer_id": "A-1", "question_id": "Q-1", "text": "Two hours for Harbour"}
    service.reply(QUESTIONS, 200, answer)

    spans = _traced(service, tmp_path, lambda gateway: gateway.channel().ask(ABOUT, "Which code is it?"))

    assert spans == [
        {
            "http.request.method": "POST",
            "http.route": "/v1/employees/{id}/questions",
            "assistant.x_client": "liaison",
            "http.response.status_code": 200,
        }
    ]


def test_post_with_no_reply_leaves_that_it_was_lost(tmp_path: Path) -> None:
    def ask(gateway: TaskGateway) -> None:
        with pytest.raises(ChannelClosed):
            gateway.channel().ask(ABOUT, "Which code is this time for?")

    [span] = _traced(FailingService(httpx.ReadError), tmp_path, ask)

    assert span["assistant.error_kind"] == "lost"
