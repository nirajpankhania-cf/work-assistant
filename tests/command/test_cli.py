"""The command itself, called in this process: its settings, its exit codes and what it says when it stops."""

from pathlib import Path

import pytest

from assistant.cli import main

NOWHERE = "http://127.0.0.1:9"  # nothing listens there


# ---------- the settings ----------
def test_run_with_no_service_url_names_the_setting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["run", "--out", str(tmp_path / "out")])

    assert (exit_code, "ASSISTANT_SERVICE_URL" in capsys.readouterr().err) == (2, True)
