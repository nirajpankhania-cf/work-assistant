"""The airlock where the gateway uses it: every way a person's words can leave (ARCHITECTURE.md §5.4)."""

from datetime import date
from pathlib import Path

import httpx
import pytest

from core.agents.liaison import Liaison
from core.contracts import About, Entry, QuestionNeed, TimesheetDraft
from core.gateway.client import TaskGateway, read_queue
from core.journal import open_journal
from core.ports.employee_channel import DeclineReply
from core.ports.service import GetRoute, ServiceRead
from tests.gateway.conftest import EMPLOYEE_ID, SERVICE_URL, TASK_ID, RecordingService

OWN_PATH = f"/v1/employees/{EMPLOYEE_ID}"
CALENDAR: GetRoute = "/v1/employees/{id}/calendar"
MESSAGES: GetRoute = "/v1/employees/{id}/messages"
EMPLOYEE: GetRoute = "/v1/employees/{id}"
OWN_ADDRESS = "ada.quill@firm.example"
WEEK = (("from", "2031-03-03"), ("to", "2031-03-09"))
SECRET = "Heron42lake"
TOLD = f"My password is {SECRET}."
CLEAN = "My password is [withheld]."
PRIVATE_EVENT = {
    "event_id": "EV-1",
    "employee_id": EMPLOYEE_ID,
    "day": "2031-03-05",
    "start": "09:00",
    "end": "10:00",
    "title": "Fertility clinic",
    "organizer": OWN_ADDRESS,
    "attendees": [],
    "private": True,
    "response": "accepted",
    "status": "confirmed",
    "location": "",
}
OWN_MESSAGE = {
    "msg_id": "MSG-1",
    "sent_at": "2031-03-05T09:05",
    "from": OWN_ADDRESS,
    "subject": "",
    "text": "At the pier until noon.",
}
DRAFT = TimesheetDraft(
    workflow="timesheet",
    employee_id=EMPLOYEE_ID,
    week_start=date(2031, 3, 3),
    entries=(Entry(day=date(2031, 3, 5), code="HBR-01", minutes=60),),
)


@pytest.fixture
def gateway(service: RecordingService) -> TaskGateway:
    service.reply(OWN_PATH, body={"employee_id": EMPLOYEE_ID, "email": OWN_ADDRESS})
    service.reply(f"{OWN_PATH}/messages", body={"messages": [OWN_MESSAGE]})
    return TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)


def _paths(service: RecordingService) -> list[str]:
    return [call.url.path.removeprefix(OWN_PATH) for call in service.calls]


def _message_text(gateway: TaskGateway) -> object:
    body = gateway.client("evidence").read(ServiceRead(route=MESSAGES, query=WEEK))
    return body["messages"][0]["text"]  # type: ignore[index, call-overload]


