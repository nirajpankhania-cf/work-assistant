"""The command itself, called in this process: its settings, its exit codes and what it says when it stops."""

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from assistant.cli import main
from assistant.lease import held
from core.contracts import Shape
from core.journal import JOURNAL_FILE, only_reading, open_journal
from core.ports.model import ModelCall, ModelFailure, ModelReply
from tests.contracts.support import WORLD
from tests.gateway.finds import FindsSecrets
from tests.joined.mock import serving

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


@pytest.mark.parametrize("seconds", ["0", "-5", "nan", "soon", "inf", "86401"])
@pytest.mark.parametrize("limit", ["--request-seconds", "--run-seconds"])
def test_run_with_a_limit_that_is_no_time_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], limit: str, seconds: str
) -> None:
    with pytest.raises(SystemExit):
        main(["run", "--service-url", NOWHERE, "--out", str(tmp_path), limit, seconds])

    assert f"argument {limit}: not a number of seconds" in capsys.readouterr().err


@pytest.mark.parametrize("setting", ["ASSISTANT_REQUEST_SECONDS", "ASSISTANT_RUN_SECONDS"])
def test_run_takes_its_limits_from_the_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    monkeypatch.setenv(setting, "soon")

    with pytest.raises(SystemExit):
        main(["run", "--service-url", NOWHERE, "--out", str(tmp_path)])

    assert "not a number of seconds" in capsys.readouterr().err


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


def _world(folder: Path, **changed: object) -> Path:
    """The development world with some parts changed, as a folder the mock can serve."""
    folder.mkdir()
    (folder / "dataset.json").write_text(json.dumps({**WORLD, **changed}), encoding="utf-8")
    return folder


def _run(url: str, out: Path, recording: Path) -> int:
    return main(["run", "--service-url", url, "--out", str(out), "--replay", str(recording)])


def test_run_with_an_empty_queue_writes_an_empty_file_with_a_warning(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[])) as mock:
        exit_code = _run(mock.url, tmp_path / "out", recording)

    written = (tmp_path / "out" / "submissions.json").read_text(encoding="utf-8")
    assert (exit_code, written, "warning: the queue is empty" in capsys.readouterr().out) == (0, "[]", True)


def test_run_with_an_empty_queue_is_a_finished_run(tmp_path: Path, recording: Path) -> None:
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[])) as mock:
        _run(mock.url, tmp_path / "out", recording)

    with only_reading(tmp_path / "out" / "state") as journal:
        assert [finish is not None for _, finish in journal.runs()] == [True]


def test_run_with_an_empty_queue_whose_file_cannot_be_written_is_not_a_finished_run(
    tmp_path: Path, recording: Path
) -> None:
    (tmp_path / "out" / "submissions.json").mkdir(parents=True)

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[])) as mock:
        exit_code = _run(mock.url, tmp_path / "out", recording)

    with only_reading(tmp_path / "out" / "state") as journal:
        assert (exit_code, [finish for _, finish in journal.runs()]) == (1, [None])


def test_run_whose_only_request_names_no_employee_still_writes_the_file(
    tmp_path: Path, recording: Path
) -> None:
    row = {**WORLD["tasks"][0], "employee_id": None}

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[row])) as mock:
        _run(mock.url, tmp_path / "out", recording)

    [outcome] = json.loads((tmp_path / "out" / "submissions.json").read_text(encoding="utf-8"))
    assert (outcome["task_id"], outcome["action"]) == (row["task_id"], "clarify")


def test_run_reads_the_queue_once_and_nothing_else_without_a_task(tmp_path: Path, recording: Path) -> None:
    # Fast twin of the audit check in test_run.py: the assessors count these reads.
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[])) as mock:
        _run(mock.url, tmp_path / "out", recording)

        assert mock.reads_without_a_task() == 1


def _request(task_id: str, employee_id: str | None = None) -> dict[str, object]:
    """A request that ends as `clarify` before any model is asked: it names no employee."""
    return {**WORLD["tasks"][0], "task_id": task_id, "employee_id": employee_id}


def _actions(out: Path) -> dict[str, str]:
    rows = json.loads((out / "submissions.json").read_text(encoding="utf-8"))
    return {row["task_id"]: row["action"] for row in rows}


def test_run_again_with_a_damaged_outcome_in_the_journal_still_works_the_queue(
    tmp_path: Path, recording: Path
) -> None:
    open_journal(tmp_path / "out" / "state").close()
    with closing(sqlite3.connect(tmp_path / "out" / "state" / JOURNAL_FILE)) as db, db:
        db.execute("INSERT INTO outcomes VALUES ('T-1', '{}', 1, 0)")
    tasks = [_request("T-1"), _request("T-2")]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        exit_code = _run(mock.url, tmp_path / "out", recording)

    assert (exit_code, _actions(tmp_path / "out")) == (0, {"T-1": "clarify", "T-2": "clarify"})


