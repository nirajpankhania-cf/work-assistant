"""The loader that fills the graph from the company service (§3.1, §3.2), on a real store in a temp folder.

The reader is scripted. Unless a test says otherwise it sits behind the stand-in for the airlock.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core.graph.build import GraphBuilder, Loaded, ReadFailed, RecordRefused, Reference
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import (
    ChargeCode,
    EffectiveAccess,
    OpenEntries,
    OpenTicket,
    PendingTrip,
    Query,
    WeekTimesheet,
)
from core.ports.service import ServiceFailure, ServiceRead, ServiceReader
from core.records import raw_text
from tests.graph import service as s
from tests.graph.conftest import AllEdges, AllNodes


def _builder(store: SqliteGraphStore, reader: ServiceReader | None = None) -> GraphBuilder:
    return GraphBuilder(reader or s.after_the_airlock(), store, s.TASK_ID, s.EMPLOYEE_ID)


# ---------- reference scope ----------


def test_load_reference_stores_a_city_with_its_raw_text_for_every_task(store: SqliteGraphStore) -> None:
    _builder(store).load_reference()

    city = store.task(s.OTHER_TASK_ID, s.EMPLOYEE_ID).node("CITY-AUS")
    assert (city.type, city.props["tier"], city.raw) == ("City", 2, raw_text(s.AUSTIN))


def test_load_reference_links_a_client_to_the_city_its_site_names(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_reference()

    _, edges = s.rows(graph_path)
    assert ("ref", "CL-D01", "SITE_IN", "CITY-DFW", None, None, "{}") in edges


def test_load_reference_links_a_project_to_its_client_and_to_each_former_name(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_reference()

    _, edges = s.rows(graph_path)
    assert [(dst, kind) for scope, src, kind, dst, *_ in edges if src == "PRJ-D01"] == [
        ("alias:Phase One build", "ALSO_KNOWN_AS"),
        ("CL-D01", "FOR_CLIENT"),
    ]


def test_load_reference_stores_a_former_name_as_an_alias_node_with_its_text(store: SqliteGraphStore) -> None:
    _builder(store).load_reference()

    alias = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("alias:Phase One build")
    assert (alias.type, alias.props, alias.raw) == ("Alias", {"text": "Phase One build"}, None)


def test_load_reference_links_a_code_to_the_project_it_funds_and_to_its_successor(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_reference()

    _, edges = s.rows(graph_path)
    assert [(kind, dst) for scope, src, kind, dst, *_ in edges if src == "MEA-DEL-01"] == [
        ("FUNDS", "PRJ-D01"),
        ("SUCCEEDED_BY", "MEA-DEL-02"),
    ]


def test_load_reference_gives_a_code_that_funds_no_project_no_funds_edge(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_reference()

    _, edges = s.rows(graph_path)
    assert [edge for edge in edges if edge[1] == "INT-ADM"] == []


def test_load_reference_returns_the_city_ids_by_name(store: SqliteGraphStore) -> None:
    reference = _builder(store).load_reference()

    assert reference == Reference(city_ids={"Austin": "CITY-AUS", "Dallas": "CITY-DFW"})


def test_load_reference_with_a_read_that_fails_returns_the_route_and_the_kind_of_failure(
    store: SqliteGraphStore,
) -> None:
    replies = s.REPLIES | {s.read("/v1/codes"): ServiceFailure("unavailable", retry_after=3)}

    result = _builder(store, s.after_the_airlock(replies)).load_reference()

    assert result == ReadFailed(route="/v1/codes", kind="unavailable", retry_after=3)


def test_load_reference_with_a_read_that_fails_leaves_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    replies = s.REPLIES | {s.read("/v1/codes"): ServiceFailure("unavailable")}

    _builder(store, s.after_the_airlock(replies)).load_reference()

    assert s.rows(graph_path) == ([], [])


def test_load_reference_with_a_record_its_shape_refuses_raises_record_refused_naming_route_and_shape(
    store: SqliteGraphStore,
) -> None:
    replies = s.REPLIES | {s.read("/v1/cities"): {"cities": [s.AUSTIN, {**s.DALLAS, "tier": "two"}]}}

    with pytest.raises(RecordRefused) as refused:
        _builder(store, s.after_the_airlock(replies)).load_reference()

    assert (refused.value.route, refused.value.shape, str(refused.value)) == (
        "/v1/cities",
        "City",
        "a City from /v1/cities was refused",
    )


@pytest.mark.parametrize(
    "body",
    [{}, {"cities": None}, {"cities": {"CITY-AUS": s.AUSTIN}}],
    ids=["no list", "null list", "an object where the list should be"],
)
def test_load_reference_with_a_reply_that_lacks_its_list_returns_a_bad_shape_failure(
    store: SqliteGraphStore, body: s.Json
) -> None:
    replies = s.REPLIES | {s.read("/v1/cities"): body}

    result = _builder(store, s.after_the_airlock(replies)).load_reference()

    assert result == ReadFailed(route="/v1/cities", kind="bad_shape")


# ---------- task scope ----------


def _loaded(store: SqliteGraphStore, reader: ServiceReader | None = None) -> GraphBuilder:
    """A builder whose reference scope is in the graph."""
    builder = _builder(store, reader)
    builder.load_reference()
    return builder


REFERENCE = Reference(city_ids={"Austin": "CITY-AUS", "Dallas": "CITY-DFW"})


def test_load_task_stores_the_task_with_its_raw_text_in_its_own_scope(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    nodes, _ = s.rows(graph_path)
    assert [(scope, kind, raw) for scope, node_id, kind, _, raw in nodes if node_id == s.TASK_ID] == [
        (s.TASK_ID, "Task", raw_text(s.TASK))
    ]


@pytest.mark.parametrize(
    "task",
    [s.OTHER_TASK, {**s.TASK, "employee_id": "E-D006"}, {**s.TASK, "utterance": ""}],
    ids=["another task", "another employee", "no request text"],
)
def test_load_task_given_a_task_that_is_not_the_one_it_is_bound_to_raises_record_refused(
    store: SqliteGraphStore, task: s.Json
) -> None:
    with pytest.raises(RecordRefused):
        _builder(store).load_task(task, REFERENCE)


def test_load_task_stores_the_employee_as_a_company_record_based_in_the_home_office_city(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    nodes, edges = s.rows(graph_path)
    assert ("ref", s.EMPLOYEE_ID, "Employee", raw_text(s.EMPLOYEE)) in [
        (n[0], n[1], n[2], n[4]) for n in nodes
    ]
    assert ("ref", s.EMPLOYEE_ID, "BASED_IN", "CITY-AUS", None, None, "{}") in edges


def test_load_task_stores_an_assignment_and_its_dated_edge_from_the_employee_to_the_project(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    nodes, edges = s.rows(graph_path)
    assert (s.TASK_ID, "AS-D001", "Assignment", raw_text(s.ASSIGNMENT)) in [
        (n[0], n[1], n[2], n[4]) for n in nodes
    ]
    assert (
        s.TASK_ID,
        s.EMPLOYEE_ID,
        "ASSIGNED_TO",
        "PRJ-D01",
        "2026-02-01",
        None,
        '{"assignment_id":"AS-D001"}',
    ) in edges


def test_load_task_stores_a_direct_grant_and_its_edge_from_the_employee_to_the_resource(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    nodes, edges = s.rows(graph_path)
    assert (s.TASK_ID, "GR-D001", "Grant", raw_text(s.GRANT)) in [(n[0], n[1], n[2], n[4]) for n in nodes]
    assert (
        s.TASK_ID,
        s.EMPLOYEE_ID,
        "GRANTS",
        "RES-D05",
        None,
        None,
        '{"grant_id":"GR-D001","level":"edit"}',
    ) in edges


def test_load_task_links_the_employee_to_each_group_they_are_a_direct_member_of(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    _, edges = s.rows(graph_path)
    assert [e for e in edges if e[1] == s.EMPLOYEE_ID and e[2] == "MEMBER_OF"] == [
        (s.TASK_ID, s.EMPLOYEE_ID, "MEMBER_OF", "GRP-D01", None, None, "{}")
    ]


def test_load_task_stores_each_group_up_the_chain_as_a_company_record_with_its_parents_and_grants(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    nodes, edges = s.rows(graph_path)
    assert [(n[0], n[1], n[4]) for n in nodes if n[2] == "Group"] == [
        ("ref", "GRP-D01", raw_text(s.TEAM)),
        ("ref", "GRP-D02", raw_text(s.PRACTICE)),
    ]
    assert [e for e in edges if e[1].startswith("GRP-")] == [
        ("ref", "GRP-D01", "MEMBER_OF", "GRP-D02", None, None, "{}"),
        ("ref", "GRP-D02", "GRANTS", "RES-D02", None, None, '{"level":"read"}'),
    ]


def _groups_read(reader: s.ScriptedReader) -> list[str | None]:
    return [call.id for call in reader.calls if call.route == "/v1/groups/{id}"]


def _group(group_id: str, *parents: str) -> s.Replies:
    return {s.read("/v1/groups/{id}", group_id): {**s.TEAM, "group_id": group_id, "member_of": list(parents)}}


def test_load_task_with_groups_nested_in_a_cycle_reads_each_group_once(store: SqliteGraphStore) -> None:
    reader = s.ScriptedReader(s.REPLIES | _group("GRP-D01", "GRP-D02") | _group("GRP-D02", "GRP-D01"))

    _builder(store, reader).load_task(s.TASK, REFERENCE)

    assert _groups_read(reader) == ["GRP-D01", "GRP-D02"]


def test_load_task_with_two_groups_nested_in_the_same_parent_reads_the_parent_once_nearest_first(
    store: SqliteGraphStore,
) -> None:
    access = {"employee_id": s.EMPLOYEE_ID, "direct_grants": [], "groups": ["GRP-A", "GRP-B"]}
    replies = (
        s.REPLIES
        | {s.read("/v1/employees/{id}/access", s.EMPLOYEE_ID): access}
        | _group("GRP-A", "GRP-TOP", "GRP-SIDE")
        | _group("GRP-B", "GRP-TOP")
        | _group("GRP-TOP")
        | _group("GRP-SIDE", "GRP-DEEP")
        | _group("GRP-DEEP")
    )
    reader = s.ScriptedReader(replies)

    _builder(store, reader).load_task(s.TASK, REFERENCE)

    assert _groups_read(reader) == ["GRP-A", "GRP-B", "GRP-TOP", "GRP-SIDE", "GRP-DEEP"]


def test_load_task_stores_the_preference_note_with_its_text(store: SqliteGraphStore) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    preference = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("PREF-E-1042")
    assert (preference.type, preference.props["text"], preference.raw) == (
        "Preference",
        "Window seat please.",
        raw_text(s.PREFERENCE),
    )


def test_load_task_for_an_employee_with_no_preferences_on_file_loads_the_rest(
    store: SqliteGraphStore,
) -> None:
    # The service answers 404 when the employee has written none. That is an answer, not a failed read.
    route = s.read("/v1/employees/{id}/preferences", s.EMPLOYEE_ID)
    reader = s.ScriptedReader(s.REPLIES | {route: ServiceFailure("not_found")})

    _builder(store, reader).load_task(s.TASK, REFERENCE)

    assert store.task(s.TASK_ID, s.EMPLOYEE_ID).node("AS-D001").type == "Assignment"


def _kinds(graph_path: Path, node_type: str) -> list[tuple[str, str, str | None]]:
    nodes, _ = s.rows(graph_path)
    return [(scope, node_id, raw) for scope, node_id, kind, _, raw in nodes if kind == node_type]


def test_load_task_stores_an_existing_timesheet_with_its_week_and_state(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    sheet = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("TS-0058")
    assert (sheet.props["week_start"], sheet.props["state"]) == ("2026-07-06", "submitted_pending_manager")
    assert _kinds(graph_path, "Timesheet") == [(s.TASK_ID, "TS-0058", raw_text(s.TIMESHEET))]


def test_load_task_links_an_existing_travel_request_to_its_destination_city_and_its_charge_code(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    _, edges = s.rows(graph_path)
    assert _kinds(graph_path, "TravelRequest") == [(s.TASK_ID, "TR-0315", raw_text(s.TRIP))]
    assert [(kind, dst) for scope, src, kind, dst, *_ in edges if src == "TR-0315"] == [
        ("CHARGED_TO", "MEA-DEL-01"),
        ("TO_CITY", "CITY-DFW"),
    ]


def test_load_task_links_an_existing_ticket_to_the_resource_it_is_about(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_task(s.TASK, REFERENCE)

    _, edges = s.rows(graph_path)
    assert _kinds(graph_path, "Ticket") == [(s.TASK_ID, "IT-1901", raw_text(s.TICKET))]
    assert (s.TASK_ID, "IT-1901", "ABOUT", "RES-D03", None, None, "{}") in edges


def test_load_task_returns_what_it_stored(store: SqliteGraphStore) -> None:
    result = _builder(store).load_task(s.TASK, REFERENCE)

    # Task, assignment, grant, preference, timesheet, travel request, ticket. Employee and two groups.
    assert result == Loaded(own_nodes=7, reference_nodes=3)


TASK_READS = sorted(s.TASK_BODIES, key=lambda call: (call.route, call.id or ""))


@pytest.mark.parametrize("failing", TASK_READS, ids=[f"{call.route} {call.id or ''}" for call in TASK_READS])
def test_load_task_with_a_read_that_fails_returns_its_route_and_leaves_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path, failing: ServiceRead
) -> None:
    _builder(store).load_reference()
    before = s.rows(graph_path)
    reader = s.ScriptedReader(s.REPLIES | {failing: ServiceFailure("timeout")})

    result = _builder(store, reader).load_task(s.TASK, REFERENCE)

    assert (result, s.rows(graph_path)) == (ReadFailed(route=failing.route, kind="timeout"), before)


def _listing(route: str, key: str, record: s.Json) -> s.Replies:
    call = next(call for call in s.TASK_BODIES if call.route == route)
    return {call: {**s.TASK_BODIES[call], key: [{**record, "employee_id": "E-D006"}]}}


ANOTHER_OWNERS: dict[str, s.Replies] = {
    "employee": {s.read("/v1/employees/{id}", s.EMPLOYEE_ID): {**s.EMPLOYEE, "employee_id": "E-D006"}},
    "assignment": _listing("/v1/employees/{id}/assignments", "assignments", s.ASSIGNMENT),
    "grant": _listing("/v1/employees/{id}/access", "direct_grants", s.GRANT),
    "preference": {
        s.read("/v1/employees/{id}/preferences", s.EMPLOYEE_ID): {**s.PREFERENCE, "employee_id": "E-D006"}
    },
    "timesheet": _listing("/v1/timesheets", "timesheets", s.TIMESHEET),
    "travel request": _listing("/v1/travel/requests", "requests", s.TRIP),
    "ticket": _listing("/v1/it/tickets", "tickets", s.TICKET),
}


@pytest.mark.parametrize("changed", ANOTHER_OWNERS.values(), ids=list(ANOTHER_OWNERS))
def test_load_task_given_a_record_of_another_employee_raises_record_refused_and_stores_nothing(
    store: SqliteGraphStore, graph_path: Path, changed: s.Replies
) -> None:
    with pytest.raises(RecordRefused):
        _builder(store, s.ScriptedReader(s.REPLIES | changed)).load_task(s.TASK, REFERENCE)

    assert s.rows(graph_path) == ([], [])


def _access(*groups: object) -> s.Replies:
    body = {"employee_id": s.EMPLOYEE_ID, "direct_grants": [], "groups": list(groups)}
    return {s.read("/v1/employees/{id}/access", s.EMPLOYEE_ID): body}


def test_load_task_with_a_direct_group_listed_twice_reads_it_once(store: SqliteGraphStore) -> None:
    reader = s.ScriptedReader(s.REPLIES | _access("GRP-D02", "GRP-D02"))

    _builder(store, reader).load_task(s.TASK, REFERENCE)

    assert _groups_read(reader) == ["GRP-D02"]


def test_load_task_with_a_group_that_names_one_parent_twice_reads_the_parent_once(
    store: SqliteGraphStore,
) -> None:
    reader = s.ScriptedReader(s.REPLIES | _group("GRP-D01", "GRP-D02", "GRP-D02"))

    _builder(store, reader).load_task(s.TASK, REFERENCE)

    assert _groups_read(reader) == ["GRP-D01", "GRP-D02"]


@pytest.mark.parametrize("listed", [7, "", None], ids=["a number", "an empty ID", "null"])
def test_load_task_with_something_that_is_no_group_id_in_the_access_reply_returns_a_bad_shape_failure(
    store: SqliteGraphStore, listed: object
) -> None:
    result = _builder(store, s.ScriptedReader(s.REPLIES | _access(listed))).load_task(s.TASK, REFERENCE)

    assert result == ReadFailed(route="/v1/employees/{id}/access", kind="bad_shape")


def test_load_task_given_another_group_than_the_one_it_asked_for_raises_record_refused(
    store: SqliteGraphStore,
) -> None:
    reader = s.ScriptedReader(s.REPLIES | {s.read("/v1/groups/{id}", "GRP-D01"): s.PRACTICE})

    with pytest.raises(RecordRefused):
        _builder(store, reader).load_task(s.TASK, REFERENCE)


class NoTaskHandle:
    """A store that cannot open the task's handle. It records what was put before that was found out."""

    def __init__(self) -> None:
        self.put: list[object] = []

    def put_reference(self, item: object) -> None:
        self.put.append(item)

    def task(self, task_id: str, employee_id: str) -> Any:
        raise ValueError("no handle")

    def export(self, task_id: str) -> str:
        raise NotImplementedError


