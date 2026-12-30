"""The form M1 fills in. A refusal goes back to the model once, so it must say which field is wrong."""

from typing import Any

import pytest

from core.contracts import ContractError
from core.llm.schemas import RequestReading

NOTHING: dict[str, Any] = {
    "workflow": "it",
    "coverage": "covered",
    "more_than_one": False,
    "week_words": None,
    "week_is": None,
    "week_monday": None,
    "travel_kind": None,
    "client": None,
    "city": None,
    "request_ref": None,
    "resource": None,
    "level": None,
    "history": None,
}
TIMESHEET = {**NOTHING, "workflow": "timesheet", "week_words": "last week", "week_is": "last"}
TRAVEL = {**NOTHING, "workflow": "travel", "travel_kind": "new", "city": "Lisbon"}
ACCESS = {**NOTHING, "resource": "Pinewell wiki", "level": "read", "history": "unknown"}


@pytest.mark.parametrize(
    ("reading", "field"),
    [
        ({**ACCESS, "week_words": "last week"}, "week_words"),
        ({**ACCESS, "week_monday": "2031-03-03"}, "week_monday"),
        ({**ACCESS, "travel_kind": "new"}, "travel_kind"),
        ({**TRAVEL, "resource": "Pinewell wiki"}, "resource"),
        ({**TIMESHEET, "client": "Quillmark"}, "client"),
    ],
    ids=[
        "it_with_a_week",
        "it_with_a_monday",
        "it_with_a_trip",
        "travel_with_a_resource",
        "timesheet_with_a_client",
    ],
)
def test_reading_with_a_field_of_another_workflow_is_refused_by_name(
    reading: dict[str, Any], field: str
) -> None:
    with pytest.raises(ContractError, match=f"{field} belongs to another workflow"):
        RequestReading.model_validate(reading)


@pytest.mark.parametrize(
    ("reading", "field"),
    [
        ({**TRAVEL, "travel_kind": None}, "travel_kind"),
        ({**ACCESS, "level": None}, "level"),
        ({**ACCESS, "history": None}, "history"),
    ],
    ids=["new_or_change", "level", "history"],
)
def test_reading_that_skips_a_choice_is_refused_by_name(reading: dict[str, Any], field: str) -> None:
    # "unknown" is an answer. A blank is not, and must not be read as one.
    with pytest.raises(ContractError, match=f"{field} is missing"):
        RequestReading.model_validate(reading)
