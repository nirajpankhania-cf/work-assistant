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


def test_run_with_an_unclear_writes_setting_stops(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASSISTANT_WRITES_ENABLED", "off?")

    exit_code = main(["run", "--service-url", NOWHERE, "--out", str(tmp_path)])

    assert (exit_code, "ASSISTANT_WRITES_ENABLED" in capsys.readouterr().err) == (2, True)


# ---------- the service ----------
@pytest.fixture
def recording(tmp_path: Path) -> Path:
    """No reply at all: enough for a run that ends before it asks a model."""
    path = tmp_path / "replies.jsonl"
    path.touch()
    return path


def test_run_with_the_service_down_stops_and_says_why(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["run", "--service-url", NOWHERE, "--out", str(tmp_path), "--replay", str(recording)])

    assert (exit_code, "GET /v1/tasks failed" in capsys.readouterr().err) == (2, True)
