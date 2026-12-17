"""The gateway as the Liaison's EmployeeChannel (core/ports/employee_channel.py, §2.3, §5.2, §5.4)."""

import json
from datetime import date

import httpx
import pytest

from core.contracts import About, Draft, Entry, ITDraft, TimesheetDraft, TravelDraft
from core.gateway.client import ScopeRefused, ServiceError, TaskGateway
from core.guards.material import material, material_hash
from core.ports.employee_channel import ChannelClosed, Confirmed, DeclineReply, EmployeeChannel
from core.ports.service import GetRoute, ServiceRead
from core.records import Answer
from tests.gateway.attacks import TwoFaced
from tests.gateway.conftest import (
    EMPLOYEE_ID,
    FOREIGN_EMPLOYEE_ID,
    MAY_HAVE_ARRIVED,
    NEVER_LEFT,
    SERVICE_URL,
    TASK_ID,
    FailingService,
    RecordingService,
)

QUESTIONS_PATH = f"/v1/employees/{EMPLOYEE_ID}/questions"
QUESTION = "Was the Thursday workshop project work?"
ABOUT_TASK = About(type="task", id=TASK_ID)
FOREIGN_TASK_ID = "WA-D004"
CANARY = "canary-private-text"
SECRET_CANARY = "canary-Pa55w0rd-7Q"
OWN_EVENT = "EV-D0101"
COLLEAGUES_EVENT = "EV-D0909"
CALENDAR_PATH = f"/v1/employees/{EMPLOYEE_ID}/calendar"
WEEK = (("from", "2026-07-13"), ("to", "2026-07-19"))
# The service lists only the employee's own events. A colleague's row is planted to prove it is not trusted.
CALENDAR = {
    "employee_id": EMPLOYEE_ID,
    "events": [
        {"event_id": OWN_EVENT, "employee_id": EMPLOYEE_ID, "day": "2026-07-16"},
        {"event_id": COLLEAGUES_EVENT, "employee_id": FOREIGN_EMPLOYEE_ID, "day": "2026-07-16"},
    ],
}
OWN_REQUEST = {"request_id": "TR-0315", "employee_id": EMPLOYEE_ID, "option_id": "OPT-D0001"}
OWN_TICKET = {"ticket_id": "IT-1777", "employee_id": EMPLOYEE_ID}
# Each listing also holds a colleague's row, which must not be trusted.
LISTINGS: dict[GetRoute, dict[str, object]] = {
    "/v1/travel/requests": {
        "requests": [
            OWN_REQUEST,
            {"request_id": "TR-0304", "employee_id": FOREIGN_EMPLOYEE_ID, "option_id": "OPT-D0009"},
        ]
    },
    "/v1/it/tickets": {"tickets": [OWN_TICKET, {"ticket_id": "IT-1901", "employee_id": FOREIGN_EMPLOYEE_ID}]},
}
TIMESHEET = TimesheetDraft(
    employee_id=EMPLOYEE_ID,
    week_start=date(2026, 7, 13),
    entries=(
        Entry(day=date(2026, 7, 14), code="C-1", minutes=90),
        Entry(day=date(2026, 7, 13), code="C-2", minutes=30),
    ),
)
NEW_TRIP = TravelDraft(
    employee_id=EMPLOYEE_ID,
    request_id="",
    option_id="OPT-D0001",
    estimate_usd=1840,
    charge_code="C-1",
    exception=True,
)
CHANGED_TRIP = NEW_TRIP.model_copy(update={"request_id": "TR-0315", "exception": False})
NEW_TICKET = ITDraft(
    employee_id=EMPLOYEE_ID,
    ticket_type="access_request",
    resource_id="RES-1",
    access_level="read",
    queue="Service Desk",
    existing_ticket="",
)
OPEN_TICKET = NEW_TICKET.model_copy(update={"existing_ticket": "IT-1777"})
DRAFTS: list[Draft] = [TIMESHEET, NEW_TRIP, CHANGED_TRIP, NEW_TICKET, OPEN_TICKET]
SERVICE_HASH = "ab" * 32
CONFIRMED = {"status": "confirmed", "confirmation_id": "CNF-00001", "material_hash": SERVICE_HASH}
ANSWER = {"answer_id": "ANS-1", "task_id": TASK_ID, "text": "Yes, all day."}


