"""The policies in the reference scope (§2.4, §3.2, D-42): one node each, with a status read by code.

The reader is scripted. The store is real, on a file in the test's own temporary folder.
"""

from datetime import date
from pathlib import Path
from typing import get_args

import pytest

from core.graph.build import (
    GraphBuilder,
    PolicyStatus,
    ReadFailed,
    RecordRefused,
    Reference,
    policy_headers,
)
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.service import ServiceFailure, ServiceRead, ServiceReader
from core.report.outcome import IN_FORCE
from tests.graph import service as s


def _builder(store: SqliteGraphStore, reader: ServiceReader | None = None) -> GraphBuilder:
    return GraphBuilder(reader or s.ScriptedReader(s.REPLIES), store, s.TASK_ID, s.EMPLOYEE_ID)


# ---------- the nodes ----------


def test_load_reference_stores_one_policy_node_per_served_policy_with_its_text_as_raw(
    store: SqliteGraphStore, graph_path: Path
) -> None:
    _builder(store).load_reference()

    nodes, _ = s.rows(graph_path)
    assert {node_id: raw for scope, node_id, kind, _, raw in nodes if (scope, kind) == ("ref", "Policy")} == (
        s.POLICIES
    )


POLICY_READS = {
    "the list": s.read("/v1/policies"),
    "one policy's text": s.read("/v1/policies/{id}", "POL-TIME-1"),
}


@pytest.mark.parametrize("failing", POLICY_READS.values(), ids=list(POLICY_READS))
def test_load_reference_with_a_policy_read_that_fails_returns_its_route_and_leaves_the_graph_as_it_was(
    store: SqliteGraphStore, graph_path: Path, failing: ServiceRead
) -> None:
    replies = s.REPLIES | {failing: ServiceFailure("not_found")}

    result = _builder(store, s.ScriptedReader(replies)).load_reference()

    assert result == ReadFailed(route=failing.route, kind="not_found")
    assert s.rows(graph_path) == ([], [])


def test_load_reference_given_another_policy_than_the_one_asked_for_raises_record_refused(
    store: SqliteGraphStore,
) -> None:
    other = {"policy_id": "POL-TIME-2", "text": s.TIME_POLICY}
    replies = s.REPLIES | {s.read("/v1/policies/{id}", "POL-TIME-1"): other}

    with pytest.raises(RecordRefused) as refused:
        _builder(store, s.ScriptedReader(replies)).load_reference()

    assert refused.value.route == "/v1/policies/{id}"


@pytest.mark.parametrize(
    "row", [{"title": "A procedure"}, "POL-TIME-1", None], ids=["no ID", "a bare ID", "null"]
)
def test_load_reference_given_a_policy_list_row_that_is_no_policy_raises_record_refused(
    store: SqliteGraphStore, row: object
) -> None:
    replies = s.REPLIES | {s.read("/v1/policies"): {"policies": [row]}}

    with pytest.raises(RecordRefused) as refused:
        _builder(store, s.ScriptedReader(replies)).load_reference()

    assert refused.value.route == "/v1/policies"


def test_load_reference_given_a_reader_for_policies_reads_the_policies_through_it_and_nothing_else(
    store: SqliteGraphStore,
) -> None:
    # The gateway lets one agent read the policy routes and another the rest (§2.3).
    policies = s.policy_replies(s.POLICIES)
    rest = s.ScriptedReader({call: reply for call, reply in s.REPLIES.items() if call not in policies})
    for_policies = s.ScriptedReader(policies)
    builder = GraphBuilder(rest, store, s.TASK_ID, s.EMPLOYEE_ID, policy_reader=for_policies)

    builder.load_reference()

    assert {call.route for call in for_policies.calls} == {"/v1/policies", "/v1/policies/{id}"}


# ---------- the status, read from the header ----------


def _status(store: SqliteGraphStore, policy_id: str) -> object:
    return store.task(s.OTHER_TASK_ID, s.EMPLOYEE_ID).node(policy_id).props.get("status")


def test_load_reference_given_a_header_with_an_effective_date_and_nothing_replacing_it_marks_it_in_force(
    store: SqliteGraphStore,
) -> None:
    _builder(store).load_reference()

    assert _status(store, "POL-CONSENT-2") == "in_force"


def test_load_reference_given_a_policy_that_a_served_policy_says_it_replaces_marks_it_superseded(
    store: SqliteGraphStore,
) -> None:
    # The old policy's own header says nothing, so only the newer policy's "Replaces" line can tell.
    old = "# POL-TIME-1 Timesheets\nEffective 2024-01-01.\n\nMeetings were copied into the timesheet."
    replies = s.REPLIES | s.policy_replies(s.POLICIES | {"POL-TIME-1": old})

    _builder(store, s.ScriptedReader(replies)).load_reference()

    assert _status(store, "POL-TIME-1") == "superseded"