def test_load_task_on_a_store_that_cannot_open_the_task_puts_no_company_record_first() -> None:
    store = NoTaskHandle()
    builder = GraphBuilder(s.after_the_airlock(), store, s.TASK_ID, s.EMPLOYEE_ID)

    with pytest.raises(ValueError, match="no handle"):
        builder.load_task(s.TASK, REFERENCE)

    assert store.put == []


# ---------- calendar, notes and messages ----------

MONDAY, SUNDAY = date(2026, 7, 13), date(2026, 7, 19)


def test_load_window_stores_an_open_calendar_entry_with_its_title_and_its_raw_text(
    store: SqliteGraphStore,
) -> None:
    _builder(store).load_window(MONDAY, SUNDAY)

    event = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("EV-D0001")
    assert (event.type, event.props["title"], event.props["day"], event.raw) == (
        "CalendarEvent",
        "Meadowbridge client meeting",
        "2026-07-14",
        raw_text(s.OPEN_EVENT),
    )


def test_load_window_stores_a_private_calendar_entry_with_its_day_and_flags_and_no_raw_text(
    store: SqliteGraphStore,
) -> None:
    _builder(store).load_window(MONDAY, SUNDAY)

    event = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("EV-D0007")
    assert (event.props, event.raw) == (
        {
            "event_id": "EV-D0007",
            "day": "2026-07-15",
            "start": "10:00:00",
            "end": "12:00:00",
            "private": True,
            "response": "accepted",
            "status": "confirmed",
            "title": None,
            "location": None,
            "organizer": None,
            "attendees": [],
        },
        None,
    )