@pytest.fixture
def gateway(service: RecordingService) -> TaskGateway:
    return TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)


def _workflow(draft: Draft) -> str:
    return f"{draft.workflow} {getattr(draft, 'request_id', '')}{getattr(draft, 'existing_ticket', '')}"


@pytest.fixture
def listed(service: RecordingService, gateway: TaskGateway) -> TaskGateway:
    """A gateway that has read the employee's own requests and tickets, so their IDs are known to it."""
    for route, body in LISTINGS.items():
        service.reply(route, body=body)
        gateway.client("evidence").read(ServiceRead(route=route))
    service.calls.clear()
    return gateway


def _read_calendar(service: RecordingService, gateway: TaskGateway) -> None:
    """The employee's calendar for the week, holding one own event and one colleague's row."""
    service.reply(CALENDAR_PATH, body=CALENDAR)
    gateway.client("evidence").read(ServiceRead(route="/v1/employees/{id}/calendar", query=WEEK))
    service.calls.clear()


def _everything_an_error_says(error: BaseException) -> str:
    chain = [error, error.__cause__, error.__context__]
    return " ".join(f"{link!r} {link} {vars(link)}" for link in chain if link is not None)


def _sent(service: RecordingService) -> list[tuple[str, str, object]]:
    return [(call.method, call.url.path, json.loads(call.content)) for call in service.calls]


# ---------- the port ----------


def test_channel_is_accepted_wherever_an_employee_channel_is_asked_for(
    service: RecordingService, gateway: TaskGateway
) -> None:
    # The type checker proves this line. Break the signature of ask() or confirm() and `uv run mypy` fails.
    channel: EmployeeChannel = gateway.channel()
    service.reply(QUESTIONS_PATH, body=ANSWER)

    assert channel.ask(ABOUT_TASK, QUESTION) == Answer(answer_id="ANS-1", text="Yes, all day.")


# ---------- ask ----------


def test_ask_posts_the_question_about_the_task_to_the_bound_employees_questions_route(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(QUESTIONS_PATH, body=ANSWER)

    gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert _sent(service) == [
        (
            "POST",
            QUESTIONS_PATH,
            {"task_id": TASK_ID, "about": {"type": "task", "id": TASK_ID}, "question": QUESTION},
        )
    ]


def test_ask_returns_the_services_answer(service: RecordingService, gateway: TaskGateway) -> None:
    service.reply(QUESTIONS_PATH, body=ANSWER)

    answer = gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert answer == Answer(answer_id="ANS-1", text="Yes, all day.")


def test_ask_carries_the_liaisons_name_and_the_task_id(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(QUESTIONS_PATH, body=ANSWER)

    gateway.channel().ask(ABOUT_TASK, QUESTION)

    sent = service.calls[0]
    assert (sent.headers.get("X-Client"), sent.headers.get_list("X-Task-Id")) == ("liaison", [TASK_ID])


def test_ask_after_the_services_question_cap_closes_the_channel_as_cap_reached(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(QUESTIONS_PATH, status=429, body={"error": "employee_unavailable"})

    with pytest.raises(ChannelClosed) as raised:
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert raised.value.kind == "cap_reached"


@pytest.mark.parametrize("error", NEVER_LEFT + MAY_HAVE_ARRIVED, ids=lambda error: error.__name__)
def test_ask_with_no_response_at_all_closes_the_channel_as_no_response(
    error: type[httpx.TransportError],
) -> None:
    failing = FailingService(error)
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=failing.transport)

    with pytest.raises(ChannelClosed) as raised:
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert raised.value.kind == "no_response"


@pytest.mark.parametrize("status", [500, 502, 503, 504], ids=str)
def test_ask_answered_by_a_server_error_closes_the_channel_as_no_response(
    service: RecordingService, gateway: TaskGateway, status: int
) -> None:
    service.reply(QUESTIONS_PATH, status=status, body={"error": "any"})

    with pytest.raises(ChannelClosed) as raised:
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert raised.value.kind == "no_response"


@pytest.mark.parametrize("status", [400, 403, 404, 409, 302, 201], ids=str)
def test_ask_answered_by_another_status_raises_a_service_error_with_the_status_and_the_route(
    service: RecordingService, gateway: TaskGateway, status: int
) -> None:
    service.reply(QUESTIONS_PATH, status=status, body={"error": "any"})

    with pytest.raises(ServiceError) as raised:
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert (raised.value.status, raised.value.route) == (status, "/v1/employees/{id}/questions")


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="<html>busy</html>"),
        httpx.Response(200, json=[ANSWER]),
        httpx.Response(200, json={}),
        httpx.Response(200, json={**ANSWER, "text": ""}),
        httpx.Response(200, json={**ANSWER, "answer_id": 7}),
    ],
    ids=["not_json", "a_list", "empty", "empty_text", "numeric_id"],
)
def test_ask_answered_ok_with_no_valid_answer_is_a_service_error_of_kind_bad_shape(
    service: RecordingService, gateway: TaskGateway, reply: httpx.Response
) -> None:
    service.replies[QUESTIONS_PATH] = reply

    with pytest.raises(ServiceError) as raised:
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert raised.value.kind == "bad_shape"


