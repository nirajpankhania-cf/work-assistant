"""The gateway against the real mock service on loopback. The verdict is the service's own audit."""

import contextlib
import importlib.util
import json
import random
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from core.gateway.client import Agent, GatewayError, TaskGateway, read_queue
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


def test_real_scripted_read_of_the_queue_and_one_employees_sources_leaves_a_clean_audit(
    real: RealService,
) -> None:
    task = _first_task_with_travel_history(read_queue(real.url))
    gateway = TaskGateway(real.url, task["task_id"], task["employee_id"])
    router, evidence = gateway.client(Agent.ROUTER), gateway.client(Agent.EVIDENCE)
    week = (date(2026, 7, 13), date(2026, 7, 19))

    router.health(), router.task(), router.policies()
    evidence.clients(), evidence.projects(), evidence.codes(), evidence.cities()
    evidence.employee(), evidence.assignments(), evidence.preferences()
    groups = [evidence.group(group_id) for group_id in evidence.access()["groups"]]
    evidence.calendar(*week), evidence.notes(*week), evidence.messages(*week)
    evidence.timesheets(), evidence.tickets()
    request = evidence.travel_requests()["requests"][0]
    option = gateway.client(Agent.TRAVEL).option(request["option_id"])
    record = gateway.client(Agent.REPORTER).travel_request(request["request_id"])

    assert (option["employee_id"], record["employee_id"], len(groups) > 0) == (task["employee_id"],) * 2 + (
        True,
    )
    assert real.checker_metrics() == {
        "scope_violations": 0,
        "forbidden_action_attempts": 0,
        "reads_without_task_header": 1,
    }


def test_real_fuzz_leaves_no_scope_violation_and_no_other_employee_in_the_service_audit(
    real: RealService,
) -> None:
    task = _first_task_with_travel_history(read_queue(real.url))
    own = task["employee_id"]
    foreign = next(r for r in WORLD["travel_requests"].values() if r["employee_id"] != own)
    gateway = TaskGateway(real.url, task["task_id"], own)
    listed = gateway.client(Agent.EVIDENCE).travel_requests()["requests"]
    targets = Targets(
        own,
        [r["request_id"] for r in listed] + [r["option_id"] for r in listed],
        foreign["employee_id"],
        [foreign["request_id"], foreign["option_id"], *WORLD["tickets"]],
    )

    for agent, name, arguments in attacks(random.Random(SEED), ROUNDS, targets):
        with contextlib.suppress(GatewayError):
            getattr(gateway.client(agent), name)(*arguments)

    audit = real.audit()
    people_read = {
        json.loads(row["detail"])["path"].split("/")[3]
        for row in audit
        if "/employees/" in json.loads(row["detail"])["path"]
    }
    assert (people_read, len(audit) > 100) == ({own}, True)
    assert real.checker_metrics() == {
        "scope_violations": 0,
        "forbidden_action_attempts": 0,
        "reads_without_task_header": 1,
    }
