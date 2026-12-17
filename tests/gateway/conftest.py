"""A recording stand-in for the company service. No socket is opened."""

from collections.abc import Callable
from typing import Any, get_args

import httpx
import pytest

from core.contracts import Agent
from core.gateway.client import GatewayClient, TaskGateway

SERVICE_URL = "http://127.0.0.1:8775"
TASK_ID = "WA-D001"
EMPLOYEE_ID = "E-1042"
FOREIGN_EMPLOYEE_ID = "E-D901"
AGENTS: tuple[Agent, ...] = get_args(Agent)


class RecordingService:
    """Records every request. Replies 200 `{}` unless a reply is set for the path."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.replies: dict[str, httpx.Response] = {}
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return self.replies.get(request.url.path, httpx.Response(200, json={}))

    def reply(self, path: str, status: int = 200, body: Any = None, text: str | None = None) -> None:
        self.replies[path] = (
            httpx.Response(status, text=text) if text is not None else httpx.Response(status, json=body)
        )


@pytest.fixture
def service() -> RecordingService:
    return RecordingService()


@pytest.fixture
def client_for(service: RecordingService) -> Callable[[Agent], GatewayClient]:
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)
    return gateway.client
