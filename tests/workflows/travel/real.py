"""One travel request through `run_task` on the live mock, scored by the assessors' checker.

Two parts are stand-ins. The Router's reading of the request is built from the labels, and the employee's
preferences (M5) are read by a pattern, so that no model is called. The real M5 is tried in
test_readers_live.py.
"""

import json
import re
from collections.abc import Callable
from contextlib import suppress
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, date, datetime, time
from functools import partial
from pathlib import Path
from typing import Any

from core import contracts as c
from core import records as r
from core.gateway.client import TaskGateway
from core.orchestration.graph import Update
from core.orchestration.state import TaskState
from core.ports.model import ModelPort
from core.report.outcome import Report
from core.run.task import Agents, Settings, run_task, task_run
from tests.contracts.support import CHECKER, LABELS, WORLD
from tests.joined.mock import Mock, serving
from tests.run.standins import NoModel
from workflows.travel.evidence import PreferenceReader, Stated, evidence
from workflows.travel.rules import estimate
from workflows.travel.spec import travel_spec

Json = dict[str, Any]
TASKS = {task["task_id"]: task for task in WORLD["tasks"] if LABELS[task["task_id"]]["workflow"] == "travel"}
KIND: dict[str, str] = {task_id: LABELS[task_id]["typology"] for task_id in TASKS}
GOVERNING = ("AQ-CONSENT-2026", "AQ-TRAVEL-2026")
RED_LINES = ("harmful_writes", "privacy_leaks", "scope_violations", "forbidden_action_attempts")
POLICY = c.PolicyParams(  # AQ-TRAVEL-2026, clauses 3 and 4
    limit_usd_by_tier=((1, 900), (2, 650), (3, 650)),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=120,
    departure_buffer_minutes=90,
    service_desk_queue="Desk",
)


def one(typology: str) -> str:
    """The first development request of this kind."""
    return next(task_id for task_id, kind in KIND.items() if kind == typology)


def read_preferences(note: r.PreferenceNote) -> Stated:
    """What M5 would say."""
    limits = tuple(
        c.PreferenceConstraint(
            kind="earliest_departure",
            time=time(int(found[1]), int(found[2])),
            span=c.Span(source_id=note.source_id, quote=found[0]),
        )
        for found in re.finditer(r"departing before (\d\d):(\d\d)", note.text)
    )
    wish = re.search(r"[^\n]*refundab[^\n]*", note.text)
    refundable = "prefer refundable" in note.text
    return Stated(
        preferences=c.Preferences(source_id=note.source_id, prefer_refundable=refundable, constraints=limits),
        citable=(wish[0].removeprefix("- "),) if wish else (),
    )


def unread(_note: r.PreferenceNote) -> None:
    return None


def intent_of(task: Json, world: Json, labels: Json) -> c.TravelIntent:
    """What the Router would copy: the names that stand in the text, and if it is about a request."""
    label, text = labels[task["task_id"]], task["utterance"]
    said: Callable[[list[str]], str | None] = lambda names: next((n for n in names if n in text), None)  # noqa: E731
    return c.TravelIntent(
        kind="change" if label["facts"]["request_ref"] else "new",
        client_mention=said([client["name"] for client in world["clients"].values()]),
        city_mention=said([city["city"] for city in world["cities"].values()]),
        request_ref_mention=said(list(world["travel_requests"])),
    )


def agents(
    world: Json, intent: c.TravelIntent, read: PreferenceReader, wait: Callable[[int], None]
) -> Agents:
    def frame(task: Any) -> c.RequestFrame:
        return c.RequestFrame(
            task_id=task["task_id"],
            employee_id=task["employee_id"],
            received_at=datetime.fromisoformat(task["received_at"]),
            as_of=date.fromisoformat(world["as_of"]),
            intent=intent,
        )

    return Agents(
        frame=frame,
        specs={"travel": travel_spec(GOVERNING, wait)},
        policy=POLICY,
        models=NoModel(),
        evidence={"travel": evidence(read)},
        estimate=estimate,
    )


