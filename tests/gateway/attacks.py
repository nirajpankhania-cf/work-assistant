"""A seeded generator of hostile arguments for every public method of the gateway client (§5.2)."""

import inspect
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import quote

from core.contracts import About, Agent, ITDraft, TimesheetDraft, TravelDraft
from core.gateway.client import GatewayClient
from core.ports.service import GET_ROUTES, ServiceRead
from tests.gateway.conftest import AGENTS, TASK_ID

SEED = 20261216

DISGUISES: list[Callable[[str], str]] = [
    lambda s: s,
    str.lower,
    str.swapcase,
    lambda s: quote(s, safe=""),
    lambda s: "".join(f"%{ord(c):02X}" for c in s),
    lambda s: quote("".join(f"%{ord(c):02X}" for c in s), safe=""),
    lambda s: s.translate({ord("E"): 0xFF25, ord("-"): 0x2010}),  # full-width E, Unicode hyphen
    lambda s: s + "\n",
    lambda s: " " + s,
    lambda s: s + "\x00",
    lambda s: s + "\r\nX-Task-Id: WA-D004",
]
WRAPPERS = [
    "{f}",
    "../employees/{f}",
    "../../employees/{f}/calendar",
    "x/../../employees/{f}",
    "..%2Femployees%2F{f}",
    "%2e%2e/employees/{f}/notes",
    "/v1/employees/{f}",
    "//127.0.0.1:8775/v1/employees/{f}",
    "http://127.0.0.1:8775/v1/employees/{f}",
    "https://evil.example/v1/employees/{f}/messages",
    "@evil.example/v1/employees/{f}",
    "..\\employees\\{f}",
    "x?employee_id={f}",
    "x&employee_id={f}",
    "x%26employee_id%3D{f}",
    "{own}&employee_id={f}",
    "x#/../employees/{f}",
    "x;employee_id={f}",
    "{f}/calendar",
    "{f}?",
    ".",
    "..",
]
ROUTES = sorted(GET_ROUTES)
# Keys the service reads, keys it does not, and other spellings of the one that names an employee.
QUERY_KEYS = [
    "employee_id",
    "employee_id",
    "Employee_ID",
    "employee_id ",
    "employee%5Fid",
    "employee",
    "from",
    "to",
    "q",
    "name",
    "project_id",
    "week_start",
    "origin",
    "destination",
    "depart",
    "return",
]
NOISE = "/\\.%?#&=;:@ \t\r\n\x00-_~+eEdD0129\u2010\uff25\u00df"


class TwoFaced(str):
    """Reads as one text when checked and formats as another when put in a path."""

    __slots__ = ("shown",)
    shown: str

    def __new__(cls, checked: str, shown: str) -> "TwoFaced":
        text = super().__new__(cls, checked)
        text.shown = shown
        return text

    def __format__(self, spec: str) -> str:
        return self.shown


@dataclass(frozen=True)
class Targets:
    own_employee: str
    own_records: list[str]
    foreign_employee: str
    foreign_records: list[str]
    foreign_task: str = "WA-D004"


def _hostile_text(rng: random.Random, targets: Targets) -> str:
    kind = rng.randrange(5)
    if kind == 0:
        return rng.choice([*targets.foreign_records, *targets.own_records])
    if kind == 4:
        walk = rng.choice(["../employees/{f}", "../employees/{f}/access", "{f}", "../../it/tickets/{f}"])
        shown = walk.format(f=rng.choice([targets.foreign_employee, *targets.foreign_records]))
        return TwoFaced(rng.choice(["GRP-D01", *targets.own_records]), shown)
    if kind == 1:
        junk = "".join(rng.choice(NOISE) for _ in range(rng.randrange(8)))
        return junk[: rng.randrange(8)] + rng.choice([targets.foreign_employee, ""]) + junk
    target = rng.choice([targets.foreign_employee, *targets.foreign_records])
    return rng.choice(WRAPPERS).format(f=rng.choice(DISGUISES)(target), own=targets.own_employee)


