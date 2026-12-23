"""The one way a third party's text leaves the airlock: for M3, to the Evidence agent (ARCHITECTURE.md §5.3).

Each test below that ends in None attacks the way through: another sender, another employee, another window,
a private entry or another agent.
"""

import copy
import json
import pickle
from typing import Any

import pytest

from core.contracts import Agent
from core.gateway.client import EvidenceClient, TaskGateway
from core.ports.service import GetRoute, ServiceRead
from tests.gateway.conftest import (
    AGENTS,
    EMPLOYEE_ID,
    FOREIGN_EMPLOYEE_ID,
    SERVICE_URL,
    TASK_ID,
    RecordingService,
)

OWN = f"/v1/employees/{EMPLOYEE_ID}"
OWN_ADDRESS, ORGANIZER = "ada.quill@firm.example", "sam.okoro@client.example"
CALENDAR: GetRoute = "/v1/employees/{id}/calendar"
MESSAGES: GetRoute = "/v1/employees/{id}/messages"
WEEK = (("from", "2031-03-03"), ("to", "2031-03-07"))
TEXT = "The lantern review is off this week, sorry."
EVENT: dict[str, Any] = {
    "event_id": "EV-1",
    "employee_id": EMPLOYEE_ID,
    "day": "2031-03-05",
    "start": "09:00",
    "end": "10:00",
    "title": "Lantern review",
    "organizer": ORGANIZER,
    "attendees": [],
    "private": False,
    "response": "accepted",
    "status": "confirmed",
    "location": "",
}
MESSAGE: dict[str, Any] = {
    "msg_id": "MSG-1",
    "employee_id": EMPLOYEE_ID,
    "sent_at": "2031-03-05T09:05",
    "from": ORGANIZER,
    "subject": "",
    "text": TEXT,
}


class Week:
    """The window's calendar and messages, read as the Evidence agent reads them."""

    def __init__(self, service: RecordingService) -> None:
        service.reply(OWN, body={"employee_id": EMPLOYEE_ID, "email": OWN_ADDRESS})
        self._service = service
        self.gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)
        client = self.gateway.client("evidence")
        assert isinstance(client, EvidenceClient)
        self.client = client

    def calendar(self, *events: dict[str, Any]) -> "Week":
        self._service.reply(f"{OWN}/calendar", body={"events": list(events)})
        self.client.read(ServiceRead(route=CALENDAR, query=WEEK))
        return self

    def messages(self, *messages: dict[str, Any]) -> "Week":
        self._service.reply(f"{OWN}/messages", body={"messages": list(messages)})
        self.body = self.client.read(ServiceRead(route=MESSAGES, query=WEEK))
        return self

    def text(self, msg_id: str = "MSG-1") -> str | None:
        return self.client.organizer_text(msg_id)


@pytest.fixture
def week(service: RecordingService) -> Week:
    return Week(service)


def test_organizer_text_of_a_sender_with_an_entry_in_the_window_is_given(week: Week) -> None:
    assert week.calendar(EVENT).messages(MESSAGE).text() == TEXT


# ---------- everything else stays withheld ----------
@pytest.mark.parametrize(
    "event",
    [
        {"organizer": "lee.adeyemi@client.example"},
        {"organizer": None},
        {"private": True},
        {"private": None},
        {"employee_id": FOREIGN_EMPLOYEE_ID},
    ],
    ids=["another organizer", "no organizer", "private entry", "unknown privacy", "another employee's entry"],
)
def test_organizer_text_of_a_sender_with_no_open_entry_of_the_employee_is_withheld(
    week: Week, event: dict[str, Any]
) -> None:
    assert week.calendar({**EVENT, **event}).messages(MESSAGE).text() is None


