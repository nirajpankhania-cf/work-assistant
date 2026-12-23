import json
from pathlib import Path

from core.report.outcome import nothing_done
from core.run.submission import write_submission

OUTCOMES = [nothing_done(task_id, "it") for task_id in ("T-2", "T-1")]


def test_write_submission_keeps_the_order_it_was_given(tmp_path: Path) -> None:
    write_submission(tmp_path, OUTCOMES)

    rows = json.loads((tmp_path / "submissions.json").read_text(encoding="utf-8"))
    assert [row["task_id"] for row in rows] == ["T-2", "T-1"]
