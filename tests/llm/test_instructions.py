"""The prompt files. A changed prompt is a new version, so a recording can never be played for another one."""

import json
import re
from pathlib import Path

import pytest

from core.agents.router import PROMPT
from core.llm.instructions import instructions
from core.llm.prompts.evidence import EVIDENCE_PROMPTS
from tests.contracts.support import WORLD


def test_instructions_are_found_by_call_and_version(tmp_path: Path) -> None:
    (tmp_path / "M3_v2.md").write_text("Read it.\n", encoding="utf-8")

    assert instructions(tmp_path) == {("M3", "v2"): "Read it."}


def test_instructions_for_a_call_that_does_not_exist_are_refused(tmp_path: Path) -> None:
    (tmp_path / "M99_v1.md").write_text("Read it.", encoding="utf-8")

    with pytest.raises(ValueError, match="M99_v1"):
        instructions(tmp_path)


def test_instructions_hold_the_version_the_router_asks_for() -> None:
    assert ("M1", PROMPT) in instructions()


def test_instructions_hold_every_prompt_of_the_evidence_agent() -> None:
    # The first live timesheet request ended as `clarify` because its readers had no prompt.
    assert set(EVIDENCE_PROMPTS) - set(instructions()) == set()


def test_instructions_hold_no_name_or_id_from_the_development_data() -> None:
    names = set(re.findall(r"\b[A-Z][a-z]{3,}\b|\b[A-Z]+-[A-Z]?\d+\b", json.dumps(WORLD["tasks"])))
    written = set(re.findall(r"[\w-]+", " ".join(instructions().values())))

    assert written & (names - {"Please", "Submit", "Fill", "Send"}) == set()
