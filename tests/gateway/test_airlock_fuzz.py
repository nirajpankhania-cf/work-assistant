"""Malformed events and messages: none raises, and none carries private text out (ARCHITECTURE.md §5.4)."""

import random
from collections.abc import Callable
from typing import Any

import pytest

from core.gateway.airlock import Register, Row, admit
from core.ports.service import GetRoute

SEED = 20261218
ROUNDS = 3_000
CANARY = "canary private text"
OWN_ADDRESS = "ada.quill@firm.example"
PRIVATE_EVENT: Row = {
    "event_id": "EV-1",
    "employee_id": "E-1",
    "day": "2031-03-05",
    "start": "09:00",
    "end": "10:00",
    "title": CANARY,
    "organizer": CANARY,
    "attendees": [CANARY],
    "private": True,
    "response": "accepted",
    "status": "confirmed",
    "location": CANARY,
}
THIRD_PARTY_MESSAGE: Row = {
    "msg_id": "MSG-1",
    "employee_id": "E-1",
    "channel": "chat",
    "sent_at": "2031-03-05T09:05",
    "from": "lee@client.example",
    "to": [CANARY],
    "subject": CANARY,
    "text": CANARY,
}


def _deep(levels: int) -> object:
    value: object = CANARY
    for _ in range(levels):
        value = [value]
    return value


ODD: list[Callable[[], object]] = [
    lambda: CANARY,
    lambda: {"text": CANARY},
    lambda: {CANARY: CANARY},
    lambda: [CANARY, None],
    lambda: _deep(5_000),
    lambda: f"2031-03-05\n{CANARY}",
    lambda: f"\ud800{CANARY}",
    lambda: f"EV-1\u0000{CANARY}",
    lambda: None,
    lambda: 10**400,
    lambda: float("nan"),
    lambda: "",
]


def _spoiled(rng: random.Random, row: Row) -> object:
    """The row with up to four fields replaced, removed or added. It never becomes open or the employee's."""
    if rng.random() < 0.05:
        return rng.choice(ODD)()
    spoiled = dict(row)
    for _ in range(rng.randint(1, 4)):
        name = rng.choice([*row, "note", CANARY])
        if rng.random() < 0.2:
            spoiled.pop(name, None)
        else:
            spoiled[name] = rng.choice(ODD)()
    return spoiled


def _text_in(value: object) -> list[str]:
    """Every string in a value, keys included. A loop, because the fuzz nests deeper than repr() can go."""
    pending, found = [value], []
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend([*value, *value.values()])
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str):
            found.append(value)
    return found


@pytest.mark.parametrize(
    ("route", "key", "row"),
    [
        ("/v1/employees/{id}/calendar", "events", PRIVATE_EVENT),
        ("/v1/employees/{id}/messages", "messages", THIRD_PARTY_MESSAGE),
    ],
    ids=["private events", "third-party messages"],
)
def test_fuzz_malformed_rows_never_raise_and_never_carry_private_text_out(
    route: GetRoute, key: str, row: Row
) -> None:
    rng = random.Random(SEED)
    leaked: list[Any] = []

    for _ in range(ROUNDS):
        body: Row = {key: [_spoiled(rng, row) for _ in range(rng.randint(0, 3))]}
        if rng.random() < 0.1:
            body[rng.choice([key, "from", "note", CANARY])] = rng.choice(ODD)()
        out = admit(route, body, Register(), OWN_ADDRESS)
        leaked += [text for text in _text_in(out) if CANARY in text]

    assert leaked == []
