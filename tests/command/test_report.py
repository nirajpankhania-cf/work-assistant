"""`assistant report`, called in this process on the folder that a run left."""

import json
from pathlib import Path

import pytest

from assistant.cli import main
from tests.report.asked import FAILED, leave_asks
from tests.report.test_ops import WRITTEN, _journal, _post, _reader, _trace


@pytest.fixture
def worked(tmp_path: Path) -> Path:
    """The output folder of a run with one finished request."""
    out = tmp_path / "out"
    _journal(out / "state", *WRITTEN)
    _trace(out / "state", _reader(), _post())
    return out


def test_report_writes_the_metrics_and_the_page_beside_the_outcomes(worked: Path) -> None:
    assert main(["report", "--out", str(worked)]) == 0

    metrics = json.loads((worked / "metrics.json").read_text("utf-8"))
    assert (metrics["finished"], (worked / "report.html").is_file()) == (1, True)


def test_report_changes_nothing_in_the_state_folder(worked: Path) -> None:
    before = {path: path.read_bytes() for path in (worked / "state").rglob("*") if path.is_file()}

    main(["report", "--out", str(worked)])

    assert {p: p.read_bytes() for p in (worked / "state").rglob("*") if p.is_file()} == before


def test_report_takes_the_state_folder_from_the_same_setting_as_a_run(
    worked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASSISTANT_STATE_DIR", str(worked / "state"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    main(["report", "--out", str(elsewhere)])

    link = 'href="../out/state/traces/WA-D003.jsonl"'
    assert link in (elsewhere / "report.html").read_text("utf-8")


def test_report_with_prices_gives_the_cost(worked: Path, tmp_path: Path) -> None:
    prices = tmp_path / "prices.json"
    prices.write_text('{"small-1": {"input": 1, "output": 10}}', "utf-8")

    main(["report", "--out", str(worked), "--prices", str(prices)])

    assert json.loads((worked / "metrics.json").read_text("utf-8"))["cost_usd"] == pytest.approx(0.002)


@pytest.mark.parametrize(
    "text",
    ["", "[]", '{"small-1": 3}', '{"small-1": {"input": 1}}', '{"small-1": {"input": -1, "output": 1}}'],
    ids=["empty", "a list", "one number", "no output price", "below zero"],
)
def test_report_with_prices_it_cannot_read_stops(
    worked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    prices = tmp_path / "prices.json"
    prices.write_text(text, "utf-8")

    exit_code = main(["report", "--out", str(worked), "--prices", str(prices)])

    assert (exit_code, "prices" in capsys.readouterr().err) == (2, True)


def test_report_where_no_run_was_says_so_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["report", "--out", str(tmp_path)])

    assert (exit_code, "no journal" in capsys.readouterr().err) == (2, True)
    assert list(tmp_path.iterdir()) == []


def test_report_needs_no_service_url(worked: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASSISTANT_SERVICE_URL", raising=False)

    assert main(["report", "--out", str(worked)]) == 0


def test_report_of_a_run_with_too_many_asks_affected_says_so_apart_from_the_alerts_of_requests(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _journal(tmp_path / "state", "ended")
    leave_asks(tmp_path / "state", FAILED, FAILED, FAILED)

    exit_code = main(["report", "--out", str(tmp_path)])

    said = (
        "1 of 1 requests, 0 alerts. Of the whole run: too many model asks needed a fallback or failed, 3 of 3"
    )
    assert (exit_code, said in capsys.readouterr().out) == (0, True)
