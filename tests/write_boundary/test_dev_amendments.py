"""Probe of the development data: `already_present` cannot fire on a real amendment. Run with -s.

For every amendment the labels expect, the stored request does not already hold the expected terms, so the
listing before the write does not show the change, and the lookup after a lost reply can tell a done
amendment from an absent one.
"""

from typing import Any

import pytest

from core.agents.submitter import find_change
from core.contracts import AmendmentExtras, SealedDraft, TravelDraft
from core.guards.material import material, material_hash
from tests.guards.service import LABELS, WORLD

AMENDMENTS: dict[str, dict[str, Any]] = {
    task_id: label["expected_write"]["material"]
    for task_id, label in LABELS.items()
    if (label.get("expected_write") or {}).get("kind") == "amend"
}


def _sealed(task_id: str, expected: dict[str, Any]) -> SealedDraft:
    draft = TravelDraft.model_validate({key: value for key, value in expected.items() if key != "workflow"})
    return SealedDraft(
        sealed_id=f"{task_id}/draft-1",
        task_id=task_id,
        draft_attempt=1,
        material=draft,
        write_extras=AmendmentExtras(justification="Probe"),
        material_hash=material_hash(material(draft.model_dump(mode="json"))),
    )


def test_dev_labels_expect_at_least_one_amendment() -> None:
    # Guards the probe below against passing on an empty list.
    print(f"\nexpected amendments in the dev labels: {len(AMENDMENTS)}")
    assert len(AMENDMENTS) >= 1


@pytest.mark.parametrize(("task_id", "expected"), AMENDMENTS.items(), ids=AMENDMENTS.keys())
def test_find_change_on_an_expected_dev_amendment_does_not_see_it_already_present(
    task_id: str, expected: dict[str, Any]
) -> None:
    request_id = expected["request_id"]
    stored = WORLD["travel_requests"][request_id]

    found = find_change(_sealed(task_id, expected), {request_id: stored}, before=(request_id,))

    print(f"\n{task_id} amends {request_id}: already present before the write = {found is not None}")
    assert found is None
