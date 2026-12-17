from collections.abc import Iterator
from pathlib import Path

import pytest

from core.journal import Journal, open_journal


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    journal = open_journal(tmp_path / "state")
    yield journal
    journal.close()
