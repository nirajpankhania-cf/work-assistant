"""Every GET route the service serves is classified by the gateway (§2.3, §5.6).

The service keeps no route list, so one is drawn from it: the path words come from the source of its
GET handler, and every sequence of those words and of real IDs is put to that handler directly.
A route the handler answers with anything but 404 is a route it serves.
"""

import ast
import importlib.util
import itertools
import json
import re
from enum import Enum
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest

from core.contracts import Agent
from core.gateway import client as gateway_client
from core.gateway.client import GET_ALLOWLIST
from core.ports.service import GET_ROUTES

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "tools" / "runtime.py"
DATA = ROOT / "data" / "dev"
ID = "{id}"
# §2.3 names no agent for these. They are classified, and on no list.
ON_NO_LIST = {
    "/v1/employees",
    "/v1/clients/{id}",
    "/v1/projects/{id}",
    "/v1/codes/{code}",
    "/v1/cities/{id}",
    "/v1/resources/{id}",
}
PEOPLE_ONLY = re.compile(r"approv|book|grant|decide", re.IGNORECASE)


def _runtime() -> ModuleType:
    spec = importlib.util.spec_from_file_location("service_runtime", RUNTIME)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _path_words() -> set[str]:
    """Every string the GET handler compares a path part with."""
    handler = next(
        node
        for node in ast.walk(ast.parse(RUNTIME.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef) and node.name == "route_get"
    )
    words: set[str] = set()
    for compare in (node for node in ast.walk(handler) if isinstance(node, ast.Compare)):
        names = {node.id for node in ast.walk(compare.left) if isinstance(node, ast.Name)}
        if names & {"parts", "p", "sub"}:
            words |= {
                node.value
                for comparator in compare.comparators
                for node in ast.walk(comparator)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
            }
    return words


def _real_ids(runtime: ModuleType, state: Path) -> tuple[str, list[str]]:
    """A task, and one real ID of every kind, so no route answers 404 only for want of a record."""
    world = json.loads((DATA / "dataset.json").read_text(encoding="utf-8"))
    task = next(t for t in world["tasks"] if f"PREF-{t['employee_id']}" in world["preferences"])
    employee = task["employee_id"]
    with runtime.connect(state) as db:
        body = json.dumps({"timesheet_id": "TS-PROBE", "employee_id": employee, "week_start": "2026-07-13"})
        db.execute("INSERT INTO records(record_id, system, body) VALUES('TS-PROBE', 'timesheet', ?)", (body,))
    kinds = [
        "groups",
        "clients",
        "projects",
        "codes",
        "cities",
        "resources",
        "policies",
        "travel_requests",
        "tickets",
    ]
    option = next(o["option_id"] for options in world["quotes"].values() for o in options)
    return task["task_id"], [
        task["task_id"],
        employee,
        "TS-PROBE",
        option,
        *(next(iter(world[k])) for k in kinds),
    ]


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> set[str]:
    runtime = _runtime()
    state = tmp_path_factory.mktemp("routes") / "state.sqlite"
    server = runtime.create_server(DATA, state, port=0)
    server.server_close()  # only the handler class is used; nothing is sent over a socket
    task_id, ids = _real_ids(runtime, state)
    handler: Any = object.__new__(server.RequestHandlerClass)
    handler.headers = {"X-Task-Id": task_id}
    query = {"q": "aaa", "from": "2026-07-13", "to": "2026-07-19", "employee_id": ids[1]}
    tokens = [*sorted(_path_words()), *ids]

    def answers(parts: tuple[str, ...]) -> bool:
        status: int = handler.route_get(list(parts), dict(query))[0]
        return status != 404

    def shape(parts: tuple[str, ...]) -> str:
        return "/" + "/".join(ID if part in ids else part for part in parts)

    found = [
        parts
        for length in (1, 2, 3, 4)
        for parts in itertools.product(tokens, repeat=length)
        if (length == 1 or parts[0] == "v1") and answers(parts)
    ]
    # The longest route has five parts. Only a route that already answers is worth one more part.
    found += [
        (*parts, token) for parts in found if len(parts) == 4 for token in tokens if answers((*parts, token))
    ]
    return {shape(parts) for parts in found}


def _classified() -> set[str]:
    return {re.sub(r"\{\w+\}", ID, route) for route in GET_ROUTES}


def _tail_ignored(shape: str) -> bool:
    """The service ignores whatever follows these two, so each such path is the shorter route."""
    return re.fullmatch(r"/v1/(employees/\{id\}/[a-z]+|it/tickets/\{id\})/.+", shape) is not None


def test_path_words_are_read_from_the_services_get_handler() -> None:
    assert {"health", "v1", "employees", "calendar", "requote", "tickets"} <= _path_words()


def test_every_route_the_service_serves_is_classified_by_the_gateway(served: set[str]) -> None:
    assert {shape for shape in served if not _tail_ignored(shape)} == _classified()


def test_path_with_an_ignored_tail_is_served_as_the_classified_route_before_it(served: set[str]) -> None:
    tails = {shape for shape in served if _tail_ignored(shape)}

    assert tails and {shape.rsplit("/", 1)[0] for shape in tails} <= _classified()


def test_route_that_section_2_3_gives_to_no_agent_is_on_no_list() -> None:
    assert GET_ROUTES - set().union(*GET_ALLOWLIST.values()) == ON_NO_LIST


def test_no_list_holds_an_approve_book_or_grant_route() -> None:
    listed = set().union(*GET_ALLOWLIST.values())

    assert [template for template in listed if PEOPLE_ONLY.search(template)] == []


# ---------- one list of agents, one list of routes ----------


def test_gateway_defines_no_agent_or_route_enum_of_its_own() -> None:
    own = [
        name
        for name, value in vars(gateway_client).items()
        if isinstance(value, type) and issubclass(value, Enum) and value.__module__ == gateway_client.__name__
    ]

    assert own == []


def test_allowlist_names_only_the_shared_agents_and_the_shared_routes() -> None:
    listed = set().union(*GET_ALLOWLIST.values())

    assert (set(GET_ALLOWLIST) - set(get_args(Agent)), listed - GET_ROUTES) == (set(), set())