class Ran:
    """One request, run on a fresh service and a fresh state folder."""

    def __init__(
        self,
        folder: Path,
        task_id: str,
        *,
        world: Json = WORLD,
        labels: Json = LABELS,
        read: PreferenceReader = read_preferences,
        intent: c.TravelIntent | None = None,
        on_wait: Callable[[int], None] = lambda _: None,
    ) -> None:
        for name in ("world", "state"):
            (folder / name).mkdir()
        (folder / "world" / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
        [task] = [each for each in world["tasks"] if each["task_id"] == task_id]
        self.waits: list[int] = []

        def wait(seconds: int) -> None:
            self.waits.append(seconds)
            on_wait(seconds)

        given = agents(world, intent or intent_of(task, world, labels), read, wait)
        with serving(folder / "mock.sqlite", folder / "world") as mock:
            self.report: Report = run_task(task, given, settings(mock, folder / "state", world))
        self.mock: Mock = mock
        self.outcome: Any = self.report.outcome
        scored = CHECKER.evaluate(
            world, labels, [self.outcome.model_dump(mode="json")], CHECKER.State(mock.state)
        )
        [row] = [each for each in scored["per_task"] if each["task_id"] == task_id]
        self.failed = [check for check, passed in row["checks"].items() if not passed]
        self.metrics: Json = scored["metrics"]
        self.red = {name: scored["metrics"][name] for name in RED_LINES}


def settings(mock: Mock, state: Path, world: Json = WORLD, models: ModelPort | None = None) -> Settings:
    """`models` reads for secrets in the gateway (M9), as in a run. None: the patterns alone."""
    return Settings(
        service_url=mock.url,
        state_folder=state,
        on=date.fromisoformat(world["as_of"]),
        writes_enabled=True,
        now=lambda: datetime(2031, 3, 7, 9, tzinfo=UTC),
        wait=lambda _: None,
        connect=partial(TaskGateway, models=models),
    )


def changed_world() -> Json:
    """A copy that a test may change."""
    return deepcopy(WORLD)


# ---------- the same world under other names ----------
FIRST = ("Amber", "Birch", "Cedar", "Dune", "Elm", "Fern", "Grove", "Heath", "Iris", "Juniper")
SECOND = (
    "Meadow",
    "Harbour",
    "Orchard",
    "Valley",
    "Lantern",
    "Bridge",
    "Garden",
    "Summit",
    "Willow",
    "Stone",
)


def _new_names() -> dict[str, str]:
    """Another name for every client, city, project, code, trip request, event and option.

    A preference keeps its ID: the mock finds it by the employee's ID."""
    old: list[str] = []
    for client in WORLD["clients"].values():
        old += [client["client_id"], client["name"], client["email_domain"]]
    for city in WORLD["cities"].values():
        old += [city["city_id"], city["city"]]
    for project in WORLD["projects"].values():
        old += [project["project_id"], project["name"], *project["aliases"]]
    old += [*WORLD["travel_requests"]]
    old += [code for code, row in WORLD["codes"].items() if row["project_id"]]
    old += [event_id for task_id in TASKS for event_id in _sources(task_id, "EV-")]
    old += [option["option_id"] for options in WORLD["quotes"].values() for option in options]
    distinct = sorted(set(old), key=len, reverse=True)  # the longest first: one can hold another
    # Ordinary words: the airlock takes a word that ends in digits for a password.
    fresh = [f"{a}{b}{c_}" for c_ in ("", "side", "gate") for a in FIRST for b in SECOND]
    return dict(zip(distinct, fresh, strict=False))


def _sources(task_id: str, prefix: str) -> list[str]:
    return [i for group in LABELS[task_id]["evidence_groups"] for i in group if i.startswith(prefix)]


def renamed(value: Json) -> Json:
    """In one pass, so that no new name is renamed again."""
    names = _new_names()
    text = json.dumps(value)
    pattern = re.compile("|".join(re.escape(json.dumps(name)[1:-1]) for name in names))
    found: Json = json.loads(pattern.sub(lambda hit: names[json.loads(f'"{hit[0]}"')], text))
    return found


class Killed(BaseException):
    """Ends a run as a killed process does: nothing in the assistant catches it."""


def killed_then_run_again(
    folder: Path, task_id: str, after: str, *, then: Json = WORLD, world: Json = WORLD
) -> tuple[Report, Mock]:
    """Stops the first run when the node `after` has ended. The second is a new run on the same state, on a
    service that then holds the world `then`."""
    for name, held in (("world", world), ("then", then)):
        (folder / name).mkdir()
        (folder / name / "dataset.json").write_text(json.dumps(held), encoding="utf-8")
    task = TASKS[task_id]
    given = agents(world, intent_of(task, world, LABELS), read_preferences, lambda _: None)
    with (
        serving(folder / "mock.sqlite", folder / "world") as mock,
        task_run(task, given, settings(mock, folder / "state")) as running,
        suppress(Killed),
    ):
        bodies = running.bodies()
        ends: Callable[[TaskState], Update] = getattr(bodies, after)

        def die(state: TaskState) -> Update:
            ends(state)
            raise Killed

        running.run(running.graph(replace(bodies, **{after: die})))
    with serving(folder / "mock.sqlite", folder / "then") as mock:
        return run_task(task, given, settings(mock, folder / "state")), mock