def test_load_window_stores_a_note_as_the_employees_own_words(store: SqliteGraphStore) -> None:
    _builder(store).load_window(MONDAY, SUNDAY)

    note = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("NT-D0001")
    assert (note.type, note.props["author_role"], note.props["text"], note.raw) == (
        "Note",
        "employee",
        s.NOTE["text"],
        raw_text(s.NOTE),
    )


def test_load_window_stores_the_employees_own_message_with_its_text_and_its_raw_text(
    store: SqliteGraphStore,
) -> None:
    _builder(store).load_window(MONDAY, SUNDAY)

    message = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("MSG-D0002")
    delivered = s.as_the_airlock_delivers_a_message(s.OWN_MESSAGE, s.EMAIL)
    assert (message.type, message.props["author_role"], message.props["text"], message.raw) == (
        "Message",
        "employee",
        s.OWN_MESSAGE["text"],
        raw_text(delivered),
    )


def test_load_window_stores_a_third_party_message_with_its_sender_and_no_text_and_no_raw_text(
    store: SqliteGraphStore,
) -> None:
    _builder(store).load_window(MONDAY, SUNDAY)

    message = store.task(s.TASK_ID, s.EMPLOYEE_ID).node("MSG-D0001")
    assert (message.props, message.raw) == (
        {
            "msg_id": "MSG-D0001",
            "sent_at": "2026-07-15T09:05:00",
            "sender": "jonah.lowell@meadowbridge.example",
            "author_role": "third_party",
            "text": None,
        },
        None,
    )


