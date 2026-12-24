"""The command when a call never ends, when it is killed, and when the same command is given again.

Two requests of the development queue, one IT and one Travel, on the assessors' mock. The mock's own tables
say what was written. The readings are stand-ins (readings.py).
"""

import json
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tests.command.conftest import command, finished
from tests.command.relay import Holds, relaying
from tests.contracts.support import LABELS, WORLD
from tests.joined.mock import Mock, serving

pytestmark = pytest.mark.slow


def _first(workflow: str) -> dict[str, Any]:
    """The first request of this workflow whose expected end is a new record."""
    found: dict[str, Any] = next(
        task
        for task in WORLD["tasks"]
        if (label := LABELS[task["task_id"]])["workflow"] == workflow and label["action"] == "submit"
    )
    return found


IT, TRAVEL = _first("it"), _first("travel")
BOTH_WRITTEN = {IT["task_id"]: "submit", TRAVEL["task_id"]: "submit"}


def _is_it_write(method: str, path: str) -> bool:
    return method == "POST" and path == "/v1/it/tickets"


def _is_it_read(method: str, path: str) -> bool:
    return method == "GET" and path.startswith("/v1/it/tickets")


@contextmanager
def _serving(folder: Path, tasks: list[dict[str, Any]]) -> Iterator[Mock]:
    (folder / "world").mkdir()
    world = json.dumps({**WORLD, "tasks": tasks})
    (folder / "world" / "dataset.json").write_text(world, encoding="utf-8")
    with serving(folder / "mock.sqlite", folder / "world") as running:
        yield running


@pytest.fixture
def mock(tmp_path: Path) -> Iterator[Mock]:
    with _serving(tmp_path, [IT, TRAVEL]) as running:
        yield running


def _actions(out: Path) -> dict[str, str]:
    rows = json.loads((out / "submissions.json").read_text(encoding="utf-8"))
    return {row["task_id"]: row["action"] for row in rows}


def _written(mock: Mock) -> list[str]:
    """The task of every write, so a second write of one task shows twice."""
    return sorted(row["task_id"] for row in mock.writes())


