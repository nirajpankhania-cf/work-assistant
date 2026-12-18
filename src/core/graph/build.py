"""Fills the evidence graph from the company service (§3.1, §3.2).

The builder reads through the gateway and writes through the store. It strips nothing: what it is given
has passed the airlock (§5.4), and a record that has not is refused by its shape.
"""

import json
import re
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Set
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import takewhile
from typing import Any, ClassVar, Literal

from core.contracts import ContractError, Id, Shape, Text
from core.ports.graph_store import Edge, GraphStore, Node, NodeType, TaskGraph, UnknownNode
from core.ports.service import GetRoute, ServiceFailure, ServiceRead, ServiceReader
from core.records import (
    Assignment,
    CalendarEvent,
    City,
    Client,
    Code,
    Employee,
    Grant,
    Group,
    Message,
    Note,
    PreferenceNote,
    Project,
    Record,
    Resource,
    Task,
    Ticket,
    Timesheet,
    TravelRequest,
    raw_text,
)

Received = Mapping[str, Any]
Item = Node | Edge
CityIds = Mapping[str, str]  # a city's name to its ID. Records name a city, the graph links to its node.


class Reference(Shape):
    """What a task load needs from the reference load. Holding one shows the reference scope is loaded."""

    city_ids: dict[str, str]
    unread_policies: tuple[str, ...] = ()  # status "unknown": never in force, shown by the doctor (D-43)


class ReadFailed(Shape):
    """A read gave no record, so the load ended and stored nothing. The caller decides what happens next."""

    route: GetRoute
    kind: Literal["not_found", "unavailable", "timeout", "refused", "bad_shape"]
    retry_after: int | None = None


class Loaded(Shape):
    """The load is in the graph, whole."""

    own_nodes: int
    reference_nodes: int


class _Stopped(Exception):
    def __init__(self, failed: ReadFailed) -> None:
        super().__init__(failed.kind)
        self.failed = failed


class RecordRefused(Exception):
    """A record did not fit its shape, so nothing of that load was stored (§5.4).

    Carries the route and the shape's name. Never a field of the record: it may be the private
    detail that the shape refused.
    """

    def __init__(self, route: GetRoute, shape: str) -> None:
        super().__init__(f"a {shape} from {route} was refused")
        self.route, self.shape = route, shape


class _Unfit(Exception):
    def __init__(self, shape: str) -> None:
        super().__init__(shape)
        self.shape = shape


def _typed[RecordT: Record](shape: type[RecordT], record: Received) -> RecordT:
    try:
        # Through JSON, so a date in the record is read as a date.
        return shape.model_validate_json(json.dumps(record))
    except ContractError:
        pass
    raise _Unfit(shape.__name__)  # outside the handler, so nothing about the record is chained on


def _typed_row[RecordT: Record](route: GetRoute, shape: type[RecordT], row: object) -> RecordT:
    """A list row that is read and not stored. One that does not fit ends the load, like a stored one."""
    try:
        if isinstance(row, Mapping):
            return _typed(shape, row)
    except _Unfit:
        pass
    raise RecordRefused(route, shape.__name__)


def _node(node_type: NodeType, node_id: str, typed: Record, record: Received, quotable: bool = True) -> Node:
    """Props hold what the shape holds, so a field the shape refuses or ignores never reaches them.

    `raw` is the record as received, the string a citation quotes (S5). A record that is never quoted
    stores none (§5.4).
    """
    raw = raw_text(record) if quotable else None
    return Node(id=node_id, type=node_type, props=typed.model_dump(mode="json"), raw=raw)


def _city(record: Received, _cities: CityIds) -> Iterable[Item]:
    city = _typed(City, record)
    yield _node("City", city.city_id, city, record)


def _client(record: Received, cities: CityIds) -> Iterable[Item]:
    client = _typed(Client, record)
    yield _node("Client", client.client_id, client, record)
    if client.site.city in cities:
        yield Edge(src=client.client_id, type="SITE_IN", dst=cities[client.site.city])


def _alias(owner_id: str, text: str) -> Iterable[Item]:
    """A former name is not a record, so it has no raw text. One name shared by two owners is one node."""
    yield Node(id=f"alias:{text}", type="Alias", props={"text": text})
    yield Edge(src=owner_id, type="ALSO_KNOWN_AS", dst=f"alias:{text}")