@pytest.mark.parametrize("error", NEVER_LEFT + MAY_HAVE_ARRIVED, ids=lambda error: error.__name__)
def test_ask_with_no_response_is_sent_once_and_never_again(error: type[httpx.TransportError]) -> None:
    failing = FailingService(error)
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=failing.transport)

    with pytest.raises(ChannelClosed):
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert len(failing.calls) == 1


@pytest.mark.parametrize("status", [429, 500, 503, 504, 400], ids=str)
def test_ask_answered_by_a_failure_status_is_sent_once_and_never_again(
    service: RecordingService, gateway: TaskGateway, status: int
) -> None:
    service.reply(QUESTIONS_PATH, status=status, body={"error": "any"})

    with pytest.raises((ChannelClosed, ServiceError)):
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert len(service.calls) == 1


def test_ask_redirected_elsewhere_is_not_followed(service: RecordingService, gateway: TaskGateway) -> None:
    service.replies[QUESTIONS_PATH] = httpx.Response(
        307, headers={"Location": "https://elsewhere.example/v1/employees/E-1042/questions"}
    )

    with pytest.raises(ServiceError):
        gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert [call.url.host for call in service.calls] == ["127.0.0.1"]


# ---------- ask: scope ----------


def test_ask_about_another_task_is_refused_before_any_network_call(
    service: RecordingService, gateway: TaskGateway
) -> None:
    with pytest.raises(ScopeRefused):
        gateway.channel().ask(About(type="task", id=FOREIGN_TASK_ID), QUESTION)

    assert service.calls == []


def test_ask_about_an_event_no_calendar_listing_produced_is_refused_before_any_network_call(
    service: RecordingService, gateway: TaskGateway
) -> None:
    with pytest.raises(ScopeRefused):
        gateway.channel().ask(About(type="event", id=OWN_EVENT), QUESTION)

    assert service.calls == []