# ---------- a call that never ends ----------
def test_run_stops_a_write_whose_reply_never_ends_and_finds_what_it_wrote(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    with relaying(mock, _is_it_write) as relay:
        finished(relay.url, tmp_path / "out", replies, "--request-seconds", "12")

    assert (_actions(tmp_path / "out"), _written(mock)) == (BOTH_WRITTEN, sorted(BOTH_WRITTEN))


def test_run_over_its_limit_writes_a_complete_file_and_the_next_run_goes_on(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    def second_request(method: str, path: str) -> bool:  # the Travel request comes first, and has written
        return _is_it_read(method, path) and bool(mock.writes())

    with relaying(mock, second_request) as relay:
        finished(relay.url, tmp_path / "out", replies, "--run-seconds", "12")
    first = _actions(tmp_path / "out")

    finished(mock.url, tmp_path / "out", replies)

    assert (first, _actions(tmp_path / "out")) == ({**BOTH_WRITTEN, IT["task_id"]: "clarify"}, BOTH_WRITTEN)


def test_run_whose_queue_read_never_ends_stops_and_says_why(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    with relaying(mock, lambda _, path: path == "/v1/tasks") as relay:
        process = finished(relay.url, tmp_path / "out", replies, "--request-seconds", "2", wait=15)

    assert (process.returncode, process.stderr) == (2, "assistant: the start checks did not end in time\n")


def test_run_whose_last_receipt_read_never_ends_still_writes_the_file(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    def last_read(method: str, path: str) -> bool:  # the Travel request was finished before the IT write
        is_listing = method == "GET" and path.startswith("/v1/travel/requests")
        return is_listing and len(mock.writes()) == len(BOTH_WRITTEN)

    with relaying(mock, last_read) as relay:
        process = finished(relay.url, tmp_path / "out", replies, "--request-seconds", "12", wait=60)

    assert (process.returncode, _actions(tmp_path / "out")) == (0, BOTH_WRITTEN)


# A test run started in the background ignores Ctrl-C, and so would the command it starts.
HEARS_CTRL_C = (
    sys.executable,
    "-c",
    "import os, signal, sys; signal.signal(2, signal.SIG_DFL); os.execv(sys.argv[1], sys.argv[1:])",
)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot send Ctrl-C to one process alone")
def test_run_stopped_by_ctrl_c_says_so_in_one_line(mock: Mock, tmp_path: Path, replies: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    with relaying(mock, _is_it_read) as relay:
        given = command(relay.url, out, replies)
        with subprocess.Popen(
            [*HEARS_CTRL_C, *given], cwd=out, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as process:
            held = relay.held.wait(30)
            process.send_signal(signal.SIGINT) if held else process.kill()
            _, said = process.communicate(timeout=15)

    assert (process.returncode, said) == (130, b"assistant: stopped by hand. The same command goes on\n")


# ---------- a service that fails for a moment ----------
@pytest.mark.parametrize("path", ["/v1/tasks", "/health", "/v1/policies"])
def test_run_whose_service_stumbles_at_the_start_works_the_queue(
    mock: Mock, tmp_path: Path, replies: Path, path: str
) -> None:
    with relaying(mock, lambda _, asked: asked == path, fails=2) as relay:
        process = finished(relay.url, tmp_path / "out", replies)

    warned = "warning" in process.stdout
    assert (process.returncode, warned, _written(mock)) == (0, False, sorted(BOTH_WRITTEN))


def test_run_whose_last_receipt_reads_fail_warns_that_states_may_be_old(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    def after_both_writes(method: str, _path: str) -> bool:
        return method == "GET" and len(mock.writes()) == len(BOTH_WRITTEN)

    with relaying(mock, after_both_writes, fails=10_000) as relay:
        process = finished(relay.url, tmp_path / "out", replies)

    warned = "warning: some receipts were not read again, so their states may be old" in process.stdout
    assert (process.returncode, warned, _actions(tmp_path / "out")) == (0, True, BOTH_WRITTEN)


def _is_up_to(checks: int) -> Holds:
    """The service gives nothing about an employee, and answers so many health reads before it goes down."""
    asked = list[str]()

    def down(_method: str, path: str) -> bool:
        asked.append(path)
        return path.startswith("/v1/employees") or asked.count("/health") > checks

    return down


def test_run_in_a_long_outage_stops_and_the_next_one_does_every_request(
    tmp_path: Path, replies: Path
) -> None:
    travel = [task for task in WORLD["tasks"] if LABELS[task["task_id"]]["workflow"] == "travel"]
    with _serving(tmp_path, travel) as mock:
        with relaying(mock, _is_up_to(1), fails=10_000) as relay:
            process = finished(relay.url, tmp_path / "out", replies)
        stopped = (
            process.returncode,
            process.stdout.count("travel clarify"),
            len(_actions(tmp_path / "out")),
        )

        again = finished(mock.url, tmp_path / "out", replies)

    expected = {task["task_id"]: LABELS[task["task_id"]]["action"] for task in travel}
    assert (stopped, _actions(tmp_path / "out")) == ((2, 5, len(travel)), expected), again.stdout


# ---------- a command that is killed ----------
def _is_confirmation(method: str, path: str) -> bool:
    return method == "POST" and path == "/v1/confirmations"


def _kill_when_held(mock: Mock, holds: Holds, out: Path, replies: Path, *, pass_on: bool) -> None:
    """Gives the command, and kills it with SIGKILL while the chosen call is being held."""
    out.mkdir()
    with (
        relaying(mock, holds, pass_on=pass_on) as relay,
        subprocess.Popen(command(relay.url, out, replies), cwd=out, stdout=subprocess.PIPE) as process,
    ):
        assert relay.held.wait(30)
        process.kill()


def test_run_killed_before_a_write_then_given_again_writes_each_once(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    _kill_when_held(mock, _is_confirmation, tmp_path / "out", replies, pass_on=True)

    finished(mock.url, tmp_path / "out", replies)

    assert (_actions(tmp_path / "out"), _written(mock)) == (BOTH_WRITTEN, sorted(BOTH_WRITTEN))


def test_run_killed_between_two_requests_then_given_again_writes_each_once(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    given = command(mock.url, out, replies)
    with subprocess.Popen(given, cwd=out, stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout is not None
        next(line for line in process.stdout if line.startswith(TRAVEL["task_id"]))
        process.kill()

    finished(mock.url, out, replies)

    assert (_actions(out), _written(mock)) == (BOTH_WRITTEN, sorted(BOTH_WRITTEN))


def test_run_killed_just_after_a_write_then_given_again_writes_each_once(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    _kill_when_held(mock, _is_it_write, tmp_path / "out", replies, pass_on=True)

    finished(mock.url, tmp_path / "out", replies)

    assert (_actions(tmp_path / "out"), _written(mock)) == (BOTH_WRITTEN, sorted(BOTH_WRITTEN))


def test_run_killed_while_a_write_was_leaving_is_never_sent_again(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    # What a kill can still lose: the write was journaled as started and never arrived. Nobody can tell that
    # from a lost reply, so the request ends as `clarify` and nothing is sent twice (D-07).
    _kill_when_held(mock, _is_it_write, tmp_path / "out", replies, pass_on=False)

    finished(mock.url, tmp_path / "out", replies)

    lost = {**BOTH_WRITTEN, IT["task_id"]: "clarify"}
    assert (_actions(tmp_path / "out"), _written(mock)) == (lost, [TRAVEL["task_id"]])


# ---------- two runs at once ----------
def test_run_beside_a_live_one_stops_and_the_first_writes_each_once(
    mock: Mock, tmp_path: Path, replies: Path
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    with (
        relaying(mock, _is_it_write) as relay,
        subprocess.Popen(
            command(relay.url, out, replies, "--request-seconds", "12"), cwd=out, stdout=subprocess.PIPE
        ) as first,
    ):
        assert relay.held.wait(30)
        second = finished(mock.url, out, replies)
        first.communicate(timeout=60)

    said = "assistant: another run is at work on this state folder\n"
    assert (second.returncode, second.stderr, first.returncode) == (2, said, 0)
    assert (_actions(out), _written(mock)) == (BOTH_WRITTEN, sorted(BOTH_WRITTEN))