def test_load_window_asked_for_messages_only_reads_the_messages_of_the_given_days_and_nothing_else(
    store: SqliteGraphStore,
) -> None:
    reader = s.ScriptedReader(s.REPLIES)

    _builder(store, s.AirlockStandIn(reader, s.EMAIL)).load_window(MONDAY, SUNDAY, sources=("messages",))

    assert reader.calls == [s.MESSAGES]


# ---------- fail closed (§5.4): what has not passed the airlock is refused ----------

UNSTRIPPED: dict[str, tuple[ServiceRead, str, s.Json, str]] = {
    "a private entry with its title": (s.CALENDAR, "events", s.PRIVATE_EVENT, "CalendarEvent"),
    "a third-party message with its text": (
        s.MESSAGES,
        "messages",
        {**s.THEIR_MESSAGE, "sender": s.THEIR_MESSAGE["from"], "author_role": "third_party"},
        "Message",
    ),
    "a message as the service sends it": (s.MESSAGES, "messages", s.THEIR_MESSAGE, "Message"),
}


def _one_unstripped(call: ServiceRead, key: str, record: s.Json) -> s.ScriptedReader:
    """Everything else is as the airlock delivers it. One record came through untouched."""
    airlock = s.after_the_airlock()
    delivered: dict[ServiceRead, s.Json] = {window: dict(airlock.read(window)) for window in s.WINDOW_BODIES}
    delivered[call] = {**delivered[call], key: [*delivered[call][key], record]}
    return s.ScriptedReader({**s.REPLIES, **delivered})


