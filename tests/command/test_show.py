"""`assistant show`, called in this process on the folder that a run left."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.cli import main
from core.journal import open_journal
from tests.graph.test_export import TASK, _timesheet

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)


@pytest.fixture
def worked(tmp_path: Path) -> Path:
    state = tmp_path / "out" / "state"
    state.mkdir(parents=True)
    journal = open_journal(state)
    run = journal.for_run("run-1")
    run.take_lease(NOON, timedelta(minutes=1))
    run.start_task(TASK)
    journal.close()
    _timesheet(state)
    return tmp_path / "out"


def test_show_writes_one_page_with_the_requests_of_the_run(worked: Path) -> None:
    assert main(["show", "--out", str(worked)]) == 0

    assert {path.name for path in worked.iterdir()} == {"state", "show.html"}
    assert f'<article id="{TASK}">' in (worked / "show.html").read_text(encoding="utf-8")


def test_show_changes_nothing_that_the_run_left(worked: Path) -> None:
    left = {path: path.read_bytes() for path in (worked / "state").iterdir()}

    main(["show", "--out", str(worked)])

    assert {path: path.read_bytes() for path in (worked / "state").iterdir()} == left


def test_show_of_a_folder_with_no_run_says_so_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["show", "--out", str(tmp_path)])

    assert (exit_code, "no journal of a run" in capsys.readouterr().err) == (2, True)
    assert list(tmp_path.iterdir()) == []


def test_page_with_the_words_of_employees_is_never_committed() -> None:
    ignored = Path(__file__).resolve().parents[2].joinpath(".gitignore").read_text(encoding="utf-8")

    assert "show.html" in ignored.splitlines()
