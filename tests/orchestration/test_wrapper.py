"""The node wrapper (ARCHITECTURE.md §4.1 rule 3): no exception leaves a node, and no update that does not
fit TaskState is returned. The checkpoint file is the judge of what the framework was given."""

from pathlib import Path

import pytest

from core.contracts import ContractError
from core.ports.model import ModelFailure
from core.ports.service import ServiceFailure
from tests.orchestration.graphs import Script, every_table, run

SECRET = "hunter2-planted-in-an-exception"


# ---------- an exception in a node body ----------
def test_node_body_that_raises_becomes_a_node_error_in_the_state(tmp_path: Path) -> None:
    script = Script(gather=[RuntimeError(SECRET)])

    ended = run(script, tmp_path / "checkpoints.sqlite")

    assert (ended.error_node, ended.error_kind) == ("gather", "bug")


def test_node_body_that_raises_leaves_its_message_in_no_table_of_the_checkpoint_file(tmp_path: Path) -> None:
    script = Script(gather=[RuntimeError(SECRET)])

    run(script, tmp_path / "checkpoints.sqlite")

    assert SECRET.encode() not in every_table(tmp_path / "checkpoints.sqlite")


@pytest.mark.parametrize(
    ("raised", "kind"),
    [
        (ServiceFailure("unavailable"), "dependency_down"),
        (ServiceFailure("timeout"), "timeout"),
        (ServiceFailure("refused"), "refused"),
        (ServiceFailure("bad_shape"), "bad_shape"),
        (ServiceFailure("not_found"), "bug"),
        (ContractError(SECRET), "bad_shape"),
        (ModelFailure("M5", "timeout"), "timeout"),
        (ModelFailure("M5", "bad_schema"), "bug"),
    ],
    ids=["unavailable", "timeout", "refused", "bad_shape", "not_found", "contract", "model", "model_shape"],
)
def test_node_body_that_raises_a_named_failure_gives_its_kind(
    tmp_path: Path, raised: Exception, kind: str
) -> None:
    script = Script(gather=[raised])

    ended = run(script, tmp_path / "checkpoints.sqlite")

    assert (ended.error_node, ended.error_kind) == ("gather", kind)


# ---------- an update that does not fit TaskState ----------
def test_update_that_does_not_fit_the_state_becomes_a_node_error_naming_the_field(tmp_path: Path) -> None:
    script = Script(gather=[{"frame_id": SECRET + " with spaces"}])

    ended = run(script, tmp_path / "checkpoints.sqlite")

    assert (ended.error_node, ended.error_kind, ended.error_field) == ("gather", "bad_shape", "frame_id")


def test_update_that_does_not_fit_the_state_never_reaches_the_checkpoint_file(tmp_path: Path) -> None:
    script = Script(gather=[{"frame_id": SECRET + " with spaces"}])

    run(script, tmp_path / "checkpoints.sqlite")

    assert SECRET.encode() not in every_table(tmp_path / "checkpoints.sqlite")


def test_update_with_a_key_the_state_does_not_have_is_refused_and_the_key_is_not_kept(tmp_path: Path) -> None:
    script = Script(gather=[{SECRET: "value"}])

    ended = run(script, tmp_path / "checkpoints.sqlite")

    kept = SECRET.encode() in every_table(tmp_path / "checkpoints.sqlite")
    assert (ended.error_kind, ended.error_field, kept) == ("bad_shape", None, False)
