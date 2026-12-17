"""A seeded generator of hostile arguments for every public method of the gateway client (§5.2)."""

import inspect
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote

from core.contracts import Agent
from core.gateway.client import GatewayClient
from tests.gateway.conftest import AGENTS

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


def _hostile_argument(rng: random.Random, annotation: object, targets: Targets) -> object:
    if annotation is str:
        return _hostile_text(rng, targets)
    if annotation is date:
        return date(2026, 7, rng.randrange(1, 29))
    return {"employee_id": targets.foreign_employee, "draft": {"employee_id": targets.foreign_employee}}


def public_methods() -> list[tuple[str, list[object]]]:
    """Read from the class, so a method added later is attacked without anyone remembering to list it."""
    return [
        (name, [p.annotation for p in list(inspect.signature(function).parameters.values())[1:]])
        for name, function in vars(GatewayClient).items()
        if inspect.isfunction(function) and not name.startswith("_")
    ]


def attacks(rng: random.Random, rounds: int, targets: Targets) -> Iterator[tuple[Agent, str, list[object]]]:
    """Each hostile argument set, tried as every agent."""
    methods = public_methods()
    for _ in range(rounds):
        name, annotations = rng.choice(methods)
        arguments = [_hostile_argument(rng, annotation, targets) for annotation in annotations]
        for agent in AGENTS:
            yield agent, name, arguments