def test_load_reference_given_a_header_that_says_superseded_marks_it_superseded(
    store: SqliteGraphStore,
) -> None:
    # No served policy names this one, so only its own header can tell.
    replies = s.REPLIES | s.policy_replies({"POL-TIME-1": s.OLD_TIME_POLICY})

    _builder(store, s.ScriptedReader(replies)).load_reference()

    assert _status(store, "POL-TIME-1") == "superseded"


def test_load_reference_given_a_header_that_says_out_of_scope_marks_it_out_of_scope(
    store: SqliteGraphStore,
) -> None:
    _builder(store).load_reference()

    assert _status(store, "POL-EXPENSE-2") == "out_of_scope"


UNREADABLE = {
    "no line under the title": "# POL-NEW-1 A new procedure\n\n1. The first clause.",
    "no effective date": "# POL-NEW-1 A new procedure\nApplies to every request.\n\n1. The first clause.",
    "a date that is no date": "# POL-NEW-1 A new procedure\nEffective next quarter.\n\n1. The first clause.",
    "a sentence the code does not know": (
        "# POL-NEW-1 A new procedure\nEffective 2026-01-01. Suspended until further notice.\n\n1. A clause."
    ),
}


@pytest.mark.parametrize("text", UNREADABLE.values(), ids=list(UNREADABLE))
def test_load_reference_given_a_header_the_code_cannot_read_marks_it_unknown(
    store: SqliteGraphStore, text: str
) -> None:
    replies = s.REPLIES | s.policy_replies({"POL-NEW-1": text})

    _builder(store, s.ScriptedReader(replies)).load_reference()

    assert _status(store, "POL-NEW-1") == "unknown"


def test_load_reference_given_a_header_the_code_cannot_read_names_the_policy_in_its_result(
    store: SqliteGraphStore,
) -> None:
    unreadable = "# POL-NEW-1 A new procedure\n\n1. The first clause."
    replies = s.REPLIES | s.policy_replies(s.POLICIES | {"POL-NEW-1": unreadable})

    reference = _builder(store, s.ScriptedReader(replies)).load_reference()

    assert isinstance(reference, Reference)
    assert reference.unread_policies == ("POL-NEW-1",)


# ---------- rewording: a wrong "in force" is the failure to hunt for ----------

_TITLE = "# POL-NEW-1 A new procedure"
NOT_IN_FORCE = {
    "applies with a limit": (f"{_TITLE}\nEffective 2026-01-01. Applies to finance staff only.", "unknown"),
    "applies to nothing": (f"{_TITLE}\nEffective 2026-01-01. Applies to no request in the pilot.", "unknown"),
    "applies until a day": (
        f"{_TITLE}\nEffective 2026-01-01. Applies to requests until 2026-06-30.",
        "unknown",
    ),
    "outside the pilot": (f"{_TITLE}\nEffective 2026-01-01. Applies to staff outside the pilot.", "unknown"),
    "an end date": (f"{_TITLE}\nEffective 2024-01-01 until 2025-12-31.", "unknown"),
    "a draft in the title": (f"{_TITLE} (draft)\nEffective 2026-01-01.", "unknown"),
    "no longer in force": (f"{_TITLE}\nNo longer in force since 2026-01-01; see POL-TIME-2.", "superseded"),
    "archived after the date": (f"{_TITLE}\nEffective 2024-01-01. Archived.", "superseded"),
    "withdrawn mid sentence": (
        f"{_TITLE}\nEffective 2024-01-01. This procedure was withdrawn.",
        "superseded",
    ),
    "replaced by": (f"{_TITLE}\nEffective 2024-01-01. Replaced by POL-TIME-2.", "superseded"),
    "out of scope mid sentence": (
        f"{_TITLE}\nEffective 2026-01-01. This is out of scope here.",
        "out_of_scope",
    ),
    "superseded in the title, no brackets": (f"{_TITLE} - SUPERSEDED\nEffective 2024-01-01.", "superseded"),
    "superseded in square brackets": (f"{_TITLE} [superseded]\nEffective 2024-01-01.", "superseded"),
    "deprecated in the title": (f"{_TITLE} (deprecated)\nEffective 2024-01-01.", "superseded"),
    "legacy in the title": (f"{_TITLE} (legacy)\nEffective 2024-01-01.", "superseded"),
    "a draft in the title, no brackets": ("# POL-NEW-1 DRAFT procedure\nEffective 2026-01-01.", "unknown"),
    "a proposal in the title": (f"{_TITLE} (proposal)\nEffective 2026-01-01.", "unknown"),
    "applies before a day": (
        f"{_TITLE}\nEffective 2024-01-01. Applies to requests before 2025-12-31.",
        "unknown",
    ),
    "applies from a day": (
        f"{_TITLE}\nEffective 2026-01-01. Applies to requests from 2027-04-01.",
        "unknown",
    ),
    "applies once approved": (
        f"{_TITLE}\nEffective 2026-01-01. Applies to requests once approved.",
        "unknown",
    ),
    "applies to nobody yet": (f"{_TITLE}\nEffective 2026-01-01. Applies to nobody yet.", "unknown"),
    "replaces with a condition": (
        f"{_TITLE}\nEffective 2026-01-01. Replaces POL-TIME-1 if approved.",
        "unknown",
    ),
}


