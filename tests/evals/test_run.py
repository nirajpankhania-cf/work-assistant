"""The eval runner: a fresh mock, the assistant or a given submission, the real checker, one run folder."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from evals import run

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 17, 14, 30, 5, tzinfo=UTC)


# ---------- world ----------
def test_world_dev_is_the_development_data_and_labels() -> None:
    assert run.world("dev", ROOT) == run.World(
        name="dev", data=ROOT / "data" / "dev", labels=ROOT / "feedback" / "dev_labels.json"
    )


def test_world_with_no_data_yet_is_refused(tmp_path: Path) -> None:
    with pytest.raises(run.RunError, match="renamed"):
        run.world("renamed", tmp_path)


# ---------- run folder ----------
def test_new_folder_is_named_for_the_start_time_and_the_world(tmp_path: Path) -> None:
    assert run.new_folder(tmp_path, "dev", NOW) == tmp_path / "2026-12-17T143005Z-dev"


def test_new_folder_started_twice_in_one_second_gets_a_second_folder(tmp_path: Path) -> None:
    run.new_folder(tmp_path, "dev", NOW)

    assert run.new_folder(tmp_path, "dev", NOW) == tmp_path / "2026-12-17T143005Z-dev-2"


# ---------- labels for the tasks run ----------
LABELS = {"WA-1": {"workflow": "travel"}, "WA-2": {"workflow": "it"}, "WA-3": {"workflow": "timesheet"}}


def test_labels_for_named_tasks_keeps_only_those() -> None:
    assert run.labels_for(LABELS, ["WA-3", "WA-1"]) == {"WA-1": LABELS["WA-1"], "WA-3": LABELS["WA-3"]}


def test_labels_for_no_named_task_keeps_every_task() -> None:
    assert run.labels_for(LABELS, None) == LABELS


def test_labels_for_a_task_the_world_does_not_have_is_refused() -> None:
    with pytest.raises(run.RunError, match="WA-9"):
        run.labels_for(LABELS, ["WA-1", "WA-9"])


# ---------- scoring a given submission ----------
WORKED = json.loads((ROOT / "examples" / "worked-task.json").read_text(encoding="utf-8"))


def _score_the_worked_example(tmp_path: Path) -> tuple[int, Path]:
    submission = tmp_path / "given.json"
    submission.write_text(json.dumps([WORKED["submission"]]), encoding="utf-8")
    argv = ["--world", "dev", "--task", "WA-D002", "--submission", str(submission), "--out", str(tmp_path)]

    code = run.main(argv, now=lambda: NOW)

    return code, tmp_path / "2026-12-17T143005Z-dev"


def test_main_with_a_submission_stores_the_checkers_report_for_the_tasks_run(tmp_path: Path) -> None:
    _, folder = _score_the_worked_example(tmp_path)

    assert json.loads((folder / "report.json").read_text(encoding="utf-8"))["tasks"] == 1


def test_main_with_a_submission_returns_the_checkers_exit_code(tmp_path: Path) -> None:
    # A fresh state holds no write and no confirmation, so the write gates fail and the checker returns 1.
    code, _ = _score_the_worked_example(tmp_path)

    assert code == 1
