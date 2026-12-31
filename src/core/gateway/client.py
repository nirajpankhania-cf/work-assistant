"""The one module that talks to the company service (§2.3, §5.2, §5.5, §5.6).

Each agent reads through its own GatewayClient. The only POSTs are the Liaison's two, on `channel()`, and the
Submitter's five writes, on `record_writer()`. Only `core/write_boundary.py` may hold the writer (§5.1).
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import suppress
from functools import partial
from typing import Any, Literal, NamedTuple, NoReturn, get_args

import httpx
from pydantic import JsonValue

from core.contracts import (
    About,
    Agent,
    ContractError,
    Draft,
    ITDraft,
    Shape,
    TimesheetDraft,
    TravelDraft,
    WriteKind,
)
from core.gateway.airlock import OWN_WORDS, UNSCANNED, OrganizerTexts, Register, admit, cut_text
from core.gateway.secret_reader import SecretReader, names_in
from core.ports.employee_channel import ChannelClosed, Confirmed, DeclineReply
from core.ports.model import ModelPort
from core.ports.service import (
    GET_ROUTES,
    WRITE_ROUTES,
    AcknowledgmentLost,
    GetRoute,
    ServiceFailure,
    ServiceRead,
    WriteReceipt,
)
from core.ports.telemetry import Telemetry
from core.records import Answer
from core.telemetry.tracing import Tracing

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
    # The listings, and the two reads that tell the gateway which option a travel write may name (§5.5).
    "submitter": _OWN_LISTINGS | {"/v1/travel/quotes", "/v1/travel/requests/{id}/requote"},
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
    "/v1/employees/{id}/calendar",
}
_RECORD_ID_FIELDS = frozenset({"timesheet_id", "request_id", "ticket_id", "option_id", "event_id"})
_EMPLOYEE_ROUTE: GetRoute = "/v1/employees/{id}"
_MESSAGES_ROUTE: GetRoute = "/v1/employees/{id}/messages"
_QUESTIONS_ROUTE = "/v1/employees/{id}/questions"
_CONFIRMATIONS_ROUTE = "/v1/confirmations"
# The keys each write route reads (docs/API.md). Any other key is refused. Only a create names an employee.
_WRITE_KEYS: Mapping[WriteKind, frozenset[str]] = {
    "timesheet_create": frozenset({"employee_id", "week_start", "entries", "confirmation_id"}),
    "travel_create": frozenset(
        {
            "employee_id",
            "origin_city",
            "destination_city",
            "depart_date",
            "return_date",
            "option_id",
            "estimate_usd",
            "charge_code",
            "exception",
            "justification",
            "confirmation_id",
        }
    ),
    "travel_amend": frozenset(
        {"option_id", "estimate_usd", "exception", "justification", "confirmation_id", "charge_code"}
    ),
    "ticket_create": frozenset(
        {"employee_id", "ticket_type", "resource_id", "access_level", "queue", "summary", "confirmation_id"}
    ),
    "ticket_comment": frozenset({"text", "confirmation_id"}),
}
_DRAFTS: frozenset[type[Shape]] = frozenset({TimesheetDraft, TravelDraft, ITDraft})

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


def _address(employee: JsonObject) -> str | None:
    email = employee.get("email")
    return email if type(email) is str and email else None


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

    def __init__(self, route: str | None = None) -> None:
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
        self,
        route: str,
        status: int | None,
        kind: _Kind | None = None,
        retry_after: int | None = None,
        *,
        method: Literal["GET", "POST"] = "GET",
    ) -> None:
        super().__init__(f"{method} {route} failed with status {status}", kind or _kind(status), retry_after)
        self.route = route
        self.status = status


def _read(
    http: httpx.Client, agent: Agent, route: GetRoute, path: str, params: Mapping[str, str]
) -> tuple[int, JsonObject]:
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
    return response.status_code, body


def _has_only_keys(body: object, takes: frozenset[str]) -> bool:
    """Exactly a `dict` with exactly `str` keys, each one the route takes. The body is never changed."""
    return type(body) is dict and all(type(key) is str and key in takes for key in body)


class _Reply(NamedTuple):
    status: int
    body: JsonObject | None  # None: not a JSON object


# What a POST came to when no reply came back. "unsendable": JSON cannot carry the body.
# "timeout" and "unavailable": the request never left. "lost": it left, and may have been acted on.
_NoReply = Literal["unsendable", "timeout", "unavailable", "lost"]
# Measured with httpx 0.29 on loopback: only these prove the request never left the process.
# A peer that closed before reading and one that read every byte both raise ReadError,
# so any other error may follow a save.
_NEVER_LEFT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _post(http: httpx.Client, client: Agent, path: str, body: JsonObject) -> _Reply | _NoReply:
    """Sent exactly once: no retry and no redirect. The body is never logged or kept."""
    try:
        request = http.build_request("POST", path, json=body, headers={"X-Client": client})
    except (TypeError, ValueError, RecursionError):  # the encoder's error quotes the body, so it is dropped
        return "unsendable"
    try:
        response = http.send(request)
    except _NEVER_LEFT as refused:
        return "timeout" if isinstance(refused, httpx.TimeoutException) else "unavailable"
    except Exception:  # not only httpx's own: whatever stopped it, the request may have arrived
        return "lost"
    try:
        parsed = response.json()
    except (RecursionError, ValueError):
        parsed = None
    return _Reply(response.status_code, parsed if isinstance(parsed, dict) else None)


def _valid[T: Shape](shape: type[T], body: JsonObject | None) -> T | None:
    """The body read as the shape, or None. A refusal is dropped here and never chained onto an error."""
    try:
        return shape.model_validate(body)
    except ContractError:
        return None


def _answered(route: str, reply: _Reply | _NoReply) -> _Reply:
    """A reply from the employee's side, or why no answer will come."""
    if reply == "unsendable":
        raise ScopeRefused(route)
    if isinstance(reply, str) or reply.status >= 500:
        raise ChannelClosed("no_response")
    if reply.status == 429:
        raise ChannelClosed("cap_reached")
    return reply


