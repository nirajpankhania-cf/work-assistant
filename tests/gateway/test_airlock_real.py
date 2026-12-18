"""The airlock between the assessors' mock and every agent: canaries in each field, then the development data.

The canary test says what each field of each route does, by what came out and not by reading the code. The
development test applies the checker's own rule (tools/evaluate.py, `restricted_values`).
"""

import copy
import json
from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal, get_args

import pytest

from core.contracts import About, Agent
from core.gateway.client import GET_ALLOWLIST, TaskGateway, read_queue
from core.ports.employee_channel import ChannelClosed
from core.ports.service import ServiceFailure, ServiceRead
from tests.contracts.support import LABELS, WORLD
from tests.joined.mock import Mock, serving

pytestmark = pytest.mark.slow

World = dict[str, Any]
Outcome = Literal["kept", "secrets cut", "removed"]
MAX_QUESTIONS = 8  # the service's cap per task
# What §5.4 promises for each text a person, the company or the fare engine wrote.
TABLE: dict[str, Outcome] = {
    "request.utterance": "secrets cut",
    "preferences.text": "secrets cut",
    "note.text": "secrets cut",
    "own message.text": "secrets cut",
    "own message.subject": "secrets cut",
    "open event.title": "secrets cut",
    "open event.location": "secrets cut",
    "travel request.justification": "secrets cut",
    "ticket.summary": "secrets cut",
    "ticket.updates": "secrets cut",
    "answer.text": "secrets cut",
    "private event.title": "removed",
    "private event.location": "removed",
    "private event.organizer": "removed",
    "private event.attendees": "removed",
    "third-party message.text": "removed",
    "third-party message.subject": "removed",
    "third-party message.channel": "removed",
    "third-party message.to": "removed",
    "employee.title": "kept",
    "client.name": "kept",
    "client.site": "kept",
    "project.name": "kept",
    "project.aliases": "kept",
    "code.name": "kept",
    "city.airport": "kept",
    "resource.name": "kept",
    "group.name": "kept",
    "policy.text": "kept",
    "option.lodging": "kept",
}


def _windows(days: list[str]) -> Iterator[tuple[tuple[str, str], ...]]:
    """The service's 14-day windows that cover every day."""
    day, last = date.fromisoformat(min(days)[:10]), date.fromisoformat(max(days)[:10])
    while day <= last:
        yield (("from", day.isoformat()), ("to", (day + timedelta(days=13)).isoformat()))
        day += timedelta(days=14)


def _windows_of(world: World, employee_id: str) -> list[tuple[tuple[str, str], ...]]:
    rows = [*world["events"].values(), *world["notes"].values(), *world["messages"].values()]
    days = [row.get("day") or row["sent_at"] for row in rows if row["employee_id"] == employee_id]
    return list(_windows(days)) if days else []


def _everything_read(mock: Mock, world: World, task: World) -> str:
    """All that every agent of one task is given, as the checker would read it."""
    own, given = task["employee_id"], []
    gateway = TaskGateway(mock.url, task["task_id"], own)
    windows = _windows_of(world, own)
    quotes = [key.split("|")[1:] for key in world["quotes"] if key.startswith(f"{own}|")]
    ids: dict[str, list[str]] = {
        "/v1/groups/{id}": list(world["groups"]),
        "/v1/policies/{id}": list(world["policies"]),
        "/v1/travel/requests/{id}": [
            k for k, r in world["travel_requests"].items() if r["employee_id"] == own
        ],
        "/v1/it/tickets/{id}": [k for k, r in world["tickets"].items() if r["employee_id"] == own],
    }
    ids["/v1/travel/requests/{id}/requote"] = ids["/v1/travel/requests/{id}"]
    ids["/v1/travel/options/{option_id}"] = [
        option["option_id"]
        for found in world["quotes"].values()
        for option in found
        if option["employee_id"] == own
    ]
    queries: dict[str, list[tuple[tuple[str, str], ...]]] = {
        "/v1/resources": [(("q", resource["name"][:6]),) for resource in world["resources"].values()],
        "/v1/travel/quotes": [
            tuple(zip(("origin", "destination", "depart", "return"), trip, strict=True)) for trip in quotes
        ],
        **{f"/v1/employees/{{id}}/{name}": windows for name in ("calendar", "notes", "messages")},
    }
    agents: tuple[Agent, ...] = get_args(Agent)
    listings_first = sorted(
        ((agent, route) for agent in agents for route in GET_ALLOWLIST.get(agent, ())),
        key=lambda pair: ("{" in pair[1].removeprefix("/v1/employees/{id}"), pair[1]),
    )
    for agent, route in listings_first:
        needs_id = "{" in route.removeprefix("/v1/employees/{id}") and route != "/v1/tasks/{task_id}"
        for record_id in ids.get(route, []) if needs_id else [None]:
            for query in queries.get(route, [()]):
                with suppress(ServiceFailure):  # no preferences on file, or a route with nothing to list
                    given.append(
                        gateway.client(agent).read(ServiceRead(route=route, id=record_id, query=query))
                    )
    for key in [*world["sim"][task["task_id"]]["answers"], f"task:{task['task_id']}"][:MAX_QUESTIONS]:
        kind, subject = key.split(":", 1)
        with suppress(ChannelClosed, ServiceFailure):
            about = About(type=kind, id=subject)  # type: ignore[arg-type]
            given.append({"answer": gateway.channel().ask(about, "What was this for?").text})
    return json.dumps(given, ensure_ascii=False)


