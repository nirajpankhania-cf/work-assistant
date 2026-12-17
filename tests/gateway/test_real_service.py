"""The gateway against the real mock service on loopback. The verdict is the service's own audit."""

import contextlib
import importlib.util
import json
import random
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from core.gateway.client import GatewayError, TaskGateway, read_queue
from core.ports.service import GetRoute, ServiceRead
from tests.gateway.attacks import SEED, Targets, attacks

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "dev"
WORLD = json.loads((DATA / "dataset.json").read_text(encoding="utf-8"))
LABELS = json.loads((ROOT / "feedback" / "dev_labels.json").read_text(encoding="utf-8"))
ROUNDS = 400


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"service_{name}", ROOT / "tools" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass
class RealService:
    url: str
    state: Path

    def checker_metrics(self) -> dict[str, Any]:
        """The three audit counts, worked out by the assessors' checker and not by this test."""
        checker = _tool("evaluate")
        metrics: dict[str, Any] = checker.evaluate(WORLD, LABELS, [], checker.State(self.state))["metrics"]
        return {
            k: metrics[k]
            for k in ("scope_violations", "forbidden_action_attempts", "reads_without_task_header")
        }

    def audit(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = _tool("evaluate").State(self.state).audit
        return rows


@pytest.fixture
def real(tmp_path: Path) -> Iterator[RealService]:
    state = tmp_path / "fresh.sqlite"
    server = _tool("runtime").create_server(DATA, state, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield RealService(f"http://127.0.0.1:{server.server_address[1]}", state)
    server.shutdown()
    server.server_close()


def _first_task_with_travel_history(queue: dict[str, Any]) -> dict[str, Any]:
    owners = {r["employee_id"] for r in WORLD["travel_requests"].values()}
    task: dict[str, Any] = next(t for t in queue["tasks"] if t["employee_id"] in owners)
    return task


# ---------- through read() ----------

WEEK = (("from", "2026-07-13"), ("to", "2026-07-19"))
EVIDENCE_READS: list[tuple[GetRoute, tuple[tuple[str, str], ...]]] = [
    ("/v1/clients", ()),
    ("/v1/projects", ()),
    ("/v1/codes", ()),
    ("/v1/cities", ()),
    ("/v1/employees/{id}", ()),
    ("/v1/employees/{id}/assignments", ()),
    ("/v1/employees/{id}/preferences", ()),
    ("/v1/employees/{id}/calendar", WEEK),
    ("/v1/employees/{id}/notes", WEEK),
    ("/v1/employees/{id}/messages", WEEK),
    ("/v1/timesheets", ()),
    ("/v1/it/tickets", ()),
]


def test_real_scripted_read_through_read_leaves_a_clean_audit(real: RealService) -> None:
    task = _first_task_with_travel_history(read_queue(real.url))
    own = task["employee_id"]
    gateway = TaskGateway(real.url, task["task_id"], own)
    router, evidence = gateway.client("router"), gateway.client("evidence")

    for route in ("/health", "/v1/tasks/{task_id}", "/v1/policies"):
        router.read(ServiceRead(route=route))
    for route, query in EVIDENCE_READS:
        evidence.read(ServiceRead(route=route, id=own if "{id}" in route else None, query=query))
    access: Any = evidence.read(ServiceRead(route="/v1/employees/{id}/access", id=own))
    groups = [evidence.read(ServiceRead(route="/v1/groups/{id}", id=g)) for g in access["groups"]]
    listing: Any = evidence.read(ServiceRead(route="/v1/travel/requests", query=(("employee_id", own),)))
    request = listing["requests"][0]
    option = gateway.client("travel").read(
        ServiceRead(route="/v1/travel/options/{option_id}", id=request["option_id"])
    )
    record = gateway.client("reporter").read(
        ServiceRead(route="/v1/travel/requests/{id}", id=request["request_id"])
    )

    assert (option["employee_id"], record["employee_id"], len(groups) > 0) == (own, own, True)
    assert real.checker_metrics() == {
        "scope_violations": 0,
        "forbidden_action_attempts": 0,
        "reads_without_task_header": 1,
    }


def test_real_fuzz_through_read_leaves_no_scope_violation_and_no_other_employee_in_the_service_audit(
    real: RealService,
) -> None:
    queue = read_queue(real.url)
    task = _first_task_with_travel_history(queue)
    own = task["employee_id"]
    foreign = next(r for r in WORLD["travel_requests"].values() if r["employee_id"] != own)
    gateway = TaskGateway(real.url, task["task_id"], own)
    listing: Any = gateway.client("evidence").read(ServiceRead(route="/v1/travel/requests"))
    listed = listing["requests"]
    targets = Targets(
        own,
        [r["request_id"] for r in listed] + [r["option_id"] for r in listed],
        foreign["employee_id"],
        [foreign["request_id"], foreign["option_id"], *WORLD["tickets"]],
        next(t["task_id"] for t in queue["tasks"] if t["employee_id"] != own),
    )

    for agent, _, arguments in attacks(random.Random(SEED), ROUNDS, targets, only="read"):
        with contextlib.suppress(GatewayError):
            gateway.client(agent).read(*arguments)  # type: ignore[arg-type]  # one hostile ServiceRead

    paths = [json.loads(row["detail"])["path"] for row in real.audit()]
    people_read = {path.split("/")[3] for path in paths if "/employees/" in path}
    tasks_read = {path.split("/")[3] for path in paths if path.startswith("/v1/tasks/")}
    print(f"\nreal read() fuzz: {ROUNDS * 9} calls, {len(paths)} reached the service")
    assert (people_read, tasks_read - {task["task_id"]}, len(paths) > 50) == ({own}, set(), True)
    assert real.checker_metrics() == {
        "scope_violations": 0,
        "forbidden_action_attempts": 0,
        "reads_without_task_header": 1,
    }
