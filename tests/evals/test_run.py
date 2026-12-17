"""The eval runner: a fresh mock, the assistant or a given submission, the real checker, one run folder."""

from pathlib import Path

import pytest

from evals import run

ROOT = Path(__file__).resolve().parents[2]


# ---------- world ----------
def test_world_dev_is_the_development_data_and_labels() -> None:
    assert run.world("dev", ROOT) == run.World(
        name="dev", data=ROOT / "data" / "dev", labels=ROOT / "feedback" / "dev_labels.json"
    )


def test_world_with_no_data_yet_is_refused(tmp_path: Path) -> None:
    with pytest.raises(run.RunError, match="renamed"):
        run.world("renamed", tmp_path)