def test_ask_about_an_event_from_the_employees_own_calendar_is_sent(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _read_calendar(service, gateway)
    service.reply(QUESTIONS_PATH, body=ANSWER)

    gateway.channel().ask(About(type="event", id=OWN_EVENT), QUESTION)

    assert [json.loads(call.content)["about"] for call in service.calls] == [
        {"type": "event", "id": OWN_EVENT}
    ]


def test_ask_about_a_colleagues_event_row_in_the_calendar_is_refused_before_any_network_call(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _read_calendar(service, gateway)

    with pytest.raises(ScopeRefused):
        gateway.channel().ask(About(type="event", id=COLLEAGUES_EVENT), QUESTION)

    assert service.calls == []


class _AboutLookAlike(About):
    """Passes as an About anywhere an isinstance check is the only guard."""


NOT_AN_ABOUT: list[object] = [
    {"type": "task", "id": TASK_ID},
    _AboutLookAlike(type="task", id=TASK_ID),
    About.model_construct(type="task", id=TwoFaced(TASK_ID, FOREIGN_TASK_ID)),
    About.model_construct(type=TwoFaced("task", "event"), id=TASK_ID),  # type: ignore[arg-type]
    About.model_construct(type="request", id=TASK_ID),  # type: ignore[arg-type]
    About.model_construct(type="task", id=None),  # type: ignore[arg-type]
]


@pytest.mark.parametrize(
    "about", NOT_AN_ABOUT, ids=["dict", "subclass", "two_faced_id", "two_faced_type", "other_type", "no_id"]
)
def test_ask_about_what_is_not_exactly_an_about_is_refused_before_any_network_call(
    service: RecordingService, gateway: TaskGateway, about: About
) -> None:
    with pytest.raises(ScopeRefused):
        gateway.channel().ask(about, QUESTION)

    assert service.calls == []


@pytest.mark.parametrize(
    "question",
    [None, 7, b"Was it project work?", TwoFaced(QUESTION, CANARY), ["Was it project work?"]],
    ids=["none", "number", "bytes", "two_faced", "list"],
)
def test_ask_with_a_question_that_is_not_exactly_text_is_refused_before_any_network_call(
    service: RecordingService, gateway: TaskGateway, question: str
) -> None:
    with pytest.raises(ScopeRefused):
        gateway.channel().ask(ABOUT_TASK, question)

    assert service.calls == []


def test_ask_with_text_json_cannot_carry_is_refused_without_the_text(
    service: RecordingService, gateway: TaskGateway
) -> None:
    with pytest.raises(ScopeRefused) as raised:
        gateway.channel().ask(ABOUT_TASK, "\ud800" + CANARY)

    assert (service.calls, CANARY in _everything_an_error_says(raised.value)) == ([], False)


@pytest.mark.parametrize("status", [400, 403], ids=str)
def test_ask_service_error_never_carries_the_reply_or_the_question(
    service: RecordingService, gateway: TaskGateway, status: int
) -> None:
    service.reply(QUESTIONS_PATH, status=status, body={"error": CANARY, "message": CANARY})

    with pytest.raises(ServiceError) as raised:
        gateway.channel().ask(ABOUT_TASK, f"Was {CANARY} project work?")

    assert CANARY not in _everything_an_error_says(raised.value)


# ---------- ask: the secret cut ----------


@pytest.mark.xfail(
    strict=True,
    reason=(
        "The secret cut on answer text belongs to the airlock (ARCHITECTURE.md §5.4) and is not built. "
        "The day the airlock fills the marked seam in TaskGateway._ask this test passes and strict xfail "
        "breaks the build: remove this mark, then check end to end that the secret never reaches "
        "journal.sqlite."
    ),
)
def test_ask_never_returns_a_secret_the_employee_pasted_into_an_answer(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(QUESTIONS_PATH, body={**ANSWER, "text": f"Yes, all day. My password is {SECRET_CANARY}"})

    answer = gateway.channel().ask(ABOUT_TASK, QUESTION)

    assert SECRET_CANARY not in answer.text


# ---------- confirm ----------


@pytest.mark.parametrize("draft", DRAFTS, ids=_workflow)
def test_confirm_posts_exactly_the_draft_to_the_confirmations_route(
    service: RecordingService, listed: TaskGateway, draft: Draft
) -> None:
    service.reply("/v1/confirmations", status=201, body=CONFIRMED)

    listed.channel().confirm(draft)

    assert _sent(service) == [
        ("POST", "/v1/confirmations", {"task_id": TASK_ID, "draft": draft.model_dump(mode="json")})
    ]


@pytest.mark.parametrize("draft", DRAFTS, ids=_workflow)
def test_confirm_sends_a_draft_whose_material_hash_is_the_drafts_own(
    service: RecordingService, listed: TaskGateway, draft: Draft
) -> None:
    service.reply("/v1/confirmations", status=201, body=CONFIRMED)

    listed.channel().confirm(draft)

    sent = json.loads(service.calls[0].content)["draft"]
    assert material_hash(material(sent)) == material_hash(material(draft.model_dump(mode="json")))


def test_confirm_returns_the_services_hash_even_when_it_is_not_the_drafts(
    service: RecordingService, listed: TaskGateway
) -> None:
    # SERVICE_HASH is not the hash of NEW_TICKET. Comparing the two is the Liaison's job (D-33).
    service.reply("/v1/confirmations", status=201, body=CONFIRMED)

    confirmed = listed.channel().confirm(NEW_TICKET)

    assert confirmed == Confirmed(confirmation_id="CNF-00001", service_hash=SERVICE_HASH)


def test_confirm_declined_returns_the_employees_comment(
    service: RecordingService, listed: TaskGateway
) -> None:
    service.reply("/v1/confirmations", status=409, body={"status": "declined", "comment": "Wrong queue."})

    reply = listed.channel().confirm(NEW_TICKET)

    assert reply == DeclineReply(comment="Wrong queue.")


@pytest.mark.parametrize(
    "body",
    [{"status": "declined"}, {"comment": None}, {"comment": 7}, {"comment": ["Wrong queue."]}],
    ids=str,
)
def test_confirm_declined_without_a_text_comment_returns_an_empty_comment(
    service: RecordingService, listed: TaskGateway, body: dict[str, object]
) -> None:
    service.reply("/v1/confirmations", status=409, body=body)

    reply = listed.channel().confirm(NEW_TICKET)

    assert reply == DeclineReply(comment="")


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(201, text="<html>saved</html>"),
        httpx.Response(201, json={**CONFIRMED, "confirmation_id": ""}),
        httpx.Response(201, json={**CONFIRMED, "material_hash": "not-a-hash"}),
        httpx.Response(201, json={"status": "confirmed", "confirmation_id": "CNF-00001"}),
        httpx.Response(201, json={**CONFIRMED, "confirmation_id": 1}),
    ],
    ids=["not_json", "empty_id", "bad_hash", "no_hash", "numeric_id"],
)
def test_confirm_answered_created_with_no_valid_confirmation_is_a_service_error_of_kind_bad_shape(
    service: RecordingService, listed: TaskGateway, reply: httpx.Response
) -> None:
    service.replies["/v1/confirmations"] = reply

    with pytest.raises(ServiceError) as raised:
        listed.channel().confirm(NEW_TICKET)

    assert raised.value.kind == "bad_shape"


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(400, json={"error": "invalid_draft"}),
        httpx.Response(403, json={"error": "forbidden"}),
        httpx.Response(404, json={"error": "not_found"}),
        httpx.Response(200, json=CONFIRMED),
        httpx.Response(302, headers={"Location": "https://elsewhere.example/"}),
        httpx.Response(409, text="declined"),
    ],
    ids=["400", "403", "404", "200", "302", "409_not_json"],
)
def test_confirm_answered_by_another_status_raises_a_service_error_with_the_status_and_the_route(
    service: RecordingService, listed: TaskGateway, reply: httpx.Response
) -> None:
    service.replies["/v1/confirmations"] = reply

    with pytest.raises(ServiceError) as raised:
        listed.channel().confirm(NEW_TICKET)

    assert (raised.value.status, raised.value.route) == (reply.status_code, "/v1/confirmations")


