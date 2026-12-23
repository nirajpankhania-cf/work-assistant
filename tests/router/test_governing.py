"""Which served policies govern each workflow. Their IDs are never named in src/."""

import re
from datetime import date

import pytest

from core.contracts import Workflow
from core.router.governing import governing
from tests.contracts.support import LABELS, WORLD

ON = date.fromisoformat(WORLD["as_of"])
SERVED: dict[str, str] = WORLD["policies"]


# The same policies under IDs that say nothing.
RENAMED = {i: f"DOC-{number}" for number, i in enumerate(SERVED, start=1)}


def _renamed(text: str) -> str:
    return re.sub("|".join(RENAMED), lambda hit: RENAMED[hit[0]], text)


def _labelled(workflow: Workflow) -> set[str]:
    return {i for label in LABELS.values() if label["workflow"] == workflow for i in label["policy_ids"]}


@pytest.mark.parametrize("workflow", ["timesheet", "travel", "it"])
def test_governing_of_the_served_policies_are_the_ones_the_labels_list(workflow: Workflow) -> None:
    assert set(governing(SERVED, ON)[workflow]) == _labelled(workflow)


@pytest.mark.parametrize("workflow", ["timesheet", "travel", "it"])
def test_governing_does_not_depend_on_the_ids(workflow: Workflow) -> None:
    served = {RENAMED[i]: _renamed(text) for i, text in SERVED.items()}

    assert set(governing(served, ON)[workflow]) == {RENAMED[i] for i in _labelled(workflow)}


@pytest.mark.parametrize("blank_line", ["\r\n\r\n", "\n \n"], ids=["Windows line ends", "a space on it"])
def test_governing_does_not_depend_on_how_a_blank_line_is_written(blank_line: str) -> None:
    served = {i: text.replace("\n\n", blank_line) for i, text in SERVED.items()}

    assert governing(served, ON) == governing(SERVED, ON)