def _project(record: Received, _cities: CityIds) -> Iterable[Item]:
    project = _typed(Project, record)
    yield _node("Project", project.project_id, project, record)
    yield Edge(src=project.project_id, type="FOR_CLIENT", dst=project.client_id)
    for text in project.aliases:
        yield from _alias(project.project_id, text)


def _code(record: Received, _cities: CityIds) -> Iterable[Item]:
    code = _typed(Code, record)
    yield _node("Code", code.code, code, record)
    if code.project_id is not None:
        yield Edge(src=code.code, type="FUNDS", dst=code.project_id)
    if code.successor is not None:
        yield Edge(src=code.code, type="SUCCEEDED_BY", dst=code.successor)


def _task(record: Received, task_id: str) -> Iterable[Item]:
    task = _typed(Task, record)
    if task.task_id != task_id:
        raise _Unfit(Task.__name__)  # another task's request must not land in this task's scope (§5.2)
    yield _node("Task", task.task_id, task, record)
    yield Edge(src=task.task_id, type="RAISED_BY", dst=task.employee_id)


def _employee(record: Received, cities: CityIds) -> Iterable[Item]:
    employee = _typed(Employee, record)
    yield _node("Employee", employee.employee_id, employee, record)
    if employee.home_office in cities:
        yield Edge(src=employee.employee_id, type="BASED_IN", dst=cities[employee.home_office])


def _assignment(record: Received, employee_id: str) -> Iterable[Item]:
    assignment = _typed(Assignment, record)
    yield _node("Assignment", assignment.assignment_id, assignment, record)
    yield Edge(
        src=employee_id,
        type="ASSIGNED_TO",
        dst=assignment.project_id,
        valid_from=assignment.start,
        valid_to=assignment.end,
        props={"assignment_id": assignment.assignment_id},
    )


def _grant(record: Received, employee_id: str) -> Iterable[Item]:
    grant = _typed(Grant, record)
    yield _node("Grant", grant.grant_id, grant, record)
    yield Edge(
        src=employee_id,
        type="GRANTS",
        dst=grant.resource_id,
        props={"level": grant.level, "grant_id": grant.grant_id},
    )


def _group(record: Received, asked_for: str) -> Iterable[Item]:
    group = _typed(Group, record)
    if group.group_id != asked_for:
        raise _Unfit(Group.__name__)  # the employee's edge names the group asked for, so its grants must too
    yield _node("Group", group.group_id, group, record)
    for parent in group.member_of:
        yield Edge(src=group.group_id, type="MEMBER_OF", dst=parent)
    for grant in group.grants:
        yield Edge(src=group.group_id, type="GRANTS", dst=grant.resource_id, props={"level": grant.level})


def _preference(record: Received) -> Iterable[Item]:
    preference = _typed(PreferenceNote, record)
    yield _node("Preference", preference.source_id, preference, record)


def _timesheet(record: Received, _cities: CityIds) -> Iterable[Item]:
    sheet = _typed(Timesheet, record)
    yield _node("Timesheet", sheet.timesheet_id, sheet, record)


def _travel_request(record: Received, cities: CityIds) -> Iterable[Item]:
    request = _typed(TravelRequest, record)
    yield _node("TravelRequest", request.request_id, request, record)
    yield Edge(src=request.request_id, type="CHARGED_TO", dst=request.charge_code)
    if request.destination_city in cities:
        yield Edge(src=request.request_id, type="TO_CITY", dst=cities[request.destination_city])


def _ticket(record: Received, _cities: CityIds) -> Iterable[Item]:
    ticket = _typed(Ticket, record)
    yield _node("Ticket", ticket.ticket_id, ticket, record)
    yield Edge(src=ticket.ticket_id, type="ABOUT", dst=ticket.resource_id)


def _event(record: Received) -> Iterable[Item]:
    event = _typed(CalendarEvent, record)
    yield _node("CalendarEvent", event.event_id, event, record, quotable=not event.private)


def _note(record: Received) -> Iterable[Item]:
    note = _typed(Note, record)
    node = _node("Note", note.note_id, note, record)
    # The notes route returns the employee's own work notes, so the author is set here, by code (§5.3).
    yield node.model_copy(update={"props": {**node.props, "author_role": "employee"}})


def _message(record: Received) -> Iterable[Item]:
    message = _typed(Message, record)
    yield _node("Message", message.msg_id, message, record, quotable=message.author_role == "employee")


