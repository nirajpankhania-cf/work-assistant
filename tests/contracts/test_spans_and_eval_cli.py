"""The span allowlist and the eval runner's command line."""

from pathlib import Path
from typing import get_args

import pytest

from core.telemetry.spans import ALLOWED, EventName, SpanKind
from evals.run import parser


def test_every_kind_of_span_has_an_allowlist() -> None:
    assert set(ALLOWED) == set(get_args(SpanKind))


def test_no_span_may_hold_reader_input_or_exception_text() -> None:
    names = {name for allowed in ALLOWED.values() for name in allowed}

    assert not [n for n in names if any(part in n for part in ("input.value", "exception", "utterance"))]


def test_unknown_field_and_hash_mismatch_have_a_trace_event() -> None:
    assert {"unknown_field", "hash_mismatch"} <= set(get_args(EventName))


def test_unknown_field_warning_may_name_the_record_and_the_field() -> None:
    assert {"assistant.record_type", "assistant.field"} <= ALLOWED["http"]


def test_eval_run_with_only_a_world_uses_a_dated_folder_under_runs() -> None:
    options = parser().parse_args(["--world", "dev"])

    assert (options.world, options.out, options.repeat, options.task) == ("dev", Path("runs"), 1, None)


def test_eval_run_of_an_unknown_world_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        parser().parse_args(["--world", "prod"])
