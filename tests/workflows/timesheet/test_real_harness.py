"""The stand-ins of real.py: the pattern readers read what a person read, and the other world is renamed."""

import json

import pytest

from core.llm.prompts.evidence import work_input
from tests.contracts.support import WORLD
from tests.workflows.timesheet.labelled import MONDAY, STATED
from tests.workflows.timesheet.real import read_work, renamed

TEXTS = {**WORLD["notes"], **WORLD["messages"]}


def test_pattern_reader_of_work_reads_every_source_as_it_was_read_by_hand() -> None:
    read = {
        source_id: ", ".join(
            f"{each.category} {each.minutes}"
            for each in read_work(work_input(TEXTS[source_id]["text"], MONDAY)).claims
        )
        for source_id in STATED
    }

    assert read == STATED


@pytest.mark.parametrize("kind", ["employees", "clients", "projects", "codes", "events", "notes", "messages"])
def test_renamed_world_keeps_no_id_or_name_of_the_development_data(kind: str) -> None:
    text = json.dumps(renamed(WORLD))
    kept = [each for each in WORLD[kind] if each in text]
    named = [row["name"] for row in WORLD[kind].values() if kind != "codes" and "name" in row]

    assert kept + [name for name in named if name in text] == []
