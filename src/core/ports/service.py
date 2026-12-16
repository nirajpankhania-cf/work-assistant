"""The company service (docs/API.md). Reading and writing are separate ports.

A specialist or an agent may hold a ServiceReader. Only core/write_boundary.py may hold a RecordWriter.
A handle is bound to one task, one employee and one agent's allowlist.
"""

from collections.abc import Mapping
from typing import Literal, Protocol, get_args

from pydantic import JsonValue

from core.contracts import Id, Shape, Text, WriteKind

GetRoute = Literal[
    "/health",
    "/v1/tasks",
    "/v1/tasks/{task_id}",
    "/v1/employees",
    "/v1/employees/{id}",
    "/v1/employees/{id}/assignments",
    "/v1/employees/{id}/access",
    "/v1/employees/{id}/preferences",
    "/v1/employees/{id}/calendar",
    "/v1/employees/{id}/notes",
    "/v1/employees/{id}/messages",
    "/v1/groups/{id}",
    "/v1/clients",
    "/v1/clients/{id}",
    "/v1/projects",
    "/v1/projects/{id}",
    "/v1/codes",
    "/v1/codes/{code}",
    "/v1/cities",
    "/v1/cities/{id}",
    "/v1/resources",
    "/v1/resources/{id}",
    "/v1/travel/quotes",
    "/v1/travel/options/{option_id}",
    "/v1/travel/requests",
    "/v1/travel/requests/{id}",
    "/v1/travel/requests/{id}/requote",
    "/v1/timesheets",
    "/v1/timesheets/{id}",
    "/v1/it/tickets",
    "/v1/it/tickets/{id}",
    "/v1/policies",
    "/v1/policies/{id}",
]
GET_ROUTES: frozenset[str] = frozenset(get_args(GetRoute))

WRITE_ROUTES: Mapping[WriteKind, str] = {
    "timesheet_create": "/v1/timesheets",
    "travel_create": "/v1/travel/requests",
    "travel_amend": "/v1/travel/requests/{id}/amendments",
    "ticket_create": "/v1/it/tickets",
    "ticket_comment": "/v1/it/tickets/{id}/comments",
}


class ServiceRead(Shape):
    route: GetRoute
    id: Id | None = None  # fills the one placeholder in the route
    query: tuple[tuple[Text, str], ...] = ()


class ServiceFailure(Exception):
    """A read that gave no record. `retry_after` is set when the fare engine asks for a pause."""

    def __init__(
        self,
        kind: Literal["not_found", "unavailable", "timeout", "refused", "bad_shape"],
        retry_after: int | None = None,
    ) -> None:
        super().__init__(kind)
        self.kind, self.retry_after = kind, retry_after


class ServiceReader(Protocol):
    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        """The body as received, after the airlock. Raises ServiceFailure."""


class WriteReceipt(Shape):
    record_id: Id
    state: Text


class AcknowledgmentLost(Exception):
    """The write may have been saved. Look it up. Never send it again (D-07)."""


class RecordWriter(Protocol):
    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        """`record_id` names the request or ticket being changed. Raises AcknowledgmentLost."""