def _resource(record: Received) -> Iterable[Item]:
    resource = _typed(Resource, record)
    yield _node("Resource", resource.resource_id, resource, record)
    for text in resource.aliases:
        yield from _alias(resource.resource_id, text)
    if resource.project_id is not None:
        yield Edge(src=resource.resource_id, type="BELONGS_TO", dst=resource.project_id)
    for period in resource.owner_history:
        # Q4 reads the date from the edge and the queue from its props (v_owner, §3.3).
        yield Edge(
            src=resource.resource_id,
            type="OWNED_BY",
            dst=period.owner_id,
            valid_from=period.effective,
            props={"queue": period.queue},
        )


class _PolicyListed(Record):
    """A row of the policy list. records.py has no shape for a policy: the service serves it as text."""

    known_unused: ClassVar[frozenset[str]] = frozenset({"title"})

    policy_id: Id


class _PolicyText(Record):
    policy_id: Id
    text: Text


PolicyStatus = Literal["in_force", "not_yet_in_force", "superseded", "out_of_scope", "unknown"]


class PolicyHeader(Shape):
    """What code reads from a policy's header (§2.4, D-43). It is also the Policy node's props.

    Local to the builder: records.py has no shape for a policy, because the service serves one as text.
    """

    status: PolicyStatus
    effective: date | None
    replaces: tuple[str, ...]


# Read anywhere in the title and in the sentences under it. One of these settles it: not in force.
_ENDED = re.compile(
    r"\b(?:superseded|replaced|withdrawn|retired|archived|obsolete|expired|rescinded|revoked|repealed"
    r"|deprecated|legacy|former|inactive|cancell?ed|historical|lapsed|no longer|kept for reference)\b",
    re.IGNORECASE,
)
_OUT_OF_SCOPE = re.compile(
    r"\b(?:out of scope|out-of-scope|not in scope|outside (?:the )?scope)\b", re.IGNORECASE
)
# A title that holds one of these is of a policy not yet agreed.
_NOT_AGREED = re.compile(r"\b(?:draft|proposed|proposal|pending|consultation|for comment)\b", re.IGNORECASE)
# A word that limits, ends, delays or negates. A sentence that holds one is not understood: it proves nothing.
_HEDGE = re.compile(
    r"\b(?:no|not|only|except|excluding|outside|never|none|nobody|zero|unless|until|before|after|once|yet"
    r"|if|when|upon|subject|provided|pending|draft|proposed|suspended)\b",
    re.IGNORECASE,
)
# The three sentences a policy in force may have under its title, each matched whole.
_EFFECTIVE = re.compile(
    r"(?:effective|in force|in effect|valid)(?: from| on| as of| since)?:? (?P<day>.+)", re.IGNORECASE
)
_REPLACES = re.compile(r"(?:replaces|supersedes):? (?P<ids>.+)", re.IGNORECASE)
_APPLIES = re.compile(r"applies to \D+", re.IGNORECASE)  # no digit: a date in it would be a limit
_AN_ID = re.compile(r"(?=.*[\d-])[\w.-]+")
_ORDINAL = re.compile(r"(?<=\d)(?:st|nd|rd|th)\b", re.IGNORECASE)
_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%B %d, %Y", "%d %b %Y", "%b %d, %Y")


def _a_date(text: str) -> date | None:
    for form in _DATE_FORMATS:
        try:
            return datetime.strptime(_ORDINAL.sub("", text), form).date()
        except ValueError:
            continue
    return None


def _header(text: str) -> tuple[str, list[str]]:
    """The title line, and the sentences under it up to the first blank line."""
    lines = text.splitlines()
    under = " ".join(takewhile(str.strip, lines[1:]))
    sentences = [s.strip().rstrip(".") for s in re.split(r"(?<=\.)\s+", under) if s.strip()]
    return (lines[0] if lines else ""), sentences


