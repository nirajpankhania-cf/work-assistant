"""`assistant graph`, called in this process on the folder that a run left."""

from pathlib import Path

import pytest

from assistant.cli import main
from tests.graph.test_export import TASK, _timesheet


@pytest.fixture
def worked(tmp_path: Path) -> Path:
    (tmp_path / "out" / "state").mkdir(parents=True)
    _timesheet(tmp_path / "out" / "state")
    return tmp_path / "out"


def test_graph_writes_the_drawing_and_the_mermaid_text(worked: Path) -> None:
    assert main(["graph", "--out", str(worked), "--task", TASK]) == 0

    assert {path.name for path in worked.iterdir()} == {"state", "graph-T-1.html", "graph-T-1.mmd"}


def test_graph_of_a_request_that_was_not_in_the_run_says_so_and_writes_nothing(
    worked: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["graph", "--out", str(worked), "--task", "../T-2"])

    assert (exit_code, "no saved graph" in capsys.readouterr().err) == (2, True)
    assert [path.name for path in worked.iterdir()] == ["state"]