@pytest.mark.parametrize(("call", "key", "record", "shape"), UNSTRIPPED.values(), ids=list(UNSTRIPPED))
def test_load_window_given_an_unstripped_record_raises_record_refused_that_holds_no_record_text(
    store: SqliteGraphStore, call: ServiceRead, key: str, record: s.Json, shape: str
) -> None:
    with pytest.raises(RecordRefused) as refused:
        _builder(store, _one_unstripped(call, key, record)).load_window(MONDAY, SUNDAY)

    error = refused.value
    assert (error.args, vars(error)) == (
        (f"a {shape} from {call.route} was refused",),
        {"route": call.route, "shape": shape},
    )
    assert (error.__cause__, error.__context__) == (None, None)


@pytest.mark.parametrize(("call", "key", "record", "shape"), UNSTRIPPED.values(), ids=list(UNSTRIPPED))
def test_load_window_given_an_unstripped_record_leaves_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path, call: ServiceRead, key: str, record: s.Json, shape: str
) -> None:
    _loaded(store).load_task(s.TASK, REFERENCE)
    before = s.rows(graph_path)

    with pytest.raises(RecordRefused):
        _builder(store, _one_unstripped(call, key, record)).load_window(MONDAY, SUNDAY)

    assert s.rows(graph_path) == before


