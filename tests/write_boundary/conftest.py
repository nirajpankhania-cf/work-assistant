"""A real journal and a stand-in service, each in the test's own temporary folder. No network.

`confirm` seals a draft and records the confirmation with the hash the service's own `digest(material(...))`
gives, as the Liaison would. `boundary` builds the write boundary with a fixed clock and a recorded wait.
"""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import pytest
from pydantic import JsonValue

from core.contracts import Confirmation, SealedDraft, WriteKind
from core.guards.preflight import seal
from core.journal import Journal, open_journal
from core.ports.service import RecordWriter, ServiceRead, ServiceReader, WriteReceipt
from core.write_boundary import WriteBoundary
from tests.write_boundary.standin import StandIn, world
from tests.write_boundary.world import DRAFTS, EMPLOYEE, EXTRAS, TASK

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)


class MakeService(Protocol):
    def __call__(self, task_id: str = TASK, *, lost_ack: bool = False, dropped: bool = False) -> StandIn: ...


class Confirm(Protocol):
    def __call__(self, kind: WriteKind, service: StandIn, into: Journal | None = None) -> SealedDraft: ...


class NeverPost:
    """A writer for tests where nothing may be sent."""

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        raise AssertionError("the write boundary posted when it must not")


class FailingReader:
    def __init__(self, failure: Exception) -> None:
        self.failure = failure

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        raise self.failure


@pytest.fixture
def state_folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def journal(state_folder: Path) -> Iterator[Journal]:
    journal = open_journal(state_folder)
    yield journal
    journal.close()


@pytest.fixture
def service_file(tmp_path: Path) -> Path:
    return tmp_path / "service.sqlite"


@pytest.fixture
def make_service(service_file: Path) -> MakeService:
    def make(task_id: str = TASK, *, lost_ack: bool = False, dropped: bool = False) -> StandIn:
        faulty = frozenset({task_id})
        faults = world(
            lost_ack=faulty if lost_ack else frozenset(), dropped=faulty if dropped else frozenset()
        )
        return StandIn(service_file, faults, task_id, EMPLOYEE)

    return make


@pytest.fixture
def service(make_service: MakeService) -> StandIn:
    return make_service()


@pytest.fixture
def confirm(journal: Journal) -> Confirm:
    def confirmed(kind: WriteKind, service: StandIn, into: Journal | None = None) -> SealedDraft:
        into = into or journal
        sealed = seal(into.for_drafts(), service.task_id, DRAFTS[kind], EXTRAS[kind])
        confirmation_id, service_hash = service.confirm(sealed.material.model_dump(mode="json"))
        confirmation = Confirmation(
            sealed_id=sealed.sealed_id, confirmation_id=confirmation_id, service_hash=service_hash
        )
        into.for_liaison().record_confirmation(confirmation)
        return sealed

    return confirmed


@pytest.fixture
def waits() -> list[int]:
    return []


@pytest.fixture
def boundary(journal: Journal, waits: list[int]) -> Callable[..., WriteBoundary]:
    def build(
        reader: ServiceReader, writer: RecordWriter, *, writes_enabled: bool = True, into: Any = None
    ) -> WriteBoundary:
        return WriteBoundary(
            (into or journal).for_submitter(),
            reader,
            writer,
            writes_enabled=writes_enabled,
            now=lambda: NOW,
            wait=waits.append,
        )

    return build