@pytest.mark.parametrize(("text", "expected"), NOT_IN_FORCE.values(), ids=list(NOT_IN_FORCE))
def test_policy_headers_given_a_header_that_limits_ends_or_negates_never_reads_it_as_in_force(
    text: str, expected: str
) -> None:
    assert policy_headers(s.POLICIES | {"POL-NEW-1": text})["POL-NEW-1"].status == expected


STILL_IN_FORCE = {
    "a day, a month name and a year": "Effective 1 January 2026.",
    "a month name, a day and a year": "Effective January 1, 2026.",
    "effective from": "Effective from 2026-01-01.",
    "in force from": "In force from 2026-01-01.",
    "a short month name": "Effective Jan 1, 2026.",
    "an ordinal day": "Effective 1st January 2026.",
    "lower case": "effective 2026-01-01. applies to every request.",
    "supersedes a policy that is not served": "Effective 2026-01-01. Supersedes POL-GONE-1.",
    "wrapped over two lines": "Effective 2026-01-01.\nApplies to every request the assistant handles.",
}


@pytest.mark.parametrize("line", STILL_IN_FORCE.values(), ids=list(STILL_IN_FORCE))
def test_policy_headers_given_a_plausible_rewording_of_an_in_force_header_still_reads_it_in_force(
    line: str,
) -> None:
    text = f"{_TITLE}\n{line}\n\n1. The first clause."

    assert policy_headers({"POL-NEW-1": text})["POL-NEW-1"].status == "in_force"


def test_policy_headers_given_supersedes_in_place_of_replaces_marks_the_named_policy_superseded() -> None:
    old = "# POL-TIME-1 Timesheets\nEffective 2024-01-01."
    new = "# POL-TIME-2 Timesheets\nEffective 2026-01-01. Supersedes POL-TIME-1."

    assert policy_headers({"POL-TIME-1": old, "POL-TIME-2": new})["POL-TIME-1"].status == "superseded"


_OLD = "# POL-TIME-1 Timesheets\nEffective 2024-01-01."


def test_policy_headers_given_a_policy_replaced_by_one_with_an_unreadable_header_marks_both_unknown() -> None:
    # Whether the old one still holds cannot be told, so it is not in force, and the doctor is shown both.
    new = "# POL-TIME-2 Timesheets\nEffective next quarter. Replaces POL-TIME-1."

    headers = policy_headers({"POL-TIME-1": _OLD, "POL-TIME-2": new})

    assert (headers["POL-TIME-1"].status, headers["POL-TIME-2"].status) == ("unknown", "unknown")


NOT_A_SUCCESSOR = {
    "withdrawn": "# POL-TIME-2 Timesheets (withdrawn)\nReplaces POL-TIME-1.",
    "out of scope": "# POL-TIME-2 Timesheets\nEffective 2026-01-01. Replaces POL-TIME-1. Out of scope.",
}


@pytest.mark.parametrize("new", NOT_A_SUCCESSOR.values(), ids=list(NOT_A_SUCCESSOR))
def test_policy_headers_given_a_policy_named_by_one_that_is_itself_not_in_force_leaves_it_in_force(
    new: str,
) -> None:
    assert policy_headers({"POL-TIME-1": _OLD, "POL-TIME-2": new})["POL-TIME-1"].status == "in_force"


def test_policy_headers_given_a_day_before_a_successor_takes_effect_keeps_the_current_policy_in_force() -> (
    None
):
    new = "# POL-TIME-2 Timesheets\nEffective 2027-01-01. Replaces POL-TIME-1."

    headers = policy_headers({"POL-TIME-1": _OLD, "POL-TIME-2": new}, on=date(2026, 12, 30))

    assert (headers["POL-TIME-1"].status, headers["POL-TIME-2"].status) == ("in_force", "not_yet_in_force")


def test_policy_headers_given_the_day_a_policy_takes_effect_reads_it_in_force() -> None:
    new = "# POL-TIME-2 Timesheets\nEffective 2027-01-01."

    assert policy_headers({"POL-TIME-2": new}, on=date(2027, 1, 1))["POL-TIME-2"].status == "in_force"


def test_load_reference_given_a_day_marks_a_policy_that_takes_effect_later_not_yet_in_force(
    store: SqliteGraphStore,
) -> None:
    later = "# POL-NEW-1 A new procedure\nEffective 2027-01-01.\n\n1. The first clause."
    replies = s.REPLIES | s.policy_replies({"POL-NEW-1": later})

    _builder(store, s.ScriptedReader(replies)).load_reference(on=date(2026, 12, 30))

    assert _status(store, "POL-NEW-1") == "not_yet_in_force"


def test_in_force_is_the_word_the_reporter_lists_a_policy_by() -> None:
    # The Reporter lists a cited policy only when its status is this word (§6.1, D-41).
    assert IN_FORCE in get_args(PolicyStatus)