def test_confirm_after_the_services_attempt_cap_closes_the_channel_as_cap_reached(
    service: RecordingService, listed: TaskGateway
) -> None:
    service.reply("/v1/confirmations", status=429, body={"error": "employee_unavailable"})

    with pytest.raises(ChannelClosed) as raised:
        listed.channel().confirm(NEW_TICKET)

    assert raised.value.kind == "cap_reached"


@pytest.mark.parametrize("error", NEVER_LEFT + MAY_HAVE_ARRIVED, ids=lambda error: error.__name__)
def test_confirm_with_no_response_at_all_closes_the_channel_as_no_response_after_one_request(
    error: type[httpx.TransportError],
) -> None:
    failing = FailingService(error)
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=failing.transport)

    with pytest.raises(ChannelClosed) as raised:
        gateway.channel().confirm(TIMESHEET)

    assert (raised.value.kind, len(failing.calls)) == ("no_response", 1)


@pytest.mark.parametrize("status", [500, 503, 504], ids=str)
def test_confirm_answered_by_a_server_error_closes_the_channel_as_no_response_after_one_request(
    service: RecordingService, gateway: TaskGateway, status: int
) -> None:
    service.reply("/v1/confirmations", status=status, body={"error": "any"})

    with pytest.raises(ChannelClosed) as raised:
        gateway.channel().confirm(TIMESHEET)

    assert (raised.value.kind, len(service.calls)) == ("no_response", 1)


