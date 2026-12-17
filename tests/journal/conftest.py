"""A real journal in the test's own temporary state folder. No network, no shared state."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core.journal import Journal, open_journal
from tests.journal.rows import CONFIRMATION, SEALED


@pytest.fixture
def state_folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def journal(state_folder: Path) -> Iterator[Journal]:
    journal = open_journal(state_folder)
    yield journal
    journal.close()


@pytest.fixture
def confirmed(journal: Journal) -> Journal:
    """A journal whose task has a sealed draft and its confirmation, as before a write."""
    journal.for_drafts().record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(CONFIRMATION)
    return journal
