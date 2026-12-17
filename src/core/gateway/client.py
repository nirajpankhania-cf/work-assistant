"""The one module that talks to the company service (§2.3, §5.2, §5.6).

Reads only. The write client lives in `core/write_boundary.py`.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import partial
from typing import Any, Literal, NoReturn, get_args

import httpx
from pydantic import JsonValue

from core.contracts import Agent
from core.ports.service import GET_ROUTES, GetRoute, ServiceFailure, ServiceRead

JsonObject = dict[str, Any]
_Kind = Literal["not_found", "unavailable", "timeout", "refused", "bad_shape"]

TIMEOUT_SECONDS = 10.0

# An ID is placed in the path as one segment. Anything that could be read as a separator,
# an escape, a query or a parent folder is refused, not escaped.
_PLAIN_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _is_plain_segment(value: object) -> bool:
    # Exactly `str`: a subclass can pass the check as one text and format into the path as another.
    return type(value) is str and _PLAIN_SEGMENT.fullmatch(value) is not None


_AGENTS: frozenset[str] = frozenset(get_args(Agent))
_PLACEHOLDER = re.compile(r"\{\w+\}")
_QUEUE_ROUTE: GetRoute = "/v1/tasks"
_TASK_ROUTE: GetRoute = "/v1/tasks/{task_id}"
_EMPLOYEE_ROUTES: frozenset[GetRoute] = frozenset(
    route for route in get_args(GetRoute) if route.startswith("/v1/employees/{id}")
)

_REFERENCE_LISTS: frozenset[GetRoute] = frozenset({"/v1/clients", "/v1/projects", "/v1/codes", "/v1/cities"})
_OWN_LISTINGS: frozenset[GetRoute] = frozenset({"/v1/timesheets", "/v1/travel/requests", "/v1/it/tickets"})
_OWN_SOURCES: frozenset[GetRoute] = frozenset(
    {
        "/v1/employees/{id}",
        "/v1/employees/{id}/assignments",
        "/v1/employees/{id}/access",
        "/v1/groups/{id}",
        "/v1/resources",
        "/v1/employees/{id}/preferences",
        "/v1/employees/{id}/calendar",
        "/v1/employees/{id}/notes",
        "/v1/employees/{id}/messages",
    }
)

# §2.3. An agent that is absent, and a route that is absent, are refused. Every route here is a GET.
GET_ALLOWLIST: Mapping[Agent, frozenset[GetRoute]] = {
    "router": frozenset({"/v1/tasks", "/v1/tasks/{task_id}", "/health", "/v1/policies", "/v1/policies/{id}"}),
    "evidence": _REFERENCE_LISTS | _OWN_SOURCES | _OWN_LISTINGS,
    "travel": frozenset(
        {"/v1/travel/quotes", "/v1/travel/options/{option_id}", "/v1/travel/requests/{id}/requote"}
    ),
    "submitter": _OWN_LISTINGS,
    "reporter": frozenset({"/v1/timesheets/{id}", "/v1/travel/requests/{id}", "/v1/it/tickets/{id}"}),
}

# A record is fetched by ID only when the employee's own listing produced the ID (§5.2).
_OWN_RECORDS: frozenset[GetRoute] = frozenset(
    {
        "/v1/travel/options/{option_id}",
        "/v1/travel/requests/{id}/requote",
        "/v1/timesheets/{id}",
        "/v1/travel/requests/{id}",
        "/v1/it/tickets/{id}",
    }
)

# The service scope-checks these, so a row they return under the task's employee is that employee's.
_LISTS_OWN_RECORDS: frozenset[GetRoute] = _OWN_LISTINGS | {
    "/v1/travel/quotes",
    "/v1/travel/requests/{id}/requote",
}
_RECORD_ID_FIELDS = frozenset({"timesheet_id", "request_id", "ticket_id", "option_id"})

# The query keys each route takes (docs/API.md). Any other key is refused.
# Where `employee_id` is one of them, the service reads the employee from the query.
_WINDOW = frozenset({"from", "to"})
_QUERY_KEYS: Mapping[GetRoute, frozenset[str]] = {
    "/v1/employees/{id}/calendar": _WINDOW,
    "/v1/employees/{id}/notes": _WINDOW,
    "/v1/employees/{id}/messages": _WINDOW,
    "/v1/projects": frozenset({"q"}),
    "/v1/codes": frozenset({"project_id"}),
    "/v1/cities": frozenset({"name"}),
    "/v1/resources": frozenset({"q"}),
    "/v1/timesheets": frozenset({"employee_id", "week_start"}),
    "/v1/travel/requests": frozenset({"employee_id"}),
    "/v1/it/tickets": frozenset({"employee_id"}),
    "/v1/travel/quotes": frozenset({"employee_id", "origin", "destination", "depart", "return"}),
}


def _own_record_ids(value: object, employee_id: str) -> Iterator[str]:
    """The record IDs in every row that names the employee as its owner.

    A loop, not a recursion: the service decides how deep a reply is nested.
    """
    pending = [value]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if value.get("employee_id") == employee_id:
                yield from (v for k, v in value.items() if k in _RECORD_ID_FIELDS and isinstance(v, str))
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


class GatewayError(ServiceFailure):
    """Carries the agent, the route shape and a status only.

    Never a response body, a header value, a query value or an argument: that text may be private (§5.4).
    """

    def __init__(self, message: str, kind: _Kind = "refused", retry_after: int | None = None) -> None:
        super().__init__(kind, retry_after)
        self.args = (message,)


class RouteRefused(GatewayError):
    """The agent may not make this call (§2.3). Raised before any network I/O."""

    def __init__(self, agent: Agent, method: str, route: GetRoute | None = None) -> None:
        super().__init__(f"{agent} may not {method} {route or 'any route'}")


class ScopeRefused(GatewayError):
    """The call could reach outside the task's own employee (§5.2). Raised before any network I/O."""

    def __init__(self, route: GetRoute | None = None) -> None:
        super().__init__(f"outside the task's scope: {route or 'the task binding'}")