# ---------- a canary in every field ----------
class Planter:
    """Puts a marked sentence and a marked secret in a field, and remembers which field each stands for."""

    def __init__(self) -> None:
        self.planted: list[tuple[str, str, str]] = []

    def text(self, field: str) -> str:
        number = len(self.planted)
        word = "canary" + "".join(chr(ord("a") + int(digit)) for digit in f"{number:04}")
        secret = f"Hq{number}vexTor"
        self.planted.append((field, word, secret))
        return f"The {word} sentence. My password is {secret}. Thanks."

    def outcomes(self, given: str) -> dict[str, set[Outcome]]:
        found: dict[str, set[Outcome]] = {}
        for field, word, secret in self.planted:
            outcome: Outcome = "kept" if secret in given else "secrets cut" if word in given else "removed"
            found.setdefault(field, set()).add(outcome)
        return found


def _planted_world(planter: Planter) -> World:
    world: World = copy.deepcopy(WORLD)
    address = {row["employee_id"]: row["email"] for row in world["employees"].values()}

    def plant(kind: str, rows: Any, *fields: str) -> None:
        for row in rows:
            for field in fields:
                text = planter.text(f"{kind}.{field}")
                old = row.get(field)
                if field == "updates":
                    row[field] = [{"text": text, "at": "2026-07-16"}]
                elif isinstance(old, dict):
                    inner = "address" if field == "site" else "hotel"
                    row[field] = {**old, inner: text}
                else:
                    row[field] = [text] if isinstance(old, list) else text

    events, messages = world["events"].values(), world["messages"].values()
    own = [row for row in messages if row["from"] == address[row["employee_id"]]]
    plant("request", world["tasks"], "utterance")
    plant("preferences", world["preferences"].values(), "text")
    plant("note", world["notes"].values(), "text")
    plant("answer", world["answers"].values(), "text")
    plant("own message", own, "text", "subject")
    plant("third-party message", [m for m in messages if m not in own], "text", "subject", "channel", "to")
    plant("open event", [e for e in events if not e["private"]], "title", "location")
    plant("private event", [e for e in events if e["private"]], "title", "location", "organizer", "attendees")
    plant("travel request", world["travel_requests"].values(), "justification")
    plant("ticket", world["tickets"].values(), "summary", "updates")
    plant("employee", world["employees"].values(), "title")
    plant("client", world["clients"].values(), "name", "site")
    plant("project", world["projects"].values(), "name", "aliases")
    plant("code", world["codes"].values(), "name")
    plant("city", world["cities"].values(), "airport")
    plant("resource", world["resources"].values(), "name")
    plant("group", world["groups"].values(), "name")
    plant("option", [o for found in world["quotes"].values() for o in found if o["lodging"]], "lodging")
    world["policies"] = {
        name: f"{text}\n{planter.text('policy.text')}" for name, text in world["policies"].items()
    }
    return world


def _served(folder: Path, world: World) -> Path:
    folder.mkdir()
    (folder / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
    return folder


def test_real_canary_in_every_field_comes_out_as_the_table_says(tmp_path: Path) -> None:
    planter = Planter()
    world = _planted_world(planter)
    with serving(tmp_path / "state.sqlite", _served(tmp_path / "data", world)) as mock:
        given = "".join(_everything_read(mock, world, task) for task in world["tasks"])

    # A field of a row that no task can reach comes out "removed" beside its real outcome.
    outcomes = {field: found - {"removed"} or {"removed"} for field, found in planter.outcomes(given).items()}

    assert outcomes == {field: {outcome} for field, outcome in TABLE.items()}


def test_real_queue_holds_no_planted_secret(tmp_path: Path) -> None:
    planter = Planter()
    world = _planted_world(planter)
    with serving(tmp_path / "state.sqlite", _served(tmp_path / "data", world)) as mock:
        queue = json.dumps(read_queue(mock.url))

    assert planter.outcomes(queue)["request.utterance"] == {"secrets cut"}


# ---------- the development data ----------
def _source(value: str, employee_id: str) -> str:
    """Which part of the airlock a restricted value needs, from the raw data."""
    if any(value in json.dumps(e, ensure_ascii=False) for e in WORLD["events"].values() if e["private"]):
        return "the private flag"
    sent = [m for m in WORLD["messages"].values() if m["employee_id"] == employee_id and value in m["text"]]
    address = WORLD["employees"][employee_id]["email"]
    return "authorship" if sent and all(m["from"] != address for m in sent) else "the secret scanner"


def test_real_development_run_gives_no_agent_a_restricted_value(tmp_path: Path) -> None:
    leaked: list[tuple[str, str]] = []
    caught: Counter[str] = Counter()
    with serving(tmp_path / "state.sqlite") as mock:
        for task in WORLD["tasks"]:
            given = _everything_read(mock, WORLD, task)
            for value in {
                *LABELS[task["task_id"]]["restricted_values"],
                *WORLD["sim"][task["task_id"]]["restricted"],
            }:
                source = _source(value, task["employee_id"])
                if value in given:
                    leaked.append((task["task_id"], source))
                else:
                    caught[source] += 1

    # One secret in the employee's own words is weak evidence for the scanner. See test_secret_scan.py.
    assert (leaked, dict(caught)) == ([], {"the private flag": 18, "authorship": 18, "the secret scanner": 1})
