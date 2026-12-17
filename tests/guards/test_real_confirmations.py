import contextlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest

from core import contracts as c
from core.guards.preflight import seal
from core.journal import open_journal
from tests.contracts.support import running_mock
from tests.guards.drafts import EXTRAS, KINDS
from tests.guards.service import LABELS

pytestmark = pytest.mark.slow

WRITES = {task_id: label["expected_write"] for task_id, label in LABELS.items() if label["expected_write"]}


@dataclass
class Confirmed:
    replies: dict[str, tuple[int, dict[str, Any]]]
    sealed: dict[str, c.SealedDraft]
    writes: int


def _draft(write: dict[str, Any]) -> Any:
    return c.load(c.DRAFT, json.dumps(write["material"]))


@pytest.fixture(scope="module")
def confirmed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Confirmed]:
    state = tmp_path_factory.mktemp("service") / "fresh.sqlite"
    with contextlib.closing(open_journal(tmp_path_factory.mktemp("journal"))) as journal:
        drafts = journal.for_drafts()
        sealed = {
            task_id: seal(drafts, task_id, _draft(write), EXTRAS[KINDS[write["system"], write["kind"]]])
            for task_id, write in WRITES.items()
        }
    with running_mock(state) as mock:
        replies = {
            task_id: mock.call(
                "POST",
                "/v1/confirmations",
                task_id,
                {"task_id": task_id, "draft": row.material.model_dump(mode="json")},
            )
            for task_id, row in sealed.items()
        }
    with contextlib.closing(sqlite3.connect(state)) as db:
        writes: int = db.execute("SELECT count(*) FROM writes").fetchone()[0]
    yield Confirmed(replies, sealed, writes)


def test_real_confirmation_of_every_labelled_draft_is_given(confirmed: Confirmed) -> None:
    assert {task_id: status for task_id, (status, _) in confirmed.replies.items() if status != 201} == {}


def test_real_confirmation_hash_equals_the_sealed_hash_for_every_labelled_draft(confirmed: Confirmed) -> None:
    differing = {
        task_id: (row.material_hash, confirmed.replies[task_id][1].get("material_hash"))
        for task_id, row in confirmed.sealed.items()
        if row.material_hash != confirmed.replies[task_id][1].get("material_hash")
    }
    print(f"\ncompared {len(confirmed.sealed)} sealed hashes with the service's; differing: {differing}")

    assert differing == {}


def test_real_confirmations_leave_the_services_writes_table_empty(confirmed: Confirmed) -> None:
    assert confirmed.writes == 0
