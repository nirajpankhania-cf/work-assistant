"""`assistant view`, called in this process on the folder that a run left."""

from pathlib import Path

import pytest

from assistant.cli import main
from tests.report.test_ops import WRITTEN, _journal, _post, _trace


def test_view_writes_one_page_and_changes_nothing_in_the_state_folder(tmp_path: Path) -> None:
    _journal(tmp_path / "state", *WRITTEN)
    _trace(tmp_path / "state", _post())
    before = {path: path.read_bytes() for path in (tmp_path / "state").rglob("*") if path.is_file()}

    assert main(["view", "--out", str(tmp_path)]) == 0

    after = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert set(after) - set(before) == {tmp_path / "viewer.html"}
    assert {path: after[path] for path in before} == before


def test_view_where_no_run_was_says_so_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["view", "--out", str(tmp_path)])

    assert (exit_code, "no journal of a run" in capsys.readouterr().err) == (2, True)
    assert list(tmp_path.iterdir()) == []
