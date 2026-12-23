import json
from pathlib import Path

import pytest

from core.report.outcome import nothing_done
from core.run.submission import write_submission

OUTCOMES = [nothing_done(task_id, "it") for task_id in ("T-2", "T-1")]


def test_write_submission_keeps_the_order_it_was_given(tmp_path: Path) -> None:
    write_submission(tmp_path, OUTCOMES)

    rows = json.loads((tmp_path / "submissions.json").read_text(encoding="utf-8"))
    assert [row["task_id"] for row in rows] == ["T-2", "T-1"]


def test_write_submission_that_fails_leaves_the_last_file_whole(tmp_path: Path) -> None:
    write_submission(tmp_path, OUTCOMES)
    before = (tmp_path / "submissions.json").read_bytes()
    unwritable = OUTCOMES[0].model_copy(update={"employee_message": "\ud800"})  # no file can hold it

    with pytest.raises(UnicodeEncodeError):
        write_submission(tmp_path, [unwritable])

    assert {file.name: file.read_bytes() for file in tmp_path.iterdir()} == {"submissions.json": before}


def test_write_submission_to_a_folder_that_is_not_there_makes_it(tmp_path: Path) -> None:
    # With ASSISTANT_STATE_DIR set, nothing else of the run makes the output folder.
    write_submission(tmp_path / "runs" / "new", OUTCOMES)

    assert (tmp_path / "runs" / "new" / "submissions.json").is_file()
