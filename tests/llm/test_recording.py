"""Record and replay. The live side is the real ladder over a scripted wire."""

import json
from pathlib import Path
from typing import Any

import pytest

from core.contracts import Monday, Shape
from core.llm.recording import Recorder, Replay, ReplayError
from core.ports.model import ModelFailure
from tests.llm.fakes import CALL, CANARY, ENDPOINT, PROMPTS, ROLES, Reading, Setup, ok, refused

LOOPBACK = "http://127.0.0.1:8775"


class OtherReading(Shape):
    week_start: Monday
    quote: str


def _record(path: Path, setup: Setup) -> Any:
    return Recorder(setup.model, path, ROLES, PROMPTS).ask(CALL, Reading)


def _replay(path: Path, url: str = LOOPBACK, roles: Any = ROLES, prompts: Any = PROMPTS) -> Replay:
    return Replay(path, url, roles, prompts)


@pytest.fixture
def recorded(tmp_path: Path) -> Path:
    path = tmp_path / "replies.jsonl"
    _record(path, Setup(ok()))
    return path


def test_replay_gives_back_the_same_reply(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"

    live = _record(path, Setup(ok()))

    assert _replay(path).ask(CALL, Reading) == live


def test_replay_of_a_failure_is_the_same_failure(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    with pytest.raises(ModelFailure):
        _record(path, Setup(refused(400)))

    with pytest.raises(ModelFailure, match=r"^M2: bad_schema$"):
        _replay(path).ask(CALL, Reading)


def test_replay_of_a_call_recorded_twice_is_the_later_reply(recorded: Path) -> None:
    later = _record(recorded, Setup(ok({"week_start": "2031-03-10", "quote": "later"})))

    assert _replay(recorded).ask(CALL, Reading) == later


# ---------- what makes a call another call ----------
@pytest.mark.parametrize(
    "changes",
    [{"input": "other words"}, {"prompt_version": "v2"}, {"role": "reader.mid"}],
    ids=["input", "prompt version", "role"],
)
def test_replay_of_a_call_that_differs_is_refused(recorded: Path, changes: dict[str, str]) -> None:
    with pytest.raises(ReplayError, match="no reply recorded for M2"):
        _replay(recorded).ask(CALL.model_copy(update=changes), Reading)


@pytest.mark.parametrize(
    ("roles", "prompts"),
    [({**ROLES, "reader.small": "newer"}, PROMPTS), (ROLES, {**PROMPTS, ("M2", "v1"): "Edited."})],
    ids=["deployment", "instructions edited under the same version"],
)
def test_replay_after_the_setup_changed_is_refused(recorded: Path, roles: Any, prompts: Any) -> None:
    with pytest.raises(ReplayError, match="no reply recorded for M2"):
        _replay(recorded, roles=roles, prompts=prompts).ask(CALL, Reading)


def test_replay_into_another_shape_is_refused(recorded: Path) -> None:
    with pytest.raises(ReplayError, match="no reply recorded for M2"):
        _replay(recorded).ask(CALL, OtherReading)


# ---------- never in the holdout ----------
@pytest.mark.parametrize(
    "url",
    [
        "https://assessor.example",
        "http://10.0.0.7:8775",
        "http://127.0.0.1.example",
        "http://127.0.0.1@x.example",
    ],
    ids=["public", "on the room's network", "name that starts like loopback", "loopback as a user name"],
)
def test_replay_against_a_service_on_another_machine_is_refused(recorded: Path, url: str) -> None:
    with pytest.raises(ReplayError, match="only against a service on this machine"):
        _replay(recorded, url)


# ---------- the file ----------
def test_recording_holds_no_input_text(tmp_path: Path) -> None:
    path = tmp_path / "replies.jsonl"
    _record(path, Setup(ok({"week_start": "2031-03-03", "quote": "x"})))

    assert [text for text in (CANARY, ENDPOINT, "token-1") if text in path.read_text()] == []


def test_replay_of_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ReplayError, match="cannot read the recording"):
        _replay(tmp_path / "none.jsonl")


@pytest.mark.parametrize("line", ["not json", "[]", '{"key": 1}'], ids=["text", "list", "no reply"])
def test_replay_of_a_damaged_file_is_refused_without_repeating_it(recorded: Path, line: str) -> None:
    recorded.write_text(recorded.read_text() + line + "\n")

    with pytest.raises(ReplayError, match=r"^line 2 of the recording is damaged$"):
        _replay(recorded)


def test_replay_of_a_reply_that_no_longer_fits_its_shape_is_refused(recorded: Path) -> None:
    row = json.loads(recorded.read_text())
    recorded.write_text(json.dumps({**row, "output": {"quote": CANARY}}) + "\n")

    with pytest.raises(ReplayError, match=r"^the reply recorded for M2 does not fit its shape$"):
        _replay(recorded).ask(CALL, Reading)


def test_recorder_of_a_call_with_no_prompt_is_refused(tmp_path: Path) -> None:
    # The live model would fail on it, so a stand-in that answers would hide that.
    recorder = Recorder(Setup(ok()).model, tmp_path / "replies.jsonl", ROLES, {})

    with pytest.raises(ReplayError, match=f"no prompt for {CALL.call_id}"):
        recorder.ask(CALL, Reading)