# ---------- confirm: scope ----------


@pytest.mark.parametrize("draft", DRAFTS, ids=_workflow)
def test_confirm_of_a_draft_for_another_employee_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, draft: Draft
) -> None:
    foreign = draft.model_copy(update={"employee_id": FOREIGN_EMPLOYEE_ID})

    with pytest.raises(ScopeRefused):
        listed.channel().confirm(foreign)

    assert service.calls == []


class _TimesheetLookAlike(TimesheetDraft):
    """Passes as a TimesheetDraft anywhere an isinstance check is the only guard."""


NOT_A_DRAFT: list[object] = [
    TIMESHEET.model_dump(mode="json"),
    _TimesheetLookAlike.model_validate(TIMESHEET.model_dump()),
    About(type="task", id=TASK_ID),
    TimesheetDraft.model_construct(
        **{**dict(TIMESHEET), "employee_id": TwoFaced(EMPLOYEE_ID, FOREIGN_EMPLOYEE_ID)}
    ),
    None,
]


@pytest.mark.parametrize(
    "draft", NOT_A_DRAFT, ids=["dict", "subclass", "other_shape", "two_faced_employee", "none"]
)
def test_confirm_of_what_is_not_exactly_a_draft_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, draft: Draft
) -> None:
    with pytest.raises(ScopeRefused):
        listed.channel().confirm(draft)

    assert service.calls == []


class _Falsy(str):
    """Text with content that still reads as empty to `bool()`."""

    __slots__ = ()

    def __bool__(self) -> bool:
        return False


UNLISTED_IN_A_DRAFT: list[Draft] = [
    NEW_TRIP.model_copy(update={"option_id": "OPT-D0009"}),
    CHANGED_TRIP.model_copy(update={"request_id": "TR-0304"}),
    CHANGED_TRIP.model_copy(update={"option_id": "OPT-D0009"}),
    OPEN_TICKET.model_copy(update={"existing_ticket": "IT-1901"}),
    OPEN_TICKET.model_copy(update={"existing_ticket": TwoFaced("IT-1777", "IT-1901")}),
    NEW_TRIP.model_copy(update={"option_id": TwoFaced("OPT-D0001", "OPT-D0009")}),
    OPEN_TICKET.model_copy(update={"existing_ticket": _Falsy("IT-1901")}),
]


@pytest.mark.parametrize(
    "draft",
    UNLISTED_IN_A_DRAFT,
    ids=[
        "option",
        "request",
        "option_of_a_change",
        "ticket",
        "two_faced_ticket",
        "two_faced_option",
        "falsy_ticket",
    ],
)
def test_confirm_of_a_draft_naming_a_record_no_own_listing_produced_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, draft: Draft
) -> None:
    with pytest.raises(ScopeRefused):
        listed.channel().confirm(draft)

    assert service.calls == []


# ---------- confirm: the employee's comment ----------


def test_confirm_declined_comment_is_kept_by_no_gateway_object(
    service: RecordingService, listed: TaskGateway
) -> None:
    channel = listed.channel()
    service.reply("/v1/confirmations", status=409, body={"status": "declined", "comment": CANARY})

    channel.confirm(NEW_TICKET)

    assert CANARY not in f"{channel!r} {vars(channel)} {listed!r} {vars(listed)}"


@pytest.mark.parametrize("status", [400, 201, 200, 429, 503], ids=str)
def test_confirm_error_never_carries_a_comment_in_the_reply(
    service: RecordingService, listed: TaskGateway, status: int
) -> None:
    service.reply("/v1/confirmations", status=status, body={"status": "declined", "comment": CANARY})

    with pytest.raises((ServiceError, ChannelClosed)) as raised:
        listed.channel().confirm(NEW_TICKET)

    assert CANARY not in _everything_an_error_says(raised.value)


def test_confirm_of_a_draft_json_cannot_carry_is_refused_without_its_text(
    service: RecordingService, listed: TaskGateway
) -> None:
    unsendable = NEW_TICKET.model_copy(update={"resource_id": "\ud800" + CANARY})

    with pytest.raises(ScopeRefused) as raised:
        listed.channel().confirm(unsendable)

    assert (service.calls, CANARY in _everything_an_error_says(raised.value)) == ([], False)