WINDOW_READS = [s.CALENDAR, s.NOTES, s.MESSAGES]


@pytest.mark.parametrize("failing", WINDOW_READS, ids=["calendar", "notes", "messages"])
def test_load_window_with_a_read_that_fails_returns_its_route_and_leaves_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path, failing: ServiceRead
) -> None:
    replies = s.REPLIES | {failing: ServiceFailure("unavailable", retry_after=2)}

    result = _builder(store, s.after_the_airlock(replies)).load_window(MONDAY, SUNDAY)

    assert (result, s.rows(graph_path)) == (
        ReadFailed(route=failing.route, kind="unavailable", retry_after=2),
        ([], []),
    )


WINDOW_ROWS = {
    "calendar": (s.CALENDAR, "events"),
    "notes": (s.NOTES, "notes"),
    "messages": (s.MESSAGES, "messages"),
}


@pytest.mark.parametrize(("call", "key"), WINDOW_ROWS.values(), ids=list(WINDOW_ROWS))
def test_load_window_given_a_record_of_another_employee_raises_record_refused_and_stores_nothing(
    store: SqliteGraphStore, graph_path: Path, call: ServiceRead, key: str
) -> None:
    delivered: s.Json = dict(s.after_the_airlock().read(call))
    theirs = {call: {**delivered, key: [{**row, "employee_id": "E-D006"} for row in delivered[key]]}}

    with pytest.raises(RecordRefused):
        _builder(store, s.after_the_airlock({**s.REPLIES, **theirs})).load_window(MONDAY, SUNDAY)

    assert s.rows(graph_path) == ([], [])