def _kind(status: int | None) -> _Kind:
    if status is None:
        return "unavailable"
    if status < 300:
        return "bad_shape"  # a good status whose body is not a JSON object
    if status == 404:
        return "not_found"
    return "unavailable" if status == 429 or status >= 500 else "refused"


class ServiceError(GatewayError):
    """The service gave no usable answer. `status` is None when there was no response at all."""

    def __init__(
        self, route: GetRoute, status: int | None, kind: _Kind | None = None, retry_after: int | None = None
    ) -> None:
        super().__init__(f"GET {route} failed with status {status}", kind or _kind(status), retry_after)
        self.route = route
        self.status = status


def _read(
    http: httpx.Client, agent: Agent, route: GetRoute, path: str, params: Mapping[str, str]
) -> JsonObject:
    try:
        response = http.get(path, params=params, headers={"X-Client": agent})
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as lost:  # the last two: text no URL can carry
        response = None
        timed_out = isinstance(lost, httpx.TimeoutException)
        unsendable = not isinstance(lost, httpx.HTTPError)
    # Raised outside the handlers, so no transport error, with its URL and query, is chained on.
    if response is None:
        raise ServiceError(route, None, "timeout" if timed_out else "refused" if unsendable else None)
    try:
        body = response.json()
    except (ValueError, RecursionError):
        body = None
    if not response.is_success or not isinstance(body, dict):
        pause = body.get("retry_after_seconds") if isinstance(body, dict) else None
        # A whole number of seconds is the one thing an error takes from a response. Never text.
        whole = type(pause) is int and pause >= 0
        raise ServiceError(route, response.status_code, retry_after=pause if whole else None)
    return body


def read_queue(service_url: str, *, transport: httpx.BaseTransport | None = None) -> JsonObject:
    """The one read per run that has no task ID to send (S3)."""
    with httpx.Client(base_url=service_url, transport=transport, timeout=TIMEOUT_SECONDS) as http:
        return _read(http, "router", _QUEUE_ROUTE, _QUEUE_ROUTE, {})


