"""A live mock on a fresh state file for every test, and one task run through the real wiring."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.orchestration.graph import Bodies, TaskGraphBuilder, Update
from core.orchestration.state import TaskState
from core.report.outcome import Report
from core.run.task import Agents, Settings, TaskRun, run_task, task_run
from tests.joined.mock import Mock, serving
from tests.run.standins import ON, TASK, agents

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)
Run = Callable[..., Report]


@pytest.fixture
def mock(tmp_path: Path) -> Iterator[Mock]:
    with serving(tmp_path / "mock.sqlite") as running:
        yield running


@pytest.fixture
def state_folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


def settings(mock: Mock, state_folder: Path, **changed: Any) -> Settings:
    given: dict[str, Any] = {
        "service_url": mock.url,
        "state_folder": state_folder,
        "on": ON,
        "writes_enabled": True,
        "now": lambda: NOW,
        "wait": lambda _: None,
    }
    return Settings(**{**given, **changed})


@pytest.fixture
def run(mock: Mock, state_folder: Path) -> Run:
    """Runs the worked task. `given` replaces the stand-in agents, and any other name a setting."""

    def run_it(given: Agents | None = None, **changed: Any) -> Report:
        return run_task(TASK, given or agents(), settings(mock, state_folder, **changed))

    return run_it


Alter = Callable[[TaskRun, Bodies], TaskGraphBuilder]
Recorded = Callable[..., list[str]]


def recording(bodies: Bodies, ran: list[str]) -> Bodies:
    """The same bodies, each writing its node's name down before it runs."""

    def named(name: str, body: Callable[[TaskState], Update]) -> Callable[[TaskState], Update]:
        def run_it(state: TaskState) -> Update:
            ran.append(name)
            return body(state)

        return run_it

    return Bodies(**{f.name: named(f.name, getattr(bodies, f.name)) for f in fields(Bodies)})


@pytest.fixture
def path(mock: Mock, state_folder: Path) -> Recorded:
    """Runs the worked task and returns the nodes that ran, in order. `alter` builds another graph."""

    def run_it(given: Agents | None = None, alter: Alter | None = None, **changed: Any) -> list[str]:
        ran: list[str] = []
        with task_run(TASK, given or agents(), settings(mock, state_folder, **changed)) as running:
            bodies = recording(running.bodies(), ran)
            running.run(alter(running, bodies) if alter else running.graph(bodies))
        return ran

    return run_it


class Killed(BaseException):
    """Ends a run as a killed process does: nothing in the assistant catches it."""


def outcomes(state_folder: Path) -> int:
    """How many outcomes the journal holds."""
    with closing(sqlite3.connect(state_folder / "journal.sqlite")) as db:
        [(count,)] = db.execute("SELECT count(*) FROM outcomes")
    return int(count)


def recorded_changes(state_folder: Path, task_id: str) -> list[dict[str, Any]]:
    """The lines of a request's trace which say that a finding changed its route."""
    text = (state_folder / "traces" / f"{task_id}.jsonl").read_text("utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    return [line for line in lines if any(event["name"] == "route_changed" for event in line["events"])]
