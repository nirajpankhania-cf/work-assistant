"""The eval runner: a fresh mock, the assistant or a given submission, the real checker, one run folder."""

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
