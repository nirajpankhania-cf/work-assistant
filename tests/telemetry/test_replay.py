"""The spans of a finished run, made again from its trace files (ARCHITECTURE.md §7.2, D-90)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans

from core.gateway.airlock import Register
from core.telemetry.replay import Found, spans_of
from core.telemetry.tracing import Tracing

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)
NOON_NS = int(NOON.timestamp()) * 10**9
SECOND = 10**9


def _line(
    line_id: str, parent: str | None, kind: str = "node", after: int = 0, **more: Any
) -> dict[str, Any]:
    """One line of a trace file. `after`: how many seconds after noon it started."""
    return {
        "id": line_id,
        "parent": parent,
        "attempt": 1,
        "kind": kind,
        "name": f"step {line_id}",
        "started": (NOON + timedelta(seconds=after)).isoformat(),
        "state": "ended",
        "ms": 1000,
        "failed": False,
        "attributes": {},
        "events": [],
        "dropped": 0,
        **more,
    }


def _begun(start: int = 1, after: int = 0) -> dict[str, Any]:
    whole = _line(f"{start}.1", None, "task", after, state="started")
    return {name: value for name, value in whole.items() if name not in ("ms", "failed")}


def _ended(start: int = 1, after: int = 0, **more: Any) -> dict[str, Any]:
    return _line(f"{start}.1", None, "task", after, **{"ms": 9000, **more})


def _found(folder: Path, *lines: dict[str, Any] | str, at_work: bool = False, task_id: str = "T-1") -> Found:
    path = folder / "traces" / f"{task_id}.jsonl"
    path.parent.mkdir(exist_ok=True)
    text = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines)
    path.write_text(f"{text}\n", encoding="utf-8")
    return spans_of(folder, task_id, "run-1", at_work=at_work)


def _parents(found: Found) -> dict[str, str | None]:
    names = {span.context.span_id: span.name for span in found.spans}
    return {span.name: names[span.parent.span_id] if span.parent else None for span in found.spans}


def _status(found: Found) -> dict[str, tuple[str, str | None]]:
    return {span.name: (span.status.status_code.name, span.status.description) for span in found.spans}


def _ids(found: Found) -> list[tuple[int, int]]:
    return [(span.context.trace_id, span.context.span_id) for span in found.spans]


# ---------- a whole trace ----------
def test_spans_of_a_real_trace_keep_who_ran_inside_whom(tmp_path: Path) -> None:
    tracing = Tracing()
    with (
        tracing.task(tmp_path, "T-1", 1, Register()),
        tracing.span("node", "gather"),
        tracing.span("http", "/v1/codes"),
    ):
        pass

    found = spans_of(tmp_path, "T-1", "run-1", at_work=False)

    assert _parents(found) == {"T-1": None, "gather": "T-1", "/v1/codes": "gather"}


def test_span_has_the_time_of_its_line(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _line("1.2", "1.1", after=2, ms=1500), _ended())

    assert (found.spans[0].start_time, found.spans[0].end_time) == (
        NOON_NS + 2 * SECOND,
        NOON_NS + 3 * SECOND + SECOND // 2,
    )


def test_span_says_where_it_comes_from_with_nothing_from_the_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "team=Heron42lake")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "Heron42lake")

    [span] = _found(tmp_path, _begun(), _ended()).spans

    named = {"service.name": "assistant", "openinference.project.name": "assistant"}
    assert dict(span.resource.attributes) == named


def test_span_of_a_model_call_has_the_names_that_phoenix_reads(tmp_path: Path) -> None:
    said = {"llm.model_name": "m-1", "llm.token_count.prompt": 7, "llm.token_count.completion": 2}

    found = _found(tmp_path, _begun(), _line("1.2", "1.1", "model", attributes=said), _ended())

    assert dict(found.spans[0].attributes or {}) == {
        **said,
        "openinference.span.kind": "LLM",
        "session.id": "run-1",
        "assistant.task_id": "T-1",
    }


def test_span_leaves_out_an_attribute_that_its_kind_may_not_hold(tmp_path: Path) -> None:
    planted = {"assistant.node": "route", "input.value": "their words"}
    event = {"name": "route_changed", "attributes": {"assistant.finding_id": "F-1", "input.value": "more"}}

    found = _found(tmp_path, _begun(), _line("1.2", "1.1", attributes=planted, events=[event]), _ended())

    [step, _] = found.spans
    assert (step.attributes or {}).get("assistant.node") == "route"
    assert "input.value" not in (step.attributes or {})
    assert [(e.name, dict(e.attributes or {})) for e in step.events] == [
        ("route_changed", {"assistant.finding_id": "F-1"})
    ]


def test_span_that_failed_says_with_what(tmp_path: Path) -> None:
    refused = {"assistant.error_kind": "timeout"}

    found = _found(tmp_path, _begun(), _line("1.2", "1.1", failed=True, attributes=refused), _ended())

    assert _status(found) == {"step 1.2": ("ERROR", "timeout"), "step 1.1": ("OK", None)}


# ---------- its identity ----------
def test_second_replay_gives_every_span_the_same_ids(tmp_path: Path) -> None:
    lines = [_begun(), _line("1.2", "1.1"), _ended()]

    first, second = _found(tmp_path, *lines), _found(tmp_path, *lines)

    assert _ids(first) == _ids(second)
    assert len({span for _, span in _ids(first)}) == 2


def test_request_that_started_again_has_a_trace_for_each_start(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _ended(), _begun(2, after=60), _ended(2, after=60))

    assert len({trace for trace, _ in _ids(found)}) == 2


def test_two_requests_that_started_together_share_no_ids(tmp_path: Path) -> None:
    first = _found(tmp_path, _begun(), _ended())
    second = _found(tmp_path, _begun(), _ended(), task_id="T-2")

    assert set(_ids(first)) & set(_ids(second)) == set()


def test_same_request_in_another_run_has_other_ids(tmp_path: Path) -> None:
    first = _found(tmp_path, _begun(), _ended())
    second = _found(tmp_path, _begun(after=60), _ended(after=60))

    assert set(_ids(first)) & set(_ids(second)) == set()


# ---------- a file that is damaged ----------
WRONG: dict[str, str | dict[str, Any]] = {
    "half a line": '{"id": "1.3", "parent": "1.1", "att',
    "not an object": "[1, 2]",
    "text that is no JSON": "\x00\x00",
    "no id": {name: value for name, value in _line("1.3", "1.1").items() if name != "id"},
    "an id that is no span's": _line("one", "1.1"),
    "a kind that nobody writes": _line("1.3", "1.1", "thought"),
    "an event that nobody writes": _line("1.3", "1.1", events=[{"name": "said", "attributes": {}}]),
    "a start that is no time": _line("1.3", "1.1", started="noon"),
    "a start with no time zone": _line("1.3", "1.1", started="2031-03-04T12:00:00"),
    "a start before there were clocks": _line("1.3", "1.1", started="0001-01-01T00:00:00+00:00"),
    "a start after the last one": _line("1.3", "1.1", started="9999-12-31T23:59:59+00:00"),
    "less than no time": _line("1.3", "1.1", ms=-1),
    "more time than there is": _line("1.3", "1.1", ms=10**18),
    "an attribute that is a record": _line("1.3", "1.1", attributes={"assistant.node": {"a": 1}}),
    "a field that nobody writes": _line("1.3", "1.1", said="more"),
    "a step with no parent": _line("1.3", None),
    "a step that only started": _line("1.3", "1.1", state="started"),
    "a span that is there already": _line("1.2", "1.1"),
    "another span with an ID that is there already": _line("1.2", "1.1", after=3),
}


@pytest.mark.parametrize("wrong", WRONG.values(), ids=WRONG)
def test_line_that_cannot_be_read_is_skipped_and_counted(tmp_path: Path, wrong: str | dict[str, Any]) -> None:
    found = _found(tmp_path, _begun(), _line("1.2", "1.1"), wrong, _ended())

    assert (sorted(_parents(found)), found.skipped) == (["step 1.1", "step 1.2"], 1)


def test_request_line_that_is_there_twice_is_one_request(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _begun(), _ended())

    assert (_status(found), len(found.spans), found.skipped) == ({"step 1.1": ("OK", None)}, 1, 1)


def test_trace_that_is_there_twice_gives_every_span_once(tmp_path: Path) -> None:
    lines = [_begun(), _ended(), _begun(2, after=60), _line("2.2", "2.1", after=61), _ended(2, after=60)]

    found = _found(tmp_path, *lines, *lines)

    assert (len(_ids(found)), len(set(_ids(found))), found.skipped) == (3, 3, 5)


def test_number_that_no_span_can_hold_does_not_stop_the_others(tmp_path: Path) -> None:
    big = _line("1.2", "1.1", attributes={"assistant.node": 2**70})

    encoded = encode_spans(_found(tmp_path, _begun(), big, _ended()).spans)

    assert len(encoded.resource_spans[0].scope_spans[0].spans) == 2


def test_span_whose_parent_line_is_lost_goes_under_the_request(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _line("1.3", "1.2", "http"), '{"id": "1.2", "par', _ended())

    assert _parents(found) == {"step 1.3": "step 1.1", "step 1.1": None}


def test_request_whose_first_line_is_lost_is_whole(tmp_path: Path) -> None:
    found = _found(tmp_path, _line("1.2", "1.1"), _ended())

    assert _parents(found) == {"step 1.2": "step 1.1", "step 1.1": None}


def test_request_whose_own_lines_are_both_lost_gives_no_span(tmp_path: Path) -> None:
    found = _found(tmp_path, _line("1.2", "1.1"), _begun(2), _ended(2))

    assert (sorted(_parents(found)), found.no_request) == (["step 2.1"], 1)


# ---------- a request that did not end ----------
def test_request_that_was_killed_ends_with_its_last_step_as_killed(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _line("1.2", "1.1", after=2), _line("1.3", "1.1", after=5))

    [request] = [span for span in found.spans if span.parent is None]
    assert (request.start_time, request.end_time) == (NOON_NS, NOON_NS + 6 * SECOND)
    assert _status(found) == {
        "step 1.1": ("ERROR", "killed: it has no last line"),
        "step 1.2": ("OK", None),
        "step 1.3": ("OK", None),
    }


def test_request_that_was_killed_before_its_first_step_has_no_length(tmp_path: Path) -> None:
    [request] = _found(tmp_path, _begun()).spans

    assert (request.start_time, request.end_time) == (NOON_NS, NOON_NS)


def test_request_that_is_being_worked_is_held_back_and_counted(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _line("1.2", "1.1"), at_work=True)

    assert (found.spans, found.running) == ((), 1)


def test_start_before_the_one_that_is_being_worked_was_killed(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _begun(2, after=60), at_work=True)

    assert (sorted(_parents(found)), found.running) == (["step 1.1"], 1)


def test_ended_request_of_a_run_at_work_is_given(tmp_path: Path) -> None:
    found = _found(tmp_path, _begun(), _ended(), at_work=True)

    assert (sorted(_parents(found)), found.running) == (["step 1.1"], 0)


def test_line_that_comes_after_the_next_start_goes_to_its_own_start(tmp_path: Path) -> None:
    # A run that lost its lease may still write the last line of its request.
    found = _found(tmp_path, _begun(), _begun(2, after=60), _ended(), _ended(2, after=60))

    assert (len(found.spans), _status(found)) == (2, {"step 1.1": ("OK", None), "step 2.1": ("OK", None)})


def test_two_starts_with_one_number_stay_apart(tmp_path: Path) -> None:
    # The first line of the first start could not be written, so the next process counted from one again.
    found = _found(tmp_path, _line("1.2", "1.1"), _begun(after=60), _line("1.2", "1.1", after=61), _ended())

    assert (sorted(_parents(found)), found.skipped, found.no_request) == (["step 1.1", "step 1.2"], 0, 1)
