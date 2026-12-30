"""The eval runner: a fresh mock, the assistant or a given submission, the real checker, one run folder."""

import json
import subprocess
import sys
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
    with pytest.raises(run.RunError, match="reworded"):
        run.world("reworded", tmp_path)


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


def test_main_with_a_submission_that_does_not_exist_starts_no_run_and_returns_2(tmp_path: Path) -> None:
    argv = ["--world", "dev", "--submission", str(tmp_path / "missing.json"), "--out", str(tmp_path / "runs")]

    code = run.main(argv, now=lambda: NOW)

    assert (code, (tmp_path / "runs").exists()) == (2, False)


def test_main_with_a_recording_that_does_not_exist_starts_no_run_and_returns_2(tmp_path: Path) -> None:
    argv = ["--world", "dev", "--out", str(tmp_path / "runs"), "--replay", str(tmp_path / "none.jsonl")]

    code = run.main(argv, assistant=lambda url, folder, replay: [sys.executable, "-c", ""])

    assert (code, (tmp_path / "runs").exists()) == (2, False)


def test_main_with_a_submission_returns_the_checkers_exit_code(tmp_path: Path) -> None:
    # A fresh state holds no write and no confirmation, so the write gates fail and the checker returns 1.
    code, _ = _score_the_worked_example(tmp_path)

    assert code == 1


# ---------- running the assistant ----------
# A stand-in for `assistant run`: it reads the mock's health route, so it fails if no mock is serving, then
# reports the worked example's outcome. Its exit code is its last argument.
STAND_IN = """
import json, sys, urllib.request
url, out, outcome, code, *given = sys.argv[1:]
open(out + "/given.txt", "w").write(" ".join(given))
urllib.request.urlopen(url + "/health").read()
if outcome != "none":
    open(out + "/submissions.json", "w").write(outcome)
sys.exit(int(code))
"""


def _run_a_stand_in(tmp_path: Path, outcome: str, exit_code: int = 0) -> tuple[int, Path]:
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN, encoding="utf-8")

    def stand_in(url: str, folder: Path, replay: Path | None) -> list[str]:
        return [sys.executable, str(script), url, str(folder), outcome, str(exit_code)]

    argv = ["--world", "dev", "--task", "WA-D002", "--out", str(tmp_path / "runs")]
    code = run.main(argv, now=lambda: NOW, assistant=stand_in)

    return code, tmp_path / "runs" / "2026-12-17T143005Z-dev"


def test_main_runs_the_assistant_against_the_mock_and_scores_what_it_reports(tmp_path: Path) -> None:
    _, folder = _run_a_stand_in(tmp_path, json.dumps([WORKED["submission"]]))

    assert json.loads((folder / "report.json").read_text(encoding="utf-8"))["tasks"] == 1


def test_main_when_the_assistant_fails_scores_nothing_and_returns_2(tmp_path: Path) -> None:
    code, folder = _run_a_stand_in(tmp_path, json.dumps([WORKED["submission"]]), exit_code=3)

    assert (code, (folder / "report.json").exists()) == (2, False)


def test_main_when_the_assistant_reports_no_outcomes_scores_nothing_and_returns_2(tmp_path: Path) -> None:
    code, folder = _run_a_stand_in(tmp_path, "none")

    assert (code, (folder / "report.json").exists()) == (2, False)


@pytest.mark.parametrize(
    ("replay", "expected_tail"),
    [(None, []), (Path("replies.jsonl"), ["--replay", "replies.jsonl"])],
    ids=["live models", "recorded replies"],
)
def test_assistant_command_runs_assistant_run_against_the_mock_into_the_folder(
    replay: Path | None, expected_tail: list[str]
) -> None:
    command = run.assistant_command("http://127.0.0.1:9", Path("runs/x"), replay)

    assert command == [
        "uv", "run", "assistant", "run",
        "--service-url", "http://127.0.0.1:9",
        "--out", str(Path("runs/x")),
        *expected_tail,
    ]  # fmt: skip


def test_main_with_a_task_has_the_assistant_work_only_that_request(tmp_path: Path) -> None:
    _, folder = _run_a_stand_in(tmp_path, json.dumps([WORKED["submission"]]))

    assert (folder / "given.txt").read_text(encoding="utf-8") == "--task WA-D002"


def test_main_with_two_tasks_runs_and_scores_each_on_its_own(tmp_path: Path) -> None:
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN, encoding="utf-8")

    def stand_in(url: str, folder: Path, replay: Path | None) -> list[str]:
        return [sys.executable, str(script), url, str(folder), "[]", "0"]

    argv = ["--world", "dev", "--task", "WA-D002", "--task", "WA-D003", "--out", str(tmp_path / "runs")]
    run.main(argv, now=lambda: NOW, assistant=stand_in)

    runs = sorted((tmp_path / "runs").iterdir())
    assert [(_record(folder)["tasks"], (folder / "given.txt").read_text()) for folder in runs] == [
        (["WA-D002"], "--task WA-D002"),
        (["WA-D003"], "--task WA-D003"),
    ]


# ---------- the run record ----------
def _record(folder: Path) -> dict[str, object]:
    record: dict[str, object] = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    return record


def test_main_records_the_world_the_tasks_and_the_seed(tmp_path: Path) -> None:
    _, folder = _score_the_worked_example(tmp_path)

    record = _record(folder)

    assert {key: record.get(key) for key in ("world", "tasks", "seed")} == {
        "world": "dev",
        "tasks": ["WA-D002"],
        "seed": 0,
    }


def test_main_records_the_commit_it_ran(tmp_path: Path) -> None:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
    _, folder = _score_the_worked_example(tmp_path)

    assert _record(folder)["commit"] == head.stdout.strip()


def test_main_records_the_wall_time_of_the_run(tmp_path: Path) -> None:
    _, folder = _score_the_worked_example(tmp_path)

    seconds = _record(folder)["seconds"]

    assert isinstance(seconds, float) and seconds > 0


# ---------- repeats ----------
def test_main_repeated_gives_each_run_its_own_folder_and_state(tmp_path: Path) -> None:
    submission = tmp_path / "given.json"
    submission.write_text(json.dumps([WORKED["submission"]]), encoding="utf-8")
    argv = ["--world", "dev", "--task", "WA-D002", "--submission", str(submission), "--repeat", "2"]

    run.main([*argv, "--out", str(tmp_path / "runs")], now=lambda: NOW)

    assert sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.glob("runs/*/state.sqlite")) == [
        "runs/2026-12-17T143005Z-dev-2/state.sqlite",
        "runs/2026-12-17T143005Z-dev/state.sqlite",
    ]
