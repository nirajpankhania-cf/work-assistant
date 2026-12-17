"""A live mock on a fresh state file and a free loopback port for every test, and one task joined by hand."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.joined.cases import CASES, Case
from tests.joined.mock import Mock, serving
from tests.joined.wiring import Joined, joined


@pytest.fixture
def mock(tmp_path: Path) -> Iterator[Mock]:
    with serving(tmp_path / "mock.sqlite") as running:
        yield running


@pytest.fixture(params=list(CASES.values()), ids=list(CASES))
def case(request: pytest.FixtureRequest) -> Case:
    labelled: Case = request.param
    return labelled


@pytest.fixture
def state_folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def task(mock: Mock, case: Case, state_folder: Path) -> Iterator[Joined]:
    """The case's task after its reads, with an empty journal."""
    with joined(mock.url, case, state_folder) as hold:
        yield hold
