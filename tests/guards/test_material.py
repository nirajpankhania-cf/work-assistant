from collections.abc import Callable
from functools import partial
from typing import Any, get_args

import pytest

from core.guards.material import MaterialRefused, Rule, material, material_hash
from tests.guards.drafts import (
    COUNT,
    DRAFTS,
    INPUT_CLASSES,
    ODD_COUNT,
    WORKFLOWS,
    Generated,
    generated_drafts,
)
from tests.guards.parity import SERVICE_MESSAGE, Case, mismatches, service_verdict
from tests.guards.service import LABELS, runtime

WRITES = {task_id: label["expected_write"] for task_id, label in LABELS.items() if label["expected_write"]}
GENERATED = {make: generated_drafts(make, COUNT) for make in WORKFLOWS} | {
    "odd": generated_drafts("odd", ODD_COUNT)
}
MARKER = "MARKER-7d1e-private"
TEXT_FIELDS = [
    ("timesheet", "employee_id"),
    ("timesheet", "week_start"),
    ("travel", "employee_id"),
    ("travel", "option_id"),
    ("travel", "charge_code"),
    ("it", "employee_id"),
    ("it", "ticket_type"),
    ("it", "resource_id"),
    ("it", "access_level"),
    ("it", "queue"),
]
OR_EMPTY_FIELDS = [("travel", "request_id"), ("it", "existing_ticket")]
MONDAY_C2 = {"day": "2031-03-03", "code": "C-2", "minutes": 60}
MONDAY_C1 = {"day": "2031-03-03", "code": "C-1", "minutes": 30}
TUESDAY_C1 = {"day": "2031-03-04", "code": "C-1", "minutes": 45}


def _service_hash(draft: Any) -> str:
    found: str = runtime.digest(runtime.material(draft))
    return found


def _cases(drafts: list[Generated]) -> list[Case]:
    return [(partial(material, g.draft), partial(runtime.material, g.draft)) for g in drafts]


def _verdict_counts(drafts: list[Generated]) -> tuple[int, int]:
    verdicts = [service_verdict(partial(runtime.material, g.draft))[0] for g in drafts]
    return verdicts.count("accepted"), verdicts.count("refused")


@pytest.mark.parametrize("task_id", WRITES)
def test_material_hash_of_labelled_draft_equals_the_service_hash(task_id: str) -> None:
    draft = WRITES[task_id]["material"]

    assert material_hash(material(draft)) == _service_hash(draft)


@pytest.mark.parametrize("make", GENERATED)
def test_material_of_generated_draft_equals_the_service_material_hash_or_refusal(make: str) -> None:
    found = mismatches(_cases(GENERATED[make]))

    assert (len(found), found[:3]) == (0, [])


def test_generated_drafts_reach_every_input_class() -> None:
    seen = {name for drafts in GENERATED.values() for g in drafts for name in g.classes}

    assert INPUT_CLASSES - seen == set()