class TaskGateway:
    """Every call for one task. Bound to the task and to the employee who raised it (§5.2)."""

    def __init__(
        self,
        service_url: str,
        task_id: str,
        employee_id: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not (_is_plain_segment(task_id) and _is_plain_segment(employee_id)):
            raise ScopeRefused
        self._task_id = task_id
        self._employee_id = employee_id
        self._listed: set[str] = set()
        self._http = httpx.Client(
            base_url=service_url, transport=transport, timeout=TIMEOUT_SECONDS, headers={"X-Task-Id": task_id}
        )

    def client(self, agent: Agent) -> "GatewayClient":
        if type(agent) is not str or agent not in _AGENTS:
            raise GatewayError("not an agent")
        return GatewayClient(agent, partial(self._get, agent))

    def _get(
        self, agent: Agent, route: GetRoute, given_id: str | None, query: Iterable[tuple[str, str]]
    ) -> JsonObject:
        # Exactly `str` and a known route: only then is its text safe to look up, format and name.
        if type(route) is not str or route not in GET_ROUTES:
            raise RouteRefused(agent, "GET")
        if route not in GET_ALLOWLIST.get(agent, frozenset()):
            raise RouteRefused(agent, "GET", route)
        segment = self._segment(route, given_id)
        params = self._params(route, query)
        path = _PLACEHOLDER.sub(segment, route) if segment else route
        body = _read(self._http, agent, route, path, params)
        if route in _LISTS_OWN_RECORDS:
            self._listed.update(_own_record_ids(body, self._employee_id))
        # The airlock (§5.4) goes here and only here. Every body an agent is given leaves by this return.
        return body

    def _params(self, route: GetRoute, query: Iterable[tuple[str, str]]) -> dict[str, str]:
        """Only keys the route takes, each once. The employee in a query comes from the binding."""
        takes = _QUERY_KEYS.get(route, frozenset())
        params: dict[str, str] = {}
        if type(query) is not tuple or any(type(pair) is not tuple or len(pair) != 2 for pair in query):
            raise ScopeRefused(route)
        for key, value in query:
            # Exactly `str`: the HTTP library sends a subclass as whatever its `__str__` returns.
            if type(key) is not str or type(value) is not str or key not in takes or key in params:
                raise ScopeRefused(route)
            params[key] = value
        if "employee_id" in takes:
            named = params.setdefault("employee_id", self._employee_id)
            if named != self._employee_id:
                raise ScopeRefused(route)
        return params

    def _segment(self, route: GetRoute, given_id: str | None) -> str | None:
        """What fills the route's placeholder. The employee and the task come from the binding."""
        if given_id is not None and type(given_id) is not str:
            raise ScopeRefused(route)
        if route in _EMPLOYEE_ROUTES:
            if given_id not in (None, self._employee_id):
                raise ScopeRefused(route)
            return self._employee_id
        if route == _TASK_ROUTE:
            if given_id not in (None, self._task_id):
                raise ScopeRefused(route)
            return self._task_id
        if route == _QUEUE_ROUTE:  # every employee's request: read once per run by read_queue(), never here
            raise ScopeRefused(route)
        if "{" not in route:
            if given_id is not None:
                raise ScopeRefused(route)
            return None
        if not _is_plain_segment(given_id):
            raise ScopeRefused(route)
        if route in _OWN_RECORDS and given_id not in self._listed:
            raise ScopeRefused(route)
        return given_id


class GatewayClient:
    """One agent's handle on a task's gateway: the ServiceReader of core/ports/service.py."""

    def __init__(
        self, agent: Agent, read: Callable[[GetRoute, str | None, Iterable[tuple[str, str]]], JsonObject]
    ) -> None:
        self._agent = agent
        self._read = read

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        return self._read(call.route, call.id, call.query)

    def post(self, path: str, body: JsonObject) -> NoReturn:
        """Reads only for now. The Liaison's and Submitter's POST routes arrive with the write path."""
        raise RouteRefused(self._agent, "POST")