def _own_header(text: str, served: Set[str], on: date | None) -> PolicyHeader:
    """What the policy's own header says. Whether another policy replaces it is not known here.

    In force needs proof: a date, and every sentence under the title understood. Anything less is unknown.
    """
    title, sentences = _header(text)
    effective: date | None = None
    replaces: list[str] = []
    understood = not _NOT_AGREED.search(title)
    ended = bool(_ENDED.search(title))
    out_of_scope = False
    for sentence in sentences:
        named = _REPLACES.fullmatch(sentence)
        words = [word.strip(".,;()") for word in named["ids"].split()] if named else []
        replaces += sorted(set(words) & served)
        # A sentence about the policy this one replaces says nothing of this one's own end.
        ended = ended or (named is None and bool(_ENDED.search(sentence)))
        out_of_scope = out_of_scope or bool(_OUT_OF_SCOPE.search(sentence))
        dated = _EFFECTIVE.fullmatch(sentence)
        if dated and (day := _a_date(dated["day"])):
            effective = day
        elif dated or _HEDGE.search(sentence):
            understood = False
        elif named:
            understood = understood and all(word == "and" or _AN_ID.fullmatch(word) for word in words)
        elif not _APPLIES.fullmatch(sentence):
            understood = False
    status: PolicyStatus = "unknown"
    if ended:
        status = "superseded"
    elif out_of_scope:
        status = "out_of_scope"
    elif understood and effective is not None:
        status = "not_yet_in_force" if on is not None and effective > on else "in_force"
    return PolicyHeader(status=status, effective=effective, replaces=tuple(replaces))


def policy_headers(texts: Mapping[str, str], on: date | None = None) -> dict[str, PolicyHeader]:
    """Each served policy's header, by policy ID. Pure: the texts and the day in, the headers out.

    `on` is the day the run works for. A policy that takes effect after it is not yet in force. With no
    day, no date is compared. Only a policy in force retires the policies it names. One whose header
    cannot be read leaves them unknown, because whether they still hold cannot be told.
    """
    own = {policy_id: _own_header(text, texts.keys(), on) for policy_id, text in texts.items()}
    named_by: dict[PolicyStatus, set[str]] = {"in_force": set(), "unknown": set()}
    for policy_id, header in own.items():
        if header.status in named_by:
            named_by[header.status] |= set(header.replaces) - {policy_id}
    headers = dict(own)
    for policy_id in named_by["unknown"]:
        if own[policy_id].status == "in_force":
            headers[policy_id] = own[policy_id].model_copy(update={"status": "unknown"})
    for policy_id in named_by["in_force"]:
        headers[policy_id] = own[policy_id].model_copy(update={"status": "superseded"})
    return headers


# Each reference list (§3.2): its route, the key its rows sit under, and what a row becomes.
_REFERENCE_LISTS: tuple[tuple[GetRoute, str, Callable[[Received, CityIds], Iterable[Item]]], ...] = (
    ("/v1/cities", "cities", _city),
    ("/v1/clients", "clients", _client),
    ("/v1/projects", "projects", _project),
    ("/v1/codes", "codes", _code),
)

# The employee's records in the systems of record: the listing, its key, and what a row becomes.
_OWN_LISTINGS: tuple[tuple[GetRoute, str, Callable[[Received, CityIds], Iterable[Item]]], ...] = (
    ("/v1/timesheets", "timesheets", _timesheet),
    ("/v1/travel/requests", "requests", _travel_request),
    ("/v1/it/tickets", "tickets", _ticket),
)

Source = Literal["calendar", "notes", "messages"]
# What the employee wrote and received (§3.2): the route, its key, and what a row becomes.
_SOURCES: Mapping[Source, tuple[GetRoute, str, Callable[[Received], Iterable[Item]]]] = {
    "calendar": ("/v1/employees/{id}/calendar", "events", _event),
    "notes": ("/v1/employees/{id}/notes", "notes", _note),
    "messages": ("/v1/employees/{id}/messages", "messages", _message),
}


def _listed(route: GetRoute, body: Received, key: str) -> list[Any]:
    """The list a reply holds under `key`. A reply without it is a failed read, not an empty list."""
    rows = body.get(key)
    if not isinstance(rows, list):
        raise _Stopped(ReadFailed(route=route, kind="bad_shape"))
    return rows


def _holds(graph: TaskGraph, node_id: str) -> bool:
    try:
        graph.node(node_id)
    except UnknownNode:
        return False
    return True


@dataclass
class _Staged:
    """What one load will store, held back until every read and every check of that load has passed."""

    reference: list[Item] = field(default_factory=list)  # company records, shared by the run
    own: list[Item] = field(default_factory=list)  # the employee's records, in the task's scope