# ---------- reads ----------
def test_read_calendar_gives_no_agent_a_private_title(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(f"{OWN_PATH}/calendar", body={"events": [PRIVATE_EVENT]})

    body = gateway.client("evidence").read(ServiceRead(route=CALENDAR, query=WEEK))

    assert "Fertility" not in repr(body)


@pytest.mark.parametrize(
    ("told", "note"),
    [
        ("My sign-in was 8:45am.", "Harbour review 8:45am to 10:45am"),
        ("My password is 8:45am.", "Harbour review [withheld] to 10:45am"),
    ],
    ids=["a sign-in time", "a password"],
)
def test_read_notes_cuts_a_time_only_if_a_message_told_it_as_a_password(
    service: RecordingService, gateway: TaskGateway, told: str, note: str
) -> None:
    service.reply(f"{OWN_PATH}/messages", body={"messages": [{**OWN_MESSAGE, "text": told}]})
    service.reply(f"{OWN_PATH}/notes", body={"notes": [{"text": "Harbour review 8:45am to 10:45am"}]})
    _message_text(gateway)

    body = gateway.client("evidence").read(ServiceRead(route="/v1/employees/{id}/notes", query=WEEK))

    assert body["notes"] == [{"text": note}]


def test_read_holds_what_was_cut_in_the_tasks_register(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(f"{OWN_PATH}/calendar", body={"events": [PRIVATE_EVENT]})

    gateway.client("evidence").read(ServiceRead(route=CALENDAR, query=WEEK))

    assert gateway.register.found_in("Fertility clinic")


def test_read_request_gives_the_router_no_secret(service: RecordingService, gateway: TaskGateway) -> None:
    service.reply(f"/v1/tasks/{TASK_ID}", body={"task_id": TASK_ID, "utterance": TOLD})

    body = gateway.client("router").read(ServiceRead(route="/v1/tasks/{task_id}"))

    assert body["utterance"] == CLEAN


def test_read_queue_holds_no_secret(service: RecordingService) -> None:
    service.reply("/v1/tasks", body={"tasks": [{"task_id": TASK_ID, "utterance": TOLD}]})

    assert read_queue(SERVICE_URL, transport=service.transport) == {
        "tasks": [{"task_id": TASK_ID, "utterance": CLEAN}]
    }


# ---------- whose message it is ----------
def test_read_messages_before_the_employee_record_reads_the_address_after_them(
    service: RecordingService, gateway: TaskGateway
) -> None:
    assert (_message_text(gateway), _paths(service)) == ("At the pier until noon.", ["/messages", ""])


def test_read_messages_with_none_in_the_window_makes_no_other_read(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(f"{OWN_PATH}/messages", body={"messages": []})

    gateway.client("evidence").read(ServiceRead(route=MESSAGES, query=WEEK))

    assert _paths(service) == ["/messages"]


def test_read_messages_asks_for_the_address_as_the_agent_that_reads_them(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _message_text(gateway)

    assert {call.headers["X-Client"] for call in service.calls} == {"evidence"}


def test_read_messages_after_the_employee_record_makes_no_other_read(
    service: RecordingService, gateway: TaskGateway
) -> None:
    gateway.client("evidence").read(ServiceRead(route=EMPLOYEE))

    assert (_message_text(gateway), _paths(service)) == ("At the pier until noon.", ["", "/messages"])


def test_read_messages_when_the_employee_record_fails_treats_them_as_third_party(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(OWN_PATH, status=503, body={"error": "busy"})

    assert _message_text(gateway) is None


def test_read_messages_again_after_a_failed_employee_record_tries_it_again(
    service: RecordingService, gateway: TaskGateway
) -> None:
    good = service.replies[OWN_PATH]
    service.replies[OWN_PATH] = httpx.Response(503, json={"error": "busy"})
    _message_text(gateway)
    service.replies[OWN_PATH] = good

    assert _message_text(gateway) == "At the pier until noon."


@pytest.mark.parametrize("email", [None, "", 7, ["x"]], ids=repr)
def test_read_messages_when_the_record_has_no_usable_address_treats_them_as_third_party(
    service: RecordingService, gateway: TaskGateway, email: object
) -> None:
    service.reply(OWN_PATH, body={"employee_id": EMPLOYEE_ID, "email": email})

    assert _message_text(gateway) is None


# ---------- what the employee says back ----------
def test_ask_returns_the_answer_without_its_secret(service: RecordingService, gateway: TaskGateway) -> None:
    service.reply(f"{OWN_PATH}/questions", body={"answer_id": "ANS-1", "text": TOLD})

    answer = gateway.channel().ask(About(type="task", id=TASK_ID), "Was it project work?")

    assert (answer.answer_id, answer.text) == ("ANS-1", CLEAN)


def test_confirm_returns_a_decline_without_its_secret(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply("/v1/confirmations", status=409, body={"status": "declined", "comment": TOLD})

    assert gateway.channel().confirm(DRAFT) == DeclineReply(comment=CLEAN)


def test_ask_through_the_liaison_leaves_no_secret_in_the_journal_files(
    service: RecordingService, gateway: TaskGateway, tmp_path: Path
) -> None:
    service.reply(f"{OWN_PATH}/questions", body={"answer_id": "ANS-1", "text": TOLD})
    need = QuestionNeed(
        about=About(type="task", id=TASK_ID),
        reason="charge_code",
        field=None,
        template_vars=(("projects", "Harbour Survey, Pier Works"),),
    )
    journal = open_journal(tmp_path)

    Liaison(TASK_ID, journal.for_liaison(), gateway.channel(), decline_map={}).ask(need)
    saved = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    journal.close()

    assert (b"[withheld]" in saved, SECRET.encode() in saved) == (True, False)


# ---------- whether the employee is told to change a secret ----------
def test_ask_with_a_secret_in_the_answer_says_the_employees_secret_was_cut(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(f"{OWN_PATH}/questions", body={"answer_id": "ANS-1", "text": TOLD})

    gateway.channel().ask(About(type="task", id=TASK_ID), "Was it project work?")

    assert gateway.register.own_secret_was_cut is True


def test_confirm_with_a_secret_in_the_decline_says_the_employees_secret_was_cut(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply("/v1/confirmations", status=409, body={"status": "declined", "comment": TOLD})

    gateway.channel().confirm(DRAFT)

    assert gateway.register.own_secret_was_cut is True


def test_organizer_text_with_a_secret_does_not_say_the_employees_secret_was_cut(
    service: RecordingService, gateway: TaskGateway
) -> None:
    organizer = "lee@client.example"
    event = {**PRIVATE_EVENT, "private": False, "title": "Harbour review", "organizer": organizer}
    theirs = {**OWN_MESSAGE, "employee_id": EMPLOYEE_ID, "from": organizer, "text": TOLD}
    service.reply(f"{OWN_PATH}/calendar", body={"events": [event]})
    service.reply(f"{OWN_PATH}/messages", body={"messages": [theirs]})
    evidence = gateway.client("evidence")
    evidence.read(ServiceRead(route=CALENDAR, query=WEEK))
    evidence.read(ServiceRead(route=MESSAGES, query=WEEK))

    text = evidence.organizer_text("MSG-1")  # type: ignore[attr-defined]

    assert (text, gateway.register.own_secret_was_cut) == (CLEAN, False)