def test_generated_drafts_reach_each_path_the_service_has() -> None:
    # The service refuses an IT draft only for its workflow, so IT drafts that name it are all accepted.
    counts = {make: _verdict_counts(drafts) for make, drafts in GENERATED.items()}
    print(f"\nservice verdicts per kind of generated draft: {counts}")

    assert {make: (a >= COUNT // 10, r >= COUNT // 10) for make, (a, r) in counts.items()} == {
        "timesheet": (True, True),
        "travel": (True, True),
        "it": (True, False),
        "odd": (False, True),
    }


@pytest.mark.parametrize("draft", [None, [], "draft", 3, True], ids=repr)
def test_material_of_a_draft_that_is_not_an_object_is_refused_as_not_an_object(draft: Any) -> None:
    with pytest.raises(MaterialRefused) as refused:
        material(draft)

    assert refused.value.rule == "not_an_object"


@pytest.mark.parametrize(
    "draft",
    [{}, {"workflow": "Timesheet"}, {"workflow": "expenses"}, {"workflow": None}, {"workflow": ["it"]}],
    ids=repr,
)
def test_material_of_a_draft_with_an_unknown_workflow_is_refused_as_unknown_workflow(draft: Any) -> None:
    with pytest.raises(MaterialRefused) as refused:
        material(draft)

    assert refused.value.rule == "unknown_workflow"


@pytest.mark.parametrize("estimate", [True, False, 700.0, "700", None, [700]], ids=repr)
def test_material_of_a_travel_draft_whose_estimate_is_not_an_integer_is_refused_as_estimate_not_an_integer(
    estimate: Any,
) -> None:
    with pytest.raises(MaterialRefused) as refused:
        material({**DRAFTS["travel"], "estimate_usd": estimate})

    assert refused.value.rule == "estimate_not_an_integer"


def test_material_of_a_travel_draft_with_no_estimate_is_refused_as_estimate_not_an_integer() -> None:
    with pytest.raises(MaterialRefused) as refused:
        material(_without("travel", "estimate_usd"))

    assert refused.value.rule == "estimate_not_an_integer"


@pytest.mark.parametrize("workflow", DRAFTS)
def test_material_of_a_draft_with_an_extra_field_keeps_only_the_confirmed_fields(workflow: str) -> None:
    draft = {**DRAFTS[workflow], "note": "not confirmed"}

    assert material(draft) == DRAFTS[workflow]


def _without(workflow: str, name: str) -> dict[str, Any]:
    return {key: value for key, value in DRAFTS[workflow].items() if key != name}


@pytest.mark.parametrize(("workflow", "name"), TEXT_FIELDS + OR_EMPTY_FIELDS, ids=str)
def test_material_of_a_draft_missing_a_text_field_hashes_it_as_empty(workflow: str, name: str) -> None:
    assert material(_without(workflow, name))[name] == ""


@pytest.mark.parametrize(("workflow", "name"), TEXT_FIELDS, ids=str)
@pytest.mark.parametrize(
    ("value", "text"),
    [(None, "None"), (7, "7"), (1.5, "1.5"), (True, "True"), ([1], "[1]"), ({"k": 1}, "{'k': 1}")],
    ids=repr,
)
def test_material_of_a_text_field_holding_another_type_hashes_its_python_text(
    workflow: str, name: str, value: Any, text: str
) -> None:
    assert material({**DRAFTS[workflow], name: value})[name] == text


@pytest.mark.parametrize(("workflow", "name"), OR_EMPTY_FIELDS, ids=str)
@pytest.mark.parametrize("value", [None, 0, False, [], {}], ids=repr)
def test_material_of_a_record_reference_holding_a_falsy_value_hashes_it_as_empty(
    workflow: str, name: str, value: Any
) -> None:
    assert material({**DRAFTS[workflow], name: value})[name] == ""


def test_material_hash_of_a_material_holding_a_lone_surrogate_is_refused_as_not_utf8() -> None:
    found = material({**DRAFTS["it"], "queue": "Q-\ud800"})

    with pytest.raises(MaterialRefused) as refused:
        material_hash(found)

    assert refused.value.rule == "not_utf8"


@pytest.mark.parametrize(
    ("value", "flag"),
    [(None, False), (0, False), ("", False), ([], False), (1, True), ("no", True), ([0], True)],
    ids=repr,
)
def test_material_of_a_travel_exception_holding_another_type_hashes_its_truth(value: Any, flag: bool) -> None:
    assert material({**DRAFTS["travel"], "exception": value})["exception"] is flag


def test_material_of_a_travel_draft_with_no_exception_hashes_it_as_false() -> None:
    assert material(_without("travel", "exception"))["exception"] is False


def _timesheet(*entries: Any) -> dict[str, Any]:
    return {**DRAFTS["timesheet"], "entries": list(entries)}


def _hash(draft: Any) -> str:
    return material_hash(material(draft))


def test_material_hash_of_timesheets_differing_only_in_entry_order_is_the_same() -> None:
    assert _hash(_timesheet(TUESDAY_C1, MONDAY_C2, MONDAY_C1)) == _hash(
        _timesheet(MONDAY_C1, MONDAY_C2, TUESDAY_C1)
    )


def test_material_hash_of_a_timesheet_with_an_entry_split_in_two_equals_the_whole_entry() -> None:
    halves = ({**MONDAY_C2, "minutes": 20}, {**MONDAY_C2, "minutes": 40})

    assert _hash(_timesheet(*halves, TUESDAY_C1)) == _hash(_timesheet(MONDAY_C2, TUESDAY_C1))


def test_material_hash_of_a_timesheet_with_a_zero_minute_entry_equals_one_without_it() -> None:
    assert _hash(_timesheet(MONDAY_C2, {**TUESDAY_C1, "minutes": 0})) == _hash(_timesheet(MONDAY_C2))


@pytest.mark.parametrize("entries", [None, {}, "entries", 3, True], ids=repr)
def test_material_of_a_timesheet_whose_entries_are_not_a_list_is_refused_as_entries_not_a_list(
    entries: Any,
) -> None:
    with pytest.raises(MaterialRefused) as refused:
        material({**DRAFTS["timesheet"], "entries": entries})

    assert refused.value.rule == "entries_not_a_list"


def test_material_of_a_timesheet_with_no_entries_is_refused_as_entries_not_a_list() -> None:
    with pytest.raises(MaterialRefused) as refused:
        material(_without("timesheet", "entries"))

    assert refused.value.rule == "entries_not_a_list"


@pytest.mark.parametrize(
    "entry",
    [
        "an entry",
        ["2031-03-03", "C-1", 60],
        {"code": "C-1", "minutes": 60},
        {"day": "2031-03-03", "minutes": 60},
        {"day": "2031-03-03", "code": "C-1"},
        {"day": 20310303, "code": "C-1", "minutes": 60},
        {"day": "2031-03-03", "code": None, "minutes": 60},
        {"day": "2031-03-03", "code": "C-1", "minutes": True},
        {"day": "2031-03-03", "code": "C-1", "minutes": 60.0},
        {"day": "2031-03-03", "code": "C-1", "minutes": "60"},
        {"day": "2031-03-03", "code": "C-1", "minutes": -1},
    ],
    ids=repr,
)
def test_material_of_a_timesheet_with_an_entry_that_breaks_the_entry_rule_is_refused_as_bad_entry(
    entry: Any,
) -> None:
    with pytest.raises(MaterialRefused) as refused:
        material(_timesheet(MONDAY_C2, entry))

    assert refused.value.rule == "bad_entry"


REFUSALS_WITH_MARKER: dict[str, Callable[[], object]] = {
    "material": lambda: material({**DRAFTS["travel"], "employee_id": MARKER, "estimate_usd": MARKER}),
    "entry": lambda: material(_timesheet({"day": MARKER, "code": MARKER, "minutes": MARKER})),
    "hash": lambda: material_hash(material({**DRAFTS["it"], "queue": MARKER + "\ud800"})),
}


def _refusal(make: str) -> MaterialRefused:
    with pytest.raises(MaterialRefused) as refused:
        REFUSALS_WITH_MARKER[make]()
    return refused.value


@pytest.mark.parametrize("make", REFUSALS_WITH_MARKER)
def test_material_refused_text_holds_no_value_from_the_draft(make: str) -> None:
    refused = _refusal(make)

    assert MARKER not in f"{refused!s} {refused!r} {refused.args!r}"


@pytest.mark.parametrize("make", REFUSALS_WITH_MARKER)
def test_material_refused_carries_no_other_error_as_cause_or_context(make: str) -> None:
    refused = _refusal(make)

    assert (refused.__cause__, refused.__context__) == (None, None)


def test_material_refused_is_not_a_value_error() -> None:
    # pydantic wraps a ValueError raised in a validator together with the input that caused it.
    assert not issubclass(MaterialRefused, ValueError)


def test_every_material_refusal_rule_is_a_service_message_the_hash_or_a_missing_record() -> None:
    assert set(get_args(Rule)) == set(SERVICE_MESSAGE) | {"not_utf8", "no_stored_record"}
