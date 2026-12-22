"""The rules a reading must keep before anyone uses it. A refused reading goes back to the model (§8.1)."""

import json
from typing import Any

import pytest

from core.contracts import ContractError
from core.llm.readings import LimitReading


@pytest.mark.parametrize(
    "reading",
    [{"kind": "latest_arrival", "time": None}, {"kind": "other", "time": "21:15"}],
    ids=["a clock limit with no time", "another limit with a time"],
)
def test_limit_reading_that_contradicts_itself_is_refused(reading: dict[str, Any]) -> None:
    with pytest.raises(ContractError):
        LimitReading.model_validate_json(json.dumps({"quote": "home by a quarter past nine", **reading}))
