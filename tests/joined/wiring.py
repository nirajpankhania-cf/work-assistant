"""The gateway, the journal, the Liaison and the write boundary for one task, joined by hand.

A test helper only. The real wiring belongs to the task graph, which does not exist yet.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from core.agents.liaison import ConfirmResult, Liaison
from core.contracts import Draft, SealedDraft, WriteResult
from core.gateway.client import TaskGateway
from core.guards.preflight import seal
from core.journal import Journal, open_journal
from core.ports.service import RecordWriter
from core.write_boundary import WriteBoundary
from tests.joined.cases import Case, reads_before
from tests.liaison.world import DECLINE_MAP

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)


def read_first(gateway: TaskGateway, draft: Draft) -> None:
    for agent, call in reads_before(draft):
        gateway.client(agent).read(call)


@dataclass
class Joined:
    case: Case
    gateway: TaskGateway
    journal: Journal

    def seal(self, draft: Draft | None = None) -> SealedDraft:
        return seal(self.journal.for_drafts(), self.case.task_id, draft or self.case.draft, self.case.extras)

    def confirm(self, sealed: SealedDraft) -> ConfirmResult:
        liaison = Liaison(self.case.task_id, self.journal.for_liaison(), self.gateway.channel(), DECLINE_MAP)
        return liaison.confirm(sealed)

    def boundary(self, *, writes_enabled: bool = True, writer: RecordWriter | None = None) -> WriteBoundary:
        return WriteBoundary(
            self.journal.for_submitter(),
            self.gateway.client("submitter"),
            writer or self.gateway.record_writer(),
            writes_enabled=writes_enabled,
            now=lambda: NOW,
            wait=lambda _: None,
        )

    def commit(self, *, writes_enabled: bool = True) -> WriteResult:
        return self.boundary(writes_enabled=writes_enabled).commit(self.case.task_id)

    def confirmed(self) -> SealedDraft:
        """The labelled draft, sealed and shown to the employee, who agrees."""
        sealed = self.seal()
        self.confirm(sealed)
        return sealed


@contextmanager
def joined(
    url: str,
    case: Case,
    state_folder: Path,
    *,
    reads: bool = True,
    transport: httpx.BaseTransport | None = None,
) -> Iterator[Joined]:
    """One process's hold on a task: a new gateway, which has listed nothing, and the journal on disk.

    `reads=False` leaves the gateway as a resume finds it. `transport` stands between the gateway and the
    mock, for a test that changes a reply on its way back.
    """
    gateway = TaskGateway(url, case.task_id, case.employee_id, transport=transport)
    if reads:
        read_first(gateway, case.draft)
    journal = open_journal(state_folder)
    try:
        yield Joined(case, gateway, journal)
    finally:
        journal.close()
