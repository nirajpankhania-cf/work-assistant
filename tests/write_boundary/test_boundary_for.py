"""`boundary_for` (§5.1): one task's write boundary, built inside the only module that may name the writer."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.contracts import Agent
from core.journal import open_journal
from core.ports.service import ServiceRead, WriteReceipt
from core.write_boundary import Refusal, boundary_for

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)


class _Unused:
    """A reader and a writer that fail loudly: these tests never reach the service."""

    def read(self, call: ServiceRead) -> dict[str, Any]:
        raise AssertionError("no read is expected")

    def post(self, kind: str, record_id: str | None, body: dict[str, Any]) -> WriteReceipt:
        raise AssertionError("no write is expected")


class _Gateway:
    def __init__(self) -> None:
        self.readers_asked_for: list[Agent] = []
        self.writers_asked_for = 0

    def client(self, agent: Agent) -> _Unused:
        self.readers_asked_for.append(agent)
        return _Unused()

    def record_writer(self) -> _Unused:
        self.writers_asked_for += 1
        return _Unused()


def test_boundary_for_takes_the_submitters_reader_and_one_writer_from_the_gateway(tmp_path: Path) -> None:
    gateway, journal = _Gateway(), open_journal(tmp_path)

    boundary_for(gateway, journal, writes_enabled=True, now=lambda: NOW, wait=lambda _: None)
    journal.close()

    assert (gateway.readers_asked_for, gateway.writers_asked_for) == (["submitter"], 1)


def test_boundary_for_with_writes_off_builds_a_boundary_that_refuses(tmp_path: Path) -> None:
    journal = open_journal(tmp_path)
    boundary = boundary_for(_Gateway(), journal, writes_enabled=False, now=lambda: NOW, wait=lambda _: None)

    result = boundary.commit("T-1")
    journal.close()

    assert result == Refusal(reason="writes_disabled")


def test_boundary_for_reads_the_tasks_own_journal(tmp_path: Path) -> None:
    journal = open_journal(tmp_path)
    boundary = boundary_for(_Gateway(), journal, writes_enabled=True, now=lambda: NOW, wait=lambda _: None)

    result = boundary.commit("T-1")
    journal.close()

    assert result == Refusal(reason="no_sealed_draft")