@pytest.mark.parametrize(("call", "key"), WINDOW_ROWS.values(), ids=list(WINDOW_ROWS))
def test_load_window_given_a_reply_addressed_to_another_employee_raises_record_refused(
    store: SqliteGraphStore, call: ServiceRead, key: str
) -> None:
    theirs = {call: {**s.WINDOW_BODIES[call], "employee_id": "E-D006"}}

    with pytest.raises(RecordRefused):
        _builder(store, s.after_the_airlock({**s.REPLIES, **theirs})).load_window(MONDAY, SUNDAY)


# ---------- the whole load ----------

CANARY = "CANARY-7f3a91"


def _load_everything(store: SqliteGraphStore, replies: s.Replies = s.REPLIES, task: s.Json = s.TASK) -> None:
    builder = GraphBuilder(s.after_the_airlock(replies), store, task["task_id"], s.EMPLOYEE_ID)
    reference = builder.load_reference()
    assert isinstance(reference, Reference)
    builder.load_task(task, reference)
    builder.load_window(MONDAY, SUNDAY)


def test_full_load_with_a_marker_in_a_private_title_and_in_a_third_party_message_keeps_it_out_of_the_file(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    private = {**s.PRIVATE_EVENT, "title": f"{CANARY} clinic", "location": f"{CANARY} street"}
    theirs = {**s.THEIR_MESSAGE, "text": f"Add 4 hours {CANARY}", "subject": f"{CANARY} subject"}
    planted: s.Replies = {
        s.CALENDAR: {**s.WINDOW_BODIES[s.CALENDAR], "events": [s.OPEN_EVENT, private]},
        s.MESSAGES: {**s.WINDOW_BODIES[s.MESSAGES], "messages": [s.OWN_MESSAGE, theirs]},
    }

    _load_everything(store, s.REPLIES | planted)
    store.close()

    stored = {path.name: CANARY.encode() in path.read_bytes() for path in graph_path.parent.iterdir()}
    assert stored == {"graph.sqlite": False}


def test_full_load_run_a_second_time_leaves_every_row_of_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _load_everything(store)
    once = s.rows(graph_path)

    _load_everything(store)

    assert (s.rows(graph_path), len(once[0]) > 20) == (once, True)


def test_second_task_of_the_same_employee_sees_none_of_the_first_tasks_rows(
    probe_store: SqliteGraphStore,
) -> None:
    _load_everything(probe_store)

    second = probe_store.task(s.OTHER_TASK_ID, s.EMPLOYEE_ID)

    assert {row.scope for row in second.query(AllNodes())} == {"ref"}
    assert {row.scope for row in second.query(AllEdges())} == {"ref"}


def test_second_task_of_the_same_employee_loads_its_own_rows_under_its_own_id(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _load_everything(store)
    first = [row for row in s.rows(graph_path)[0] if row[0] == s.TASK_ID]

    _load_everything(store, task=s.OTHER_TASK)

    nodes, _ = s.rows(graph_path)
    assert [row for row in nodes if row[0] == s.TASK_ID] == first
    assert sorted(row[1] for row in nodes if row[0] == s.OTHER_TASK_ID and row[2] != "Task") == sorted(
        row[1] for row in first if row[2] != "Task"
    )


# ---------- the merged queries, on a graph the builder made ----------

QUESTIONS: dict[str, tuple[Query[Any], list[dict[str, Any]]]] = {
    "Q1 the code in force on the day": (
        ChargeCode(project_id="PRJ-D01", day=date(2026, 7, 15)),
        [{"code": "MEA-DEL-01"}],
    ),
    "Q1 the successor after the close": (
        ChargeCode(project_id="PRJ-D01", day=date(2026, 7, 16)),
        [{"code": "MEA-DEL-02"}],
    ),
    "Q2a the open entry, not the private one": (
        OpenEntries(week_start=date(2026, 7, 13)),
        [{"event_id": "EV-D0001"}],
    ),
    "Q3 a direct grant": (
        EffectiveAccess(resource_id="RES-D05"),
        [{"level": "edit", "source_id": "GR-D001"}],
    ),
    "Q3 read through the parent of the employee's group": (
        EffectiveAccess(resource_id="RES-D02"),
        [{"level": "read", "source_id": "GRP-D02"}],
    ),
    "Q5 the open ticket for the resource": (
        OpenTicket(resource_id="RES-D03"),
        [
            {
                "ticket_id": "IT-1901",
                "ticket_type": "access_request",
                "access_level": "edit",
                "queue": "Source Control Access",
                "state": "pending_owner_approval",
            }
        ],
    ),
    "Q5 the pending request for the same trip": (
        PendingTrip(
            request_ref=None,
            destination_city="Dallas",
            depart_date=date(2026, 7, 28),
            return_date=date(2026, 7, 29),
        ),
        [
            {
                "request_id": "TR-0315",
                "option_id": "OPT-D0001",
                "estimate_usd": 535,
                "charge_code": "MEA-DEL-01",
                "state": "pending_manager",
            }
        ],
    ),
    "Q5 the timesheet of the week": (
        WeekTimesheet(week_start=date(2026, 7, 6)),
        [{"timesheet_id": "TS-0058", "state": "submitted_pending_manager"}],
    ),
}


@pytest.mark.parametrize(("question", "expected"), QUESTIONS.values(), ids=list(QUESTIONS))
def test_query_on_a_graph_the_builder_loaded_gives_the_rows_the_records_say(
    store: SqliteGraphStore, question: Query[Any], expected: list[dict[str, Any]]
) -> None:
    _load_everything(store)

    rows = store.task(s.TASK_ID, s.EMPLOYEE_ID).query(question)

    assert [row.model_dump(mode="json") for row in rows] == expected