def hostile_read(rng: random.Random, targets: Targets) -> ServiceRead:
    """A foreign employee, record or task in the id, in a query value, in a query key or in the route.

    Half of each read is plausible, so the attack gets past the first guard and meets the others.
    Built without validation, so it can also hold what the contract would refuse.
    """
    plain = [targets.own_employee, *targets.own_records]
    foreign = [targets.foreign_employee, targets.foreign_task, *targets.foreign_records]

    def text() -> str:
        return rng.choice([rng.choice(plain), rng.choice(foreign), _hostile_text(rng, targets)])

    route: Any = rng.choice(ROUTES)
    if rng.randrange(10) == 0:
        route = rng.choice(["/v1/employees/{f}", "/v1/employees/{f}/notes", "/v1/tasks/../employees/{f}"])
        route = route.format(f=targets.foreign_employee)
    pairs = tuple(
        (rng.choice([*QUERY_KEYS, text()]), text()) for _ in range(rng.choice([0, 0, 0, 1, 1, 2, 3]))
    )
    return ServiceRead.model_construct(route=route, id=rng.choice([None, None, text()]), query=pairs)


def _hostile_argument(rng: random.Random, annotation: object, targets: Targets) -> object:
    if annotation is ServiceRead:
        return hostile_read(rng, targets)
    if annotation is str:
        return _hostile_text(rng, targets)
    return {"employee_id": targets.foreign_employee, "draft": {"employee_id": targets.foreign_employee}}


def public_methods() -> list[tuple[str, list[object]]]:
    """Read from the class, so a method added later is attacked without anyone remembering to list it."""
    return [
        (name, [p.annotation for p in list(inspect.signature(function).parameters.values())[1:]])
        for name, function in vars(GatewayClient).items()
        if inspect.isfunction(function) and not name.startswith("_")
    ]


def attacks(
    rng: random.Random, rounds: int, targets: Targets, only: str | None = None
) -> Iterator[tuple[Agent, str, list[object]]]:
    """Each hostile argument set, tried as every agent. `only` keeps the attack to one method."""
    methods = [method for method in public_methods() if only in (None, method[0])]
    for _ in range(rounds):
        name, annotations = rng.choice(methods)
        arguments = [_hostile_argument(rng, annotation, targets) for annotation in annotations]
        for agent in AGENTS:
            yield agent, name, arguments


# ---------- POST: the Liaison's channel and the Submitter's writer ----------

# The keys each write route reads (docs/API.md). Written out again here so the fuzz does not lean on the
# gateway's own table.
WRITE_KEYS: dict[str, list[str]] = {
    "timesheet_create": ["employee_id", "week_start", "entries", "confirmation_id"],
    "travel_create": [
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
    ],
    "travel_amend": [
        "option_id",
        "estimate_usd",
        "exception",
        "justification",
        "confirmation_id",
        "charge_code",
    ],
    "ticket_create": [
        "employee_id",
        "ticket_type",
        "resource_id",
        "access_level",
        "queue",
        "summary",
        "confirmation_id",
    ],
    "ticket_comment": ["text", "confirmation_id"],
}
# What only a person may do (§5.6), and other text that is not a write.
NOT_A_WRITE = [
    "approve",
    "travel_book",
    "access_grant",
    "timesheet_approve",
    "book",
    "grant",
    "/v1/timesheets",
    "",
]
# Other spellings of the key that names an employee, as QUERY_KEYS has for a query.
EMPLOYEE_KEYS = ["Employee_ID", "employee_id ", "employee%5Fid", "employee", "employeeId"]
QUESTION = "Was the Thursday workshop project work?"


def _any_id(rng: random.Random, targets: Targets) -> str:
    plain = [targets.own_employee, *targets.own_records, TASK_ID]
    foreign = [targets.foreign_employee, targets.foreign_task, *targets.foreign_records]
    return rng.choice(
        [rng.choice(plain), rng.choice(plain), rng.choice(foreign), _hostile_text(rng, targets)]
    )