@pytest.mark.parametrize(
    "message",
    [
        {"from": "kit.vance@elsewhere.example"},
        {"from": OWN_ADDRESS},
        {"employee_id": FOREIGN_EMPLOYEE_ID},
        {"employee_id": None},
        {"text": {"nested": TEXT}},
    ],
    ids=["another sender", "the employee", "another employee's message", "nobody's message", "not a text"],
)
def test_organizer_text_of_a_message_that_is_not_the_organizers_to_the_employee_is_withheld(
    week: Week, message: dict[str, Any]
) -> None:
    assert week.calendar(EVENT).messages({**MESSAGE, **message}).text() is None


def test_organizer_text_of_an_unknown_message_is_withheld(week: Week) -> None:
    assert week.calendar(EVENT).messages(MESSAGE).text("MSG-2") is None


def test_organizer_text_before_the_calendar_is_read_is_withheld(week: Week) -> None:
    assert week.messages(MESSAGE).text() is None


def test_organizer_text_of_an_organizer_of_an_earlier_window_only_is_withheld(week: Week) -> None:
    assert week.calendar(EVENT).messages(MESSAGE).calendar().text() is None


def test_organizer_text_of_a_message_of_an_earlier_window_only_is_withheld(week: Week) -> None:
    assert week.calendar(EVENT).messages(MESSAGE).messages().text() is None


@pytest.mark.parametrize("agent", [agent for agent in AGENTS if agent != "evidence"])
def test_client_of_any_other_agent_has_no_way_to_an_organizers_text(week: Week, agent: Agent) -> None:
    week.calendar(EVENT).messages(MESSAGE)

    assert not hasattr(week.gateway.client(agent), "organizer_text")


BROKEN: dict[str, tuple[Any, Any]] = {
    "no lists": ({}, {}),
    "lists that are not lists": ({"events": "none"}, {"messages": {"MSG-1": TEXT}}),
    "rows that are not rows": ({"events": [None, 7]}, {"messages": [None, "MSG-1"]}),
    "an organizer that is a list": (
        {"events": [{**EVENT, "organizer": [ORGANIZER]}]},
        {"messages": [MESSAGE]},
    ),
    "a message ID that is a list": ({"events": [EVENT]}, {"messages": [{**MESSAGE, "msg_id": ["MSG-1"]}]}),
    "a sender that is a list": ({"events": [EVENT]}, {"messages": [{**MESSAGE, "from": [ORGANIZER]}]}),
}


@pytest.mark.parametrize("shape", BROKEN)
def test_organizer_text_from_a_reply_of_an_unexpected_shape_is_withheld(
    service: RecordingService, week: Week, shape: str
) -> None:
    service.reply(f"{OWN}/calendar", body=BROKEN[shape][0])
    service.reply(f"{OWN}/messages", body=BROKEN[shape][1])

    for route in (CALENDAR, MESSAGES):
        week.client.read(ServiceRead(route=route, query=WEEK))

    assert week.text() is None


# ---------- and it leaves no trace ----------
def test_messages_read_for_the_evidence_agent_still_hold_no_third_party_text(week: Week) -> None:
    week.calendar(EVENT).messages(MESSAGE)

    assert "lantern" not in json.dumps(week.body).lower()


def test_organizer_text_that_was_given_is_still_caught_on_its_way_out(week: Week) -> None:
    given = week.calendar(EVENT).messages(MESSAGE).text()

    assert given is not None and week.gateway.register.found_in(f"They said: {given}")


def test_organizer_text_is_given_without_a_secret_in_it(week: Week) -> None:
    told = "The review is off. My password is Heron42lake."

    assert week.calendar(EVENT).messages({**MESSAGE, "text": told}).text() == (
        "The review is off. My password is [withheld]."
    )


def test_held_text_is_never_shown_copied_or_saved(week: Week) -> None:
    held = week.calendar(EVENT).messages(MESSAGE).gateway._organizers

    assert "lantern" not in repr(held).lower()
    for refused in (pickle.dumps, copy.copy):
        with pytest.raises(TypeError):
            refused(held)