class GraphBuilder:
    """One task's loader. The reader is bound to that task, so every read carries its ID (S3)."""

    def __init__(
        self,
        reader: ServiceReader,
        store: GraphStore,
        task_id: str,
        employee_id: str,
        policy_reader: ServiceReader | None = None,
    ) -> None:
        """`policy_reader` is a handle of the same task that may read the policy routes (§2.3)."""
        self._reader = reader
        self._policy_reader = policy_reader or reader
        self._store = store
        self._task_id = task_id
        self._employee_id = employee_id

    def load_reference(self, on: date | None = None) -> Reference | ReadFailed:
        """Once per run, by the first task (§3.2).

        `on` is the day the run works for, which the caller picks. A policy that takes effect after it
        is not yet in force. The builder reads no clock.
        """
        try:
            staged, reference = self._reference_scope(on)
        except _Stopped as stopped:
            return stopped.failed
        self._store_all(staged)
        return reference

    def _reference_scope(self, on: date | None) -> tuple[_Staged, Reference]:
        staged = _Staged()
        cities: dict[str, str] = {}
        for route, key, items in _REFERENCE_LISTS:  # cities first: the lists after it name a city
            for record in self._rows(ServiceRead(route=route), key):
                staged.reference += self._checked(route, items, record, cities)
            if route == "/v1/cities":
                cities = {
                    str(node.props["city"]): node.id for node in staged.reference if isinstance(node, Node)
                }
        policies = self._policies(on)
        staged.reference += policies
        unread = tuple(node.id for node in policies if node.props["status"] == "unknown")
        return staged, Reference(city_ids=cities, unread_policies=unread)

    def _policies(self, on: date | None) -> list[Node]:
        """Every served policy, in full (§3.2). The list gives the IDs and each text is its own read."""
        listing: GetRoute = "/v1/policies"
        route: GetRoute = "/v1/policies/{id}"
        texts: dict[str, str] = {}
        read = self._policy_reader
        for row in _listed(listing, self._read(ServiceRead(route=listing), read), "policies"):
            policy_id = _typed_row(listing, _PolicyListed, row).policy_id
            policy = _typed_row(route, _PolicyText, self._read(ServiceRead(route=route, id=policy_id), read))
            if policy.policy_id != policy_id:
                raise RecordRefused(route, "another policy than the one asked for")
            texts[policy_id] = policy.text
        # `raw` is the text alone: the checker accepts a quote from a policy's text, not from its record.
        return [
            Node(id=policy_id, type="Policy", props=header.model_dump(mode="json"), raw=texts[policy_id])
            for policy_id, header in policy_headers(texts, on).items()
        ]

    def load_task(self, task: Received, reference: Reference) -> Loaded | ReadFailed:
        """`task` is the request as the queue gave it. No agent that may hold this reader may read it."""
        try:
            return self._store_all(self._task_scope(task, reference))
        except _Stopped as stopped:
            return stopped.failed

    def _task_scope(self, task: Received, reference: Reference) -> _Staged:
        staged = _Staged()
        staged.own += self._checked("/v1/tasks/{task_id}", _task, task, self._task_id)
        route: GetRoute = "/v1/employees/{id}"
        employee = self._read(ServiceRead(route=route, id=self._employee_id))
        staged.reference += self._checked(route, _employee, employee, reference.city_ids)
        route = "/v1/employees/{id}/assignments"
        for record in self._rows(ServiceRead(route=route, id=self._employee_id), "assignments"):
            staged.own += self._checked(route, _assignment, record, self._employee_id)
        route = "/v1/employees/{id}/access"
        access = self._read(ServiceRead(route=route, id=self._employee_id))
        for record in _listed(route, access, "direct_grants"):
            staged.own += self._checked(route, _grant, record, self._employee_id)
        direct = _listed(route, access, "groups")
        if not all(isinstance(group_id, str) and group_id for group_id in direct):
            raise _Stopped(ReadFailed(route=route, kind="bad_shape"))
        staged.own += [Edge(src=self._employee_id, type="MEMBER_OF", dst=group_id) for group_id in direct]
        staged.reference += self._groups_upward(direct)
        staged.own += self._preference()
        for route, key, items in _OWN_LISTINGS:
            for record in self._rows(
                ServiceRead(route=route, query=(("employee_id", self._employee_id),)), key
            ):
                staged.own += self._checked(route, items, record, reference.city_ids)
        return staged

    def load_window(
        self, first: date, last: date, sources: tuple[Source, ...] = ("calendar", "notes", "messages")
    ) -> Loaded | ReadFailed:
        """The caller picks the days and the sources (§3.2). The builder reads no clock."""
        try:
            return self._store_all(self._window(first, last, sources))
        except _Stopped as stopped:
            return stopped.failed

    def _window(self, first: date, last: date, sources: tuple[Source, ...]) -> _Staged:
        staged = _Staged()
        query = (("from", first.isoformat()), ("to", last.isoformat()))
        for route, key, items in (_SOURCES[source] for source in sources):
            for record in self._rows(ServiceRead(route=route, id=self._employee_id, query=query), key):
                staged.own += self._checked(route, items, record)
        return staged

    def store_resource(self, record: Received) -> Loaded:
        """A resource as a search returned it (§3.2). A company record, so every task of the run sees it.

        The search is the caller's. Storing the same resource again changes nothing.
        """
        found = self._checked("/v1/resources", _resource, record)
        owners = dict.fromkeys(
            item.dst for item in found if isinstance(item, Edge) and item.type == "OWNED_BY"
        )
        graph = self._store.task(self._task_id, self._employee_id)
        # An owner is an Employee by ID only (§3.1). A put replaces a node, so an employee whose
        # record is already in the graph is left alone.
        found += [
            Node(id=owner, type="Employee", props={"employee_id": owner})
            for owner in owners
            if not _holds(graph, owner)
        ]
        return self._store_all(_Staged(reference=found))

    def _preference(self) -> list[Item]:
        route: GetRoute = "/v1/employees/{id}/preferences"
        try:
            record = self._read(ServiceRead(route=route, id=self._employee_id))
        except _Stopped as stopped:
            # The service answers "not found" for an employee who has written no preferences.
            if stopped.failed.kind == "not_found":
                return []
            raise
        return self._checked(route, _preference, record)

    def _groups_upward(self, direct: list[str]) -> list[Item]:
        """Each group the employee is in, directly or through nesting, read once (§3.2).

        Breadth-first with a visited set, so any depth and any cycle end.
        """
        route: GetRoute = "/v1/groups/{id}"
        found: list[Item] = []
        waiting, seen = deque(dict.fromkeys(direct)), set(direct)
        while waiting:
            group_id = waiting.popleft()
            group = self._checked(route, _group, self._read(ServiceRead(route=route, id=group_id)), group_id)
            parents = [item.dst for item in group if isinstance(item, Edge) and item.type == "MEMBER_OF"]
            waiting += [parent for parent in dict.fromkeys(parents) if parent not in seen]
            seen |= set(parents)
            found += group
        return found

    def _store_all(self, staged: _Staged) -> Loaded:
        """Reached only when every read and every check of the load has passed."""
        graph = self._store.task(self._task_id, self._employee_id)  # first: if it fails, nothing is put
        for item in staged.reference:
            self._store.put_reference(item)
        for item in staged.own:
            graph.put_node(item) if isinstance(item, Node) else graph.put_edge(item)
        return Loaded(
            own_nodes=sum(isinstance(item, Node) for item in staged.own),
            reference_nodes=sum(isinstance(item, Node) for item in staged.reference),
        )

    def _rows(self, call: ServiceRead, key: str) -> list[Any]:
        body = self._read(call)
        if body.get("employee_id", self._employee_id) != self._employee_id:
            raise RecordRefused(call.route, "reply for another employee")
        return _listed(call.route, body, key)

    def _checked[*Extra](
        self,
        route: GetRoute,
        items: Callable[[Received, *Extra], Iterable[Item]],
        record: Received,
        *extra: *Extra,
    ) -> list[Item]:
        """What one record becomes, or RecordRefused for the route it came from.

        A record that names an owner must name this task's employee (§5.2).
        """
        owner = record.get("employee_id", self._employee_id) if isinstance(record, Mapping) else None
        if owner != self._employee_id:
            raise RecordRefused(route, "record of another employee")
        try:
            return list(items(record, *extra))
        except _Unfit as unfit:
            shape = unfit.shape
        raise RecordRefused(route, shape)

    def _read(self, call: ServiceRead, reader: ServiceReader | None = None) -> Received:
        try:
            return (reader or self._reader).read(call)
        except ServiceFailure as failure:
            failed = ReadFailed(route=call.route, kind=failure.kind, retry_after=failure.retry_after)
        # Raised outside the handler, so the failure and whatever it holds is not chained on.
        raise _Stopped(failed)