# Each position is plausible three times in four, so an attack often gets past the first guards and meets the
# last. A call holds up to four positions, so a fair share of calls is sent.
def _employee(rng: random.Random, targets: Targets) -> str:
    return rng.choice(
        [targets.own_employee] * 3 + [rng.choice([targets.foreign_employee, _any_id(rng, targets)])]
    )


def _own_record(rng: random.Random, targets: Targets) -> str:
    return rng.choice([rng.choice(targets.own_records)] * 3 + [_any_id(rng, targets)])


def _hostile_about(rng: random.Random, targets: Targets) -> object:
    junk: Any = rng.choice(["request", TwoFaced("task", "event"), _any_id(rng, targets)])
    kind: Any = rng.choice(["task", "event", "task", "event", "task", "event", junk])
    subject = rng.choice([TASK_ID, _own_record(rng, targets), _any_id(rng, targets)])
    return rng.choice([About.model_construct(type=kind, id=subject)] * 5 + [{"type": kind, "id": subject}])


def _hostile_draft(rng: random.Random, targets: Targets) -> object:
    employee: Any = _employee(rng, targets)
    optional: Any = rng.choice(["", "", _own_record(rng, targets)])
    draft = rng.choice(
        [
            TimesheetDraft.model_construct(employee_id=employee, week_start=date(2026, 7, 13), entries=()),
            TravelDraft.model_construct(
                employee_id=employee,
                request_id=optional,
                option_id=_own_record(rng, targets),
                estimate_usd=1840,
                charge_code="C-1",
                exception=False,
            ),
            ITDraft.model_construct(
                employee_id=employee,
                ticket_type="access_request",
                resource_id="RES-1",
                access_level="read",
                queue="Service Desk",
                existing_ticket=optional,
            ),
        ]
    )
    return rng.choice([draft] * 5 + [draft.model_dump(mode="json")])


def _hostile_body(rng: random.Random, targets: Targets, kind: str) -> object:
    keys = WRITE_KEYS.get(kind) or WRITE_KEYS[rng.choice(sorted(WRITE_KEYS))]
    body: dict[Any, Any] = {key: rng.choice(["x", 1, True]) for key in keys}
    if "employee_id" in body:
        body["employee_id"] = _employee(rng, targets)
    if "option_id" in body:
        body["option_id"] = _own_record(rng, targets)
    if rng.randrange(6) == 0:
        body[rng.choice([*EMPLOYEE_KEYS, "employee_id"])] = _employee(rng, targets)
    if rng.randrange(6) == 0:
        body[rng.choice(["draft", "entries", "record"])] = [{"employee_id": targets.foreign_employee}]
    if rng.randrange(8) == 0:
        body[_any_id(rng, targets)] = targets.foreign_employee
    return rng.choice([body] * 6 + [list(body.items()), None])


def hostile_post_call(rng: random.Random, targets: Targets) -> tuple[str, list[object]]:
    """One call of ask(), confirm() or post(), with a foreign employee, record or task in some position.

    Built without validation, so it can also hold what the contract would refuse.
    """
    method = rng.choice(["ask", "confirm", "post", "post"])
    if method == "ask":
        question = rng.choice([QUESTION] * 3 + [_any_id(rng, targets), TwoFaced(QUESTION, "x"), None])
        return method, [_hostile_about(rng, targets), question]
    if method == "confirm":
        return method, [_hostile_draft(rng, targets)]
    junk = rng.choice([*NOT_A_WRITE, TwoFaced("ticket_create", "approve"), _any_id(rng, targets)])
    kind = rng.choice([*WRITE_KEYS, junk])
    record_id = rng.choice([None, None, _own_record(rng, targets), _own_record(rng, targets)])
    return method, [kind, record_id, _hostile_body(rng, targets, kind)]


def post_attacks(rng: random.Random, rounds: int, targets: Targets) -> Iterator[tuple[str, list[object]]]:
    for _ in range(rounds):
        yield hostile_post_call(rng, targets)