def read_queue(service_url: str, *, transport: httpx.BaseTransport | None = None) -> JsonObject:
    """The one read per run that has no task ID to send (S3)."""
    with httpx.Client(base_url=service_url, transport=transport, timeout=TIMEOUT_SECONDS) as http:
        # Not one task's, so nothing is kept. A secret cut here is in no task's register: past this line only
        # the secret patterns could know it, and no agent is given it (D-57).
        _, body = _read(http, "router", _QUEUE_ROUTE, _QUEUE_ROUTE, {})
        return admit(_QUEUE_ROUTE, body, Register(), None)


class TaskGateway:
    """Every call for one task. Bound to the task and to the employee who raised it (§5.2)."""

    def __init__(
        self,
        service_url: str,
        task_id: str,
        employee_id: str,
        *,
        transport: httpx.BaseTransport | None = None,
        models: ModelPort | None = None,
    ) -> None:
        """`models` reads for the secrets that no pattern knows (M9). Without it the patterns work alone."""
        if not (_is_plain_segment(task_id) and _is_plain_segment(employee_id)):
            raise ScopeRefused
        self._task_id = task_id
        self._employee_id = employee_id
        self._listed: set[str] = set()
        self._own_address: str | None = None
        self._organizers = OrganizerTexts(employee_id)
        self.register = Register()  # what the airlock cut for this task, for the outbound scan
        self._names: set[str] = set()  # what the company lists call things, which M9 may not have cut
        self._reader = SecretReader(models) if models is not None else None
        self.telemetry: Telemetry = Tracing()  # keeps nothing, until the task puts its own here
        self._http = httpx.Client(
            base_url=service_url, transport=transport, timeout=TIMEOUT_SECONDS, headers={"X-Task-Id": task_id}
        )

    def client(self, agent: Agent) -> "GatewayClient":
        if type(agent) is not str or agent not in _AGENTS:
            raise GatewayError("not an agent")
        read = partial(self._get, agent)
        return (
            EvidenceClient(read, self._organizer_text) if agent == "evidence" else GatewayClient(agent, read)
        )

    def checked_request(self, task: Mapping[str, Any], saved: object = None) -> Mapping[str, Any]:
        """The queue's record of this task, with its text as any model may read it. The patterns have read it
        in `read_queue`, which has no register, and M9 reads it here.

        `saved`: the text as an earlier process kept it. It takes the place of the queue's, so no cut is lost
        when M9 is down now. The queue's is read first all the same, for what it adds to the register.
        """
        if not self._is_bound_employee(task.get("employee_id")):
            return task  # it names no employee, so it is never framed and no model gets it
        for text in dict.fromkeys(each for each in (task.get("utterance"), saved) if isinstance(each, str)):
            task = {**task, "utterance": self._read_for_secrets(text, by_employee=True)}
        return task

    def _organizer_text(self, msg_id: str) -> str | None:
        text = self._organizers.text(msg_id)
        return cut_text(text, self.register) if text is not None else None

    def channel(self) -> "EmployeeLine":
        return EmployeeLine(self._ask, self._confirm)

    def record_writer(self) -> "ServiceWriter":
        """Only core/write_boundary.py may hold one (§5.1). tests/arch/test_writer_holder.py enforces it."""
        return ServiceWriter(self._write)

    def _ask(self, about: About, question: str) -> Answer:
        if type(question) is not str or not self._is_own_subject(about):
            raise ScopeRefused(_QUESTIONS_ROUTE)
        path = _QUESTIONS_ROUTE.replace("{id}", self._employee_id)
        body = {"task_id": self._task_id, "about": {"type": about.type, "id": about.id}, "question": question}
        reply = _answered(_QUESTIONS_ROUTE, self._post("liaison", _QUESTIONS_ROUTE, path, body))
        answer = _valid(Answer, reply.body) if reply.status == 200 else None
        if answer is not None:
            return answer.model_copy(update={"text": self._said(answer.text)})
        raise ServiceError(_QUESTIONS_ROUTE, reply.status, method="POST")

    def _said(self, text: str) -> str:
        """What the employee said back, without its secrets."""
        return self._read_for_secrets(cut_text(text, self.register, by_employee=True), by_employee=True)

    def _confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        if not self._is_own_draft(draft):
            raise ScopeRefused(_CONFIRMATIONS_ROUTE)
        body = {"task_id": self._task_id, "draft": draft.model_dump(mode="json")}
        sent = self._post("liaison", _CONFIRMATIONS_ROUTE, _CONFIRMATIONS_ROUTE, body)
        reply = _answered(_CONFIRMATIONS_ROUTE, sent)
        if reply.status == 409 and reply.body is not None:
            # The employee's own words: into this reply once, and into no error, log or trace.
            comment = reply.body.get("comment")
            if type(comment) is not str:
                return DeclineReply(comment="")
            return DeclineReply(comment=self._said(comment))
        if reply.status == 201 and reply.body is not None:
            found = {
                "confirmation_id": reply.body.get("confirmation_id"),
                "service_hash": reply.body.get("material_hash"),
            }
            confirmed = _valid(Confirmed, found)
            if confirmed is not None:
                return confirmed
        raise ServiceError(_CONFIRMATIONS_ROUTE, reply.status, method="POST")

    def _write(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        # Exactly `str` and one of the five: an approve, book or grant route cannot be named (§5.6).
        if type(kind) is not str or kind not in WRITE_ROUTES:
            raise RouteRefused("submitter", "POST")
        route = WRITE_ROUTES[kind]
        if not self._is_own_write(kind, record_id, body):
            raise ScopeRefused(route)
        path = route.replace("{id}", record_id) if record_id is not None else route
        reply = self._post("submitter", route, path, body)
        if reply == "unsendable":
            raise ScopeRefused(route)
        if reply in ("timeout", "unavailable"):
            raise ServiceError(route, None, reply, method="POST")
        if isinstance(reply, str):
            raise AcknowledgmentLost  # it left and may have been saved: look it up, never resend (D-07)
        if 400 <= reply.status < 500:  # the service answers a 4xx before it saves anything
            raise ServiceError(route, reply.status, method="POST")
        found = reply.body or {}
        receipt = {"record_id": found.get("receipt"), "state": found.get("state")}
        written = _valid(WriteReceipt, receipt) if 200 <= reply.status < 300 else None
        if written is None:
            raise AcknowledgmentLost  # a 5xx, a 504 included, or no receipt: the same as no reply
        return written

    def _is_own_write(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> bool:
        """The record in the path, every key and the employee are the task's own (§5.2)."""
        takes = _WRITE_KEYS[kind]
        if not (self._is_own_target(WRITE_ROUTES[kind], record_id) and _has_only_keys(body, takes)):
            return False
        if "option_id" in body and not self._is_listed(body["option_id"]):
            return False  # the service does not check the owner of an option on an amendment
        return "employee_id" not in takes or self._is_bound_employee(body.get("employee_id"))

    def _is_own_target(self, route: str, record_id: str | None) -> bool:
        """A change names a record the employee's own listing produced. A new record names none."""
        if "{id}" in route:
            return _is_plain_segment(record_id) and self._is_listed(record_id)
        return record_id is None

    def _is_own_draft(self, draft: Draft) -> bool:
        """Exactly a draft, and exactly the bound employee's."""
        if type(draft) not in _DRAFTS or not self._is_bound_employee(draft.employee_id):
            return False
        if isinstance(draft, TravelDraft):
            return self._is_listed(draft.option_id) and self._is_listed(draft.request_id, or_empty=True)
        if isinstance(draft, ITDraft):
            return self._is_listed(draft.existing_ticket, or_empty=True)
        return True

    def _is_bound_employee(self, employee_id: object) -> bool:
        return type(employee_id) is str and employee_id == self._employee_id

    def _is_listed(self, record_id: object, *, or_empty: bool = False) -> bool:
        """An ID the employee's own listing produced. Exactly `str`: a subclass may serialize as another."""
        return type(record_id) is str and (record_id in self._listed or (or_empty and record_id == ""))

    def _is_own_subject(self, about: About) -> bool:
        """The bound task, or an event from the employee's own calendar. Exactly `str`, as in `_segment`."""
        if type(about) is not About or type(about.type) is not str or type(about.id) is not str:
            return False
        if about.type == "event":
            return about.id in self._listed
        return about.type == "task" and about.id == self._task_id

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
        body = self._read(agent, route, path, params)
        if route in _LISTS_OWN_RECORDS:
            self._listed.update(_own_record_ids(body, self._employee_id))
        if route == _EMPLOYEE_ROUTE:
            self._own_address = _address(body) or self._own_address
        elif route == _MESSAGES_ROUTE and body.get("messages") and self._own_address is None:
            # As the agent that reads them, and only if it may. Unread, every message is a third party's.
            with suppress(ServiceFailure):
                self._get(agent, _EMPLOYEE_ROUTE, None, ())
        # The airlock (§5.4). Every body an agent is given leaves by this return.
        admitted = admit(route, body, self.register, self._own_address)
        if agent == "evidence":
            self._organizers.keep(route, body, admitted)
            self._names |= names_in(route, body)
            if route not in UNSCANNED:
                admitted = self._read_for_secrets(admitted, by_employee=route in OWN_WORDS)
        return admitted

    def _read_for_secrets[ValueT](self, value: ValueT, *, by_employee: bool) -> ValueT:
        """M9, on what the patterns left. Never for a handle of the write path: there a record is compared
        with the draft after a lost reply (D-07)."""
        if self._reader is None:
            return value
        cut: ValueT = self._reader.cut(value, self.register, self._names, by_employee=by_employee)
        return cut

    def _read(self, agent: Agent, route: GetRoute, path: str, params: Mapping[str, str]) -> JsonObject:
        """The read, with its span. The path and the query hold IDs, so the span names the route."""
        with self.telemetry.span("http", route) as span:
            span.set({"http.request.method": "GET", "http.route": route, "assistant.x_client": agent})
            try:
                status, body = _read(self._http, agent, route, path, params)
            except ServiceError as failed:
                span.set({"assistant.error_kind": failed.kind})
                if failed.status is not None:
                    span.set({"http.response.status_code": failed.status})
                raise
            span.set({"http.response.status_code": status})
            return body

    def _post(self, agent: Agent, route: str, path: str, body: JsonObject) -> _Reply | _NoReply:
        """The one send, with its span. The span holds nothing of the body or of the reply."""
        with self.telemetry.span("http", route) as span:
            span.set({"http.request.method": "POST", "http.route": route, "assistant.x_client": agent})
            reply = _post(self._http, agent, path, body)
            if isinstance(reply, str):
                span.set({"assistant.error_kind": reply})
            else:
                span.set({"http.response.status_code": reply.status})
            return reply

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
        """A reader never posts. The Liaison's and the Submitter's POSTs are on their own handles."""
        raise RouteRefused(self._agent, "POST")


class EvidenceClient(GatewayClient):
    """The Evidence agent's handle. It alone can ask for an organizer's text, for M3 (§5.3)."""

    def __init__(
        self,
        read: Callable[[GetRoute, str | None, Iterable[tuple[str, str]]], JsonObject],
        organizer_text: Callable[[str], str | None],
    ) -> None:
        super().__init__("evidence", read)
        self._organizer_text = organizer_text

    def organizer_text(self, msg_id: str) -> str | None:
        """None: withheld. The text goes to M3 and is never stored, logged or quoted."""
        return self._organizer_text(msg_id)


class EmployeeLine:
    """The Liaison's handle on a task's gateway: the EmployeeChannel of core/ports/employee_channel.py."""

    def __init__(
        self, ask: Callable[[About, str], Answer], confirm: Callable[[Draft], Confirmed | DeclineReply]
    ) -> None:
        self._ask = ask
        self._confirm = confirm

    def ask(self, about: About, question: str) -> Answer:
        return self._ask(about, question)

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        return self._confirm(draft)


class ServiceWriter:
    """The Submitter's handle on a task's gateway: the RecordWriter of core/ports/service.py."""

    def __init__(self, post: Callable[[WriteKind, str | None, dict[str, JsonValue]], WriteReceipt]) -> None:
        self._post = post

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        return self._post(kind, record_id, body)