@pytest.mark.parametrize("odd", [_request("T-1", ""), _request("T/1")], ids=["no employee", "a slash"])
def test_run_whose_first_request_has_odd_ids_still_works_the_queue(
    tmp_path: Path, recording: Path, odd: dict[str, object]
) -> None:
    tasks = [odd, _request("T-2")]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        exit_code = _run(mock.url, tmp_path / "out", recording)

    assert (exit_code, list(_actions(tmp_path / "out"))) == (0, [odd["task_id"], "T-2"])


def test_run_with_no_usable_ids_at_all_stops_and_says_why(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks = [_request("T-1", "")]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        exit_code = _run(mock.url, tmp_path / "out", recording)

    assert (exit_code, "no request in the queue has IDs" in capsys.readouterr().err) == (2, True)


@contextmanager
def _answering(body: object) -> Iterator[str]:
    """A service, or something in front of it, that gives this body for every route."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            said = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def log_message(self, *_: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_address[1]}"
        server.shutdown()
        thread.join()


@pytest.mark.parametrize(
    "body",
    [{"message": "starting"}, {"tasks": {}}, {"tasks": [{"task_id": ""}]}],
    ids=["no tasks", "tasks in another shape", "no usable row"],
)
def test_run_whose_queue_cannot_be_understood_stops_and_leaves_the_file(
    tmp_path: Path, recording: Path, body: object
) -> None:
    earlier = tmp_path / "out" / "submissions.json"
    earlier.parent.mkdir()
    earlier.write_text("an earlier run", encoding="utf-8")

    with _answering(body) as url:
        exit_code = _run(url, tmp_path / "out", recording)

    assert (exit_code, earlier.read_text(encoding="utf-8")) == (2, "an earlier run")


def test_run_with_writes_on_in_a_folder_used_with_writes_off_stops_and_says_why(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # What the first run finished is final in the journal, so the second would send none of it.
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[_request("T-1")])) as mock:
        monkeypatch.setenv("ASSISTANT_WRITES_ENABLED", "false")
        off = _run(mock.url, tmp_path / "out", recording)
        monkeypatch.setenv("ASSISTANT_WRITES_ENABLED", "true")
        on = _run(mock.url, tmp_path / "out", recording)

    said = capsys.readouterr().err
    assert (off, on, "used with writes off" in said, "only if nothing was written" in said) == (
        0,
        2,
        True,
        True,
    )


def test_run_names_the_workflow_and_the_values_that_no_served_policy_gives(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    others = {i: text for i, text in WORLD["policies"].items() if "Access Issues queue" not in text}
    world = _world(tmp_path / "world", tasks=[_request("T-1")], policies=others)

    with serving(tmp_path / "mock.sqlite", world) as mock:
        _run(mock.url, tmp_path / "out", recording)

    warned = [line for line in capsys.readouterr().out.splitlines() if line.startswith("warning")]
    assert warned == [
        "warning: it requests end as clarify, because their policy could not be read: service desk queue"
    ]


# ---------- the lease ----------
def test_run_beside_a_live_run_stops_and_says_why(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"

    with held(out / "state", "the first run"):
        exit_code = _run(NOWHERE, out, recording)

    said = capsys.readouterr().err
    assert (exit_code, said) == (2, "assistant: another run is at work on this state folder\n")


# ---------- the output ----------
def test_run_whose_output_cannot_be_written_exits_with_1(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "out" / "submissions.json").mkdir(parents=True)  # no file can take its place

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[])) as mock:
        exit_code = _run(mock.url, tmp_path / "out", recording)

    assert (exit_code, "the output file cannot be written" in capsys.readouterr().err) == (1, True)


def test_run_with_an_unexpected_error_shows_only_its_type(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], recording: Path
) -> None:
    # The HTTP library refuses this port, and its message repeats it.
    exit_code = _run("http://127.0.0.1:planted", tmp_path / "out", recording)

    said = capsys.readouterr().err
    assert (exit_code, "InvalidURL" in said, "planted" in said) == (1, True, False)


# ---------- one chosen request ----------
def _run_one(url: str, out: Path, recording: Path, task_id: str, *more: str) -> int:
    given = ["run", "--service-url", url, "--out", str(out), "--replay", str(recording)]
    return main([*given, "--task", task_id, *more])


def test_run_with_a_task_writes_only_that_outcome(tmp_path: Path, recording: Path) -> None:
    tasks = [_request("T-1"), _request("T-2"), _request("T-3")]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        exit_code = _run_one(mock.url, tmp_path / "out", recording, "T-2")

    assert (exit_code, _actions(tmp_path / "out")) == (0, {"T-2": "clarify"})


def test_run_with_a_task_the_queue_does_not_hold_stops_and_writes_no_file(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[_request("T-1")])) as mock:
        exit_code = _run_one(mock.url, tmp_path / "out", recording, "T-9")

    said = capsys.readouterr().err
    assert (exit_code, said, (tmp_path / "out" / "submissions.json").exists()) == (
        2,
        "assistant: no request in the queue has the ID T-9\n",
        False,
    )


def test_run_with_a_task_in_a_folder_where_a_request_was_started_is_refused(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks = [_request("T-1"), _request("T-2")]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        _run_one(mock.url, tmp_path / "out", recording, "T-1")
        exit_code = _run_one(mock.url, tmp_path / "out", recording, "T-2")

    said = capsys.readouterr().err
    assert (exit_code, "use a new folder" in said, _actions(tmp_path / "out")) == (
        2,
        True,
        {"T-1": "clarify"},
    )


def test_run_with_a_task_in_a_used_folder_says_how_to_look_up_a_write(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[_request("T-1")])) as mock:
        _run_one(mock.url, tmp_path / "out", recording, "T-1")
        _run_one(mock.url, tmp_path / "out", recording, "T-1")

    said = capsys.readouterr().err
    assert ("only if nothing was sent" in said, "same --out without --task" in said) == (True, True)


def test_run_with_a_task_takes_a_folder_that_an_unknown_id_was_tried_in(
    tmp_path: Path, recording: Path
) -> None:
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[_request("T-1")])) as mock:
        _run_one(mock.url, tmp_path / "out", recording, "T-9")
        exit_code = _run_one(mock.url, tmp_path / "out", recording, "T-1")

    assert (exit_code, _actions(tmp_path / "out")) == (0, {"T-1": "clarify"})


def test_run_with_a_task_that_is_not_finished_does_not_say_the_same_command_goes_on(
    tmp_path: Path, recording: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=[_request("T-1")])) as mock:
        _run_one(mock.url, tmp_path / "out", recording, "T-1", "--run-seconds", "0.000001")

    warned = [line for line in capsys.readouterr().out.splitlines() if "not finished" in line]
    assert warned[-1] == (
        "warning: the request is not finished. "
        "Run it in a new folder, but only if nothing was sent from this one"
    )


def test_run_with_a_task_stopped_by_hand_says_to_use_a_new_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(*_: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr("assistant.cli.run", interrupted)  # no signal can be sent to this process safely

    exit_code = main(["run", "--out", str(tmp_path), "--task", "T-1"])

    said = capsys.readouterr().err
    assert (exit_code, "only if nothing was sent" in said, "same --out without --task" in said) == (
        130,
        True,
        True,
    )


def test_run_with_two_tasks_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    given = ["run", "--service-url", NOWHERE, "--out", str(tmp_path), "--task", "T-1", "--task", "T-2"]

    with pytest.raises(SystemExit) as stopped:
        main(given)

    assert (stopped.value.code, "give --task only once" in capsys.readouterr().err) == (2, True)


def test_run_with_a_task_that_names_no_employee_still_ends_as_clarify(
    tmp_path: Path, recording: Path
) -> None:
    # The start checks read under the ID of a request. The chosen one has none that can be used.
    tasks = [_request("T-1", ""), _request("T-2")]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        exit_code = _run_one(mock.url, tmp_path / "out", recording, "T-1")

    assert (exit_code, _actions(tmp_path / "out")) == (0, {"T-1": "clarify"})


# ---------- the check of the readers ----------
class _NoReader:
    """M9 finds the secret. M1 does not answer, so the run stops at its check."""

    def __init__(self) -> None:
        self.finds, self.framed = FindsSecrets({TOLD: ["juniper"]}), list[str]()

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        if call.call_id == "M9":
            return self.finds.ask(call, output)
        self.framed.append(call.input)
        raise ModelFailure(call.call_id, "server_error")


TOLD = "Please do my timesheet. The side door opens with juniper."


def test_run_checks_the_readers_with_a_request_that_m9_has_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = _NoReader()
    monkeypatch.setattr("assistant.cli.models_for", lambda *_: models)
    tasks = [{**WORLD["tasks"][0], "utterance": TOLD}]

    with serving(tmp_path / "mock.sqlite", _world(tmp_path / "world", tasks=tasks)) as mock:
        main(["run", "--service-url", mock.url, "--out", str(tmp_path / "out")])

    [asked] = models.framed
    assert asked.endswith("The side door opens with [withheld].\n</request>")
