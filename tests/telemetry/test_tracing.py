"""The trace file of one request (ARCHITECTURE.md §7.2, D-67)."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from core.contracts import Shape
from core.gateway.airlock import Register
from core.ports.model import ModelCall, ModelFailure, ModelReply
from core.telemetry.tracing import TracedModels, Tracing, note_fallback

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)


def _tracing() -> Tracing:
    ticks: Iterator[float] = iter(range(1000))
    return Tracing(now=lambda: NOON, clock=lambda: next(ticks))


def _lines(folder: Path, task_id: str = "T-1") -> list[dict[str, Any]]:
    text = (folder / "traces" / f"{task_id}.jsonl").read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


# ---------- the file ----------
def test_task_leaves_a_line_when_it_starts_and_one_when_it_ends(tmp_path: Path) -> None:
    with _tracing().task(tmp_path, "T-1", 1, Register()) as task:
        task.set({"assistant.action": "submit"})

    assert [(line["state"], line["attributes"].get("assistant.action")) for line in _lines(tmp_path)] == [
        ("started", None),
        ("ended", "submit"),
    ]


def test_task_that_is_killed_leaves_what_had_ended(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()):
        with tracing.span("node", "frame"):
            pass

        seen = [(line["name"], line["state"]) for line in _lines(tmp_path)]

    assert seen == [("T-1", "started"), ("frame", "ended")]


def test_span_names_the_span_it_ran_inside(tmp_path: Path) -> None:
    tracing = _tracing()
    with (
        tracing.task(tmp_path, "T-1", 2, Register()),
        tracing.span("node", "gather"),
        tracing.span("http", "/v1/codes"),
    ):
        pass

    assert [(line["id"], line["parent"], line["name"]) for line in _lines(tmp_path)] == [
        ("1.1", None, "T-1"),
        ("1.3", "1.2", "/v1/codes"),
        ("1.2", "1.1", "gather"),
        ("1.1", None, "T-1"),
    ]


def test_span_says_when_it_started_and_how_long_it_took(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()), tracing.span("node", "frame"):
        pass

    [frame] = [line for line in _lines(tmp_path) if line["name"] == "frame"]
    assert (frame["started"], frame["ms"]) == ("2031-03-04T12:00:00+00:00", 1000)


def test_second_attempt_is_added_to_the_same_file_after_a_line_that_was_cut_off(tmp_path: Path) -> None:
    (tmp_path / "traces").mkdir()
    (tmp_path / "traces" / "T-1.jsonl").write_text('{"cut', "utf-8")

    with _tracing().task(tmp_path, "T-1", 2, Register()):
        pass

    [cut, *whole] = (tmp_path / "traces" / "T-1.jsonl").read_text("utf-8").splitlines()
    assert (cut, [json.loads(line)["attempt"] for line in whole]) == ('{"cut', [2, 2])


def test_event_stands_on_its_span(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()), tracing.span("node", "route") as route:
        route.event("route_changed", {"assistant.finding_id": "F-1"})

    [line] = [line for line in _lines(tmp_path) if line["name"] == "route"]
    assert line["events"] == [{"name": "route_changed", "attributes": {"assistant.finding_id": "F-1"}}]


def test_request_started_again_in_the_same_attempt_gives_its_spans_other_ids(tmp_path: Path) -> None:
    for _process in range(2):
        with _tracing().task(tmp_path, "T-1", 1, Register()):
            pass

    assert [line["id"] for line in _lines(tmp_path)] == ["1.1", "1.1", "2.1", "2.1"]


def test_span_with_an_error_kind_has_failed_although_nothing_was_raised(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()), tracing.span("node", "gather") as span:
        span.set({"assistant.error_kind": "timeout"})

    assert [line["failed"] for line in _lines(tmp_path) if line["name"] == "gather"] == [True]


# ---------- what may not be in it ----------
def test_attribute_that_the_kind_does_not_allow_is_dropped_with_a_count(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()), tracing.span("node", "frame") as span:
        span.set({"assistant.node": "frame", "input": "the words of the request"})

    [line] = [line for line in _lines(tmp_path) if line["name"] == "frame"]
    assert (line["attributes"], line["dropped"]) == ({"assistant.node": "frame"}, 1)


def test_private_text_that_is_read_later_in_the_step_is_withheld(tmp_path: Path) -> None:
    register, tracing = Register(), _tracing()
    with tracing.task(tmp_path, "T-1", 1, register), tracing.span("node", "gather") as span:
        span.set({"assistant.finding_id": "Clinic visit"})
        register.add("Clinic visit")

    [line] = [line for line in _lines(tmp_path) if line["name"] == "gather"]
    assert (line["attributes"], line["events"]) == (
        {"assistant.finding_id": "[withheld]"},
        [{"name": "withheld", "attributes": {}}],
    )


def test_text_of_an_exception_is_not_recorded_and_the_exception_goes_on(tmp_path: Path) -> None:
    tracing = _tracing()

    with pytest.raises(ValueError, match="Heron42lake"), tracing.task(tmp_path, "T-1", 1, Register()):
        raise ValueError("the password is Heron42lake")

    last = _lines(tmp_path)[-1]
    assert (last["failed"], "Heron42lake" in str(_lines(tmp_path))) == (True, False)


# ---------- a trace never stops a request ----------
def test_file_that_cannot_be_written_is_counted_and_the_work_goes_on(tmp_path: Path) -> None:
    (tmp_path / "traces").write_text("a file where the folder should be", "utf-8")
    tracing, worked = _tracing(), []

    with tracing.task(tmp_path, "T-1", 1, Register()), tracing.span("node", "frame"):
        worked.append("frame")

    assert (worked, tracing.lost) == (["frame"], 3)


def test_value_that_json_cannot_hold_is_counted_and_the_work_goes_on(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()), tracing.span("node", "frame") as span:
        span.set({"assistant.node": object()})  # type: ignore[dict-item]

    assert tracing.lost == 1


def test_span_outside_a_task_is_kept_nowhere(tmp_path: Path) -> None:
    with _tracing().span("node", "frame") as span:
        span.set({"assistant.node": "frame"})

    assert list(tmp_path.iterdir()) == []


# ---------- the models ----------
class _Said(Shape):
    words: str


CALL = ModelCall(call_id="M2", role="reader.mid", prompt_version="m2-1", input="three hours for Harbour")


class _Model:
    def __init__(self, failure: ModelFailure | None = None) -> None:
        self._failure = failure

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        if self._failure:
            raise self._failure
        said = output.model_validate({"words": "three hours"})
        return ModelReply[OutputT](output=said, model="mid", input_tokens=70, output_tokens=9)


def test_model_call_leaves_its_tokens_and_neither_its_text_nor_its_answer(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()):
        TracedModels(_Model(), tracing).ask(CALL, _Said)

    [line] = [line for line in _lines(tmp_path) if line["kind"] == "model"]
    assert (line["name"], line["attributes"]) == (
        "M2",
        {
            "assistant.call_id": "M2",
            "assistant.role": "reader.mid",
            "assistant.prompt_version": "m2-1",
            "llm.model_name": "mid",
            "llm.token_count.prompt": 70,
            "llm.token_count.completion": 9,
        },
    )


def test_model_call_that_failed_leaves_its_kind_and_still_fails(tmp_path: Path) -> None:
    tracing = _tracing()
    models = TracedModels(_Model(ModelFailure("M2", "timeout")), tracing)

    with tracing.task(tmp_path, "T-1", 1, Register()), pytest.raises(ModelFailure):
        models.ask(CALL, _Said)

    [line] = [line for line in _lines(tmp_path) if line["kind"] == "model"]
    assert (line["failed"], line["attributes"]["assistant.error_kind"]) == (True, "timeout")


# ---------- fallbacks ----------
def test_fallback_leaves_its_call_and_its_rung(tmp_path: Path) -> None:
    tracing = _tracing()
    with tracing.task(tmp_path, "T-1", 1, Register()):
        note_fallback(tracing, "M2", 3)

    line = _lines(tmp_path)[1]
    assert (line["kind"], line["name"], line["attributes"], line["failed"]) == (
        "fallback",
        "M2",
        {"assistant.fallback_id": "M2", "assistant.rung": 3},
        False,
    )
