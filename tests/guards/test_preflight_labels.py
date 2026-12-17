"""The assessors' labels as the negative control: a check that refuses a labelled draft is wrong.

Every expected write in the development labels is built into a draft and checked over a real store. The
store holds the development codes and, for a travel task, the options quoted to the task's employee, as
the Travel agent will store them. The estimate rule is the Travel plug-in's own.
"""

import contextlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.graph.sqlite_store import SqliteGraphStore
from core.guards.preflight import Checked, Refused, check_and_seal, seal
from core.journal import open_journal
from core.ports.graph_store import Node
from core.records import TravelOption
from tests.guards.drafts import EXTRAS, KINDS
from tests.guards.service import LABELS, WORLD
from workflows.travel.rules import estimate

WRITES = {task_id: label["expected_write"] for task_id, label in LABELS.items() if label["expected_write"]}
EMPLOYEE_OF = {task["task_id"]: task["employee_id"] for task in WORLD["tasks"]}
OPTIONS = [option for quoted in WORLD["quotes"].values() for option in quoted]
Outcome = tuple[Checked | Refused, c.SealedDraft]


def _option_node(record: dict[str, Any]) -> Node:
    typed = TravelOption.model_validate_json(json.dumps(record))
    return Node(id=typed.option_id, type="Option", props=typed.model_dump(mode="json"))


@pytest.fixture(scope="module")
def outcomes(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Outcome]]:
    """For each labelled write: what the checks returned, and what seal alone writes for the same draft."""
    folder: Path = tmp_path_factory.mktemp("labels")
    found: dict[str, Outcome] = {}
    with (
        contextlib.closing(SqliteGraphStore(folder / "graph.sqlite")) as store,
        contextlib.closing(open_journal(folder / "checked")) as checked,
        contextlib.closing(open_journal(folder / "alone")) as alone,
    ):
        for code in WORLD["codes"]:
            store.put_reference(Node(id=code, type="Code"))
        for task_id, write in WRITES.items():
            graph = store.task(task_id, EMPLOYEE_OF[task_id])
            for option in OPTIONS:
                if option["employee_id"] == EMPLOYEE_OF[task_id]:
                    graph.put_node(_option_node(option))
            draft = c.load(c.DRAFT, json.dumps(write["material"]))
            extras = EXTRAS[KINDS[write["system"], write["kind"]]]
            found[task_id] = (
                check_and_seal(checked.for_drafts(), graph, task_id, draft, extras, estimate),
                seal(alone.for_drafts(), task_id, draft, extras),
            )
    yield found


def test_the_labelled_writes_checked_here_cover_all_three_workflows() -> None:
    # Guards the data. If the label file changes shape this goes empty and the tests below pass for nothing.
    counts = {
        w: sum(write["system"] == w for write in WRITES.values()) for w in ("timesheet", "travel", "it")
    }

    assert all(counts.values()) and sum(counts.values()) == len(WRITES)


def test_check_and_seal_refuses_no_labelled_development_draft(outcomes: dict[str, Outcome]) -> None:
    refused = {task_id: result for task_id, (result, _) in outcomes.items() if isinstance(result, Refused)}

    assert refused == {}


def test_check_and_seal_seals_every_labelled_development_draft_as_seal_alone_does_with_every_check_run(
    outcomes: dict[str, Outcome],
) -> None:
    changed = [task_id for task_id, (result, alone) in outcomes.items() if result != Checked(sealed=alone)]

    assert changed == []
