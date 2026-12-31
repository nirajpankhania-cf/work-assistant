"""`assistant trace replay`, called in this process on the folder that a run left."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.cli import main
from core.gateway.airlock import Register
from core.journal import open_journal
from core.telemetry.tracing import Tracing, trace_file
from tests.telemetry.collector import Collector, listening

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)
NOBODY = "http://127.0.0.1:9"  # nothing listens there


@pytest.fixture
def phoenix() -> Iterator[Collector]:
    with listening() as server:
        yield server


@pytest.fixture
def out(tmp_path: Path) -> Path:
    """A run that worked two requests to their end."""
    state = tmp_path / "out" / "state"
    journal = open_journal(state)
    run = journal.for_run("run-1")
    run.take_lease(NOON, timedelta(minutes=1))
    tracing = Tracing()
    for task_id in ("T-1", "T-2"):
        run.start_task(task_id)
        with tracing.task(state, task_id, 1, Register()), tracing.span("node", f"step of {task_id}"):
            pass
    run.release(NOON, finished=True)
    journal.close()
    return tmp_path / "out"


def _replay(out: Path, phoenix: str) -> int:
    return main(["trace", "replay", "--out", str(out), "--phoenix-url", phoenix])


def test_replay_sends_every_request_and_says_how_much(
    out: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _replay(out, phoenix.url)

    assert (exit_code, phoenix.names()) == (0, ["step of T-1", "T-1", "step of T-2", "T-2"])
    assert capsys.readouterr().out == f"sent 4 spans of 2 requests to {phoenix.url}\n"


def test_replay_names_the_run_by_when_it_first_started(out: Path, phoenix: Collector) -> None:
    _replay(out, phoenix.url)

    sessions = {
        attribute.value.string_value
        for span in phoenix.spans()
        for attribute in span.attributes
        if attribute.key == "session.id"
    }
    assert sessions == {NOON.isoformat()}


# ---------- what is not sent ----------
def test_replay_to_another_machine_is_refused_and_sends_nothing(
    out: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _replay(out, "http://127.0.0.1@example.com")

    assert (exit_code, "Phoenix must be on this machine" in capsys.readouterr().err) == (2, True)


def test_replay_with_nobody_there_says_so_in_one_line(out: Path, capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = _replay(out, NOBODY)

    said = capsys.readouterr()
    assert (exit_code, said.out, said.err.count("\n")) == (2, "", 1)
    assert "scripts/phoenix.sh starts one" in said.err


def test_replay_whose_first_request_got_no_yes_does_not_say_that_nothing_was_sent(
    out: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with listening(takes=0) as phoenix:  # it was given the request, and may have kept it
        _replay(out, phoenix.url)

    said = capsys.readouterr().err
    assert (phoenix.names(), "Nothing was sent" in said) == (["step of T-1", "T-1"], False)
    assert "The same command again adds nothing twice" in said


def test_replay_that_is_cut_off_says_how_much_was_sent(out: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with listening(takes=1) as phoenix:
        exit_code = _replay(out, phoenix.url)

    assert (exit_code, "Only 2 spans of 1 of 2 requests were sent" in capsys.readouterr().err) == (2, True)


def test_replay_of_a_folder_with_no_run_says_so_and_writes_nothing(
    tmp_path: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _replay(tmp_path, phoenix.url)

    assert (exit_code, "no journal of a run" in capsys.readouterr().err) == (2, True)
    assert list(tmp_path.iterdir()) == []


def test_replay_changes_nothing_that_the_run_left(out: Path, phoenix: Collector) -> None:
    left = {path: path.read_bytes() for path in out.rglob("*") if path.is_file()}

    _replay(out, phoenix.url)

    assert {path: path.read_bytes() for path in out.rglob("*") if path.is_file()} == left


# ---------- a trace that is not whole ----------
def test_replay_counts_the_lines_that_it_skipped(
    out: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    path = trace_file(out / "state", "T-1")
    twice = path.read_text(encoding="utf-8").splitlines()[0]
    path.write_text(f'{twice}\n{path.read_text(encoding="utf-8")}{{"half', encoding="utf-8")

    exit_code = _replay(out, phoenix.url)

    assert (exit_code, "skipped: 2 lines, damaged or there twice\n" in capsys.readouterr().out) == (0, True)


def test_replay_names_a_start_whose_own_lines_are_lost(
    out: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    path = trace_file(out / "state", "T-1")
    path.write_text(path.read_text(encoding="utf-8").splitlines()[1], encoding="utf-8")

    _replay(out, phoenix.url)

    assert phoenix.names() == ["step of T-2", "T-2"]
    assert "not sent: 1 start of a request whose own lines are lost" in capsys.readouterr().out


def test_replay_counts_a_request_that_left_no_trace(
    out: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    trace_file(out / "state", "T-1").unlink()

    _replay(out, phoenix.url)

    assert "not sent: 1 request with no trace that can be read" in capsys.readouterr().out


@pytest.mark.parametrize("left", ["", '{"half\n'], ids=["nothing", "no line that can be read"])
def test_replay_counts_a_request_whose_trace_gives_nothing(
    left: str, out: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    trace_file(out / "state", "T-1").write_text(left, encoding="utf-8")

    _replay(out, phoenix.url)

    said = capsys.readouterr().out
    assert "sent 2 spans of 1 request" in said
    assert "not sent: 1 request with no trace that can be read" in said


def _left_open(out: Path, *, beat: datetime) -> None:
    """Another run started a third request, and its last heartbeat was then."""
    state = out / "state"
    journal = open_journal(state)
    run = journal.for_run("run-2")
    run.take_lease(beat, timedelta(seconds=10))
    run.start_task("T-3")
    journal.close()
    whole = trace_file(state, "T-1").read_text(encoding="utf-8").splitlines()[0]
    trace_file(state, "T-3").write_text(whole.replace("T-1", "T-3"), encoding="utf-8")


def test_replay_holds_back_the_request_that_a_run_is_working(
    out: Path, phoenix: Collector, capsys: pytest.CaptureFixture[str]
) -> None:
    _left_open(out, beat=datetime.now(UTC))

    _replay(out, phoenix.url)

    assert "T-3" not in phoenix.names()
    assert "not sent: 1 request with no end yet" in capsys.readouterr().out


def test_replay_sends_the_request_of_a_run_that_was_killed(out: Path, phoenix: Collector) -> None:
    _left_open(out, beat=NOON)

    _replay(out, phoenix.url)

    assert "T-3" in phoenix.names()
