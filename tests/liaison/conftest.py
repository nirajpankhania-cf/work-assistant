"""A real journal in the test's own temporary state folder. No network, no shared state."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core.journal import Journal, open_journal


@pytest.fixture
def state_folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def journal(state_folder: Path) -> Iterator[Journal]:
    journal = open_journal(state_folder)
    yield journal
    journal.close()
