import json
from collections.abc import Callable
from typing import Any

from core.guards.material import MaterialRefused, material_hash
from tests.guards.service import runtime

SERVICE_MESSAGE = {
    "not_an_object": "draft must be an object",
    "unknown_workflow": "draft.workflow must be timesheet, travel, or it",
    "entries_not_a_list": "entries must be a list",
    "bad_entry": "each entry needs day (YYYY-MM-DD), code, and integer minutes >= 0",
    "estimate_not_an_integer": "estimate_usd must be an integer",
}
UNHASHABLE = "unhashable"

type Verdict = tuple[str, ...]
type Case = tuple[Callable[[], Any], Callable[[], Any]]


def _text(found: Any) -> str:
    """Strict on types where == is not: True == 1, and the hash tells them apart."""
    return json.dumps(found, sort_keys=True, ensure_ascii=False)


def service_verdict(reduce: Callable[[], Any]) -> Verdict:
    try:
        found = reduce()
    except ValueError as error:
        return ("refused", str(error))
    try:
        return ("accepted", _text(found), runtime.digest(found))
    except UnicodeEncodeError:
        return ("accepted", _text(found), UNHASHABLE)


def our_verdict(reduce: Callable[[], Any]) -> Verdict:
    try:
        found = reduce()
    except MaterialRefused as error:
        return ("refused", SERVICE_MESSAGE.get(error.rule, error.rule))
    except Exception as error:
        return ("crashed", type(error).__name__)
    try:
        return ("accepted", _text(found), material_hash(found))
    except MaterialRefused:
        return ("accepted", _text(found), UNHASHABLE)
    except Exception as error:
        return ("crashed", type(error).__name__)


def mismatches(cases: list[Case]) -> list[tuple[int, Verdict, Verdict]]:
    found = [(i, our_verdict(ours), service_verdict(theirs)) for i, (ours, theirs) in enumerate(cases)]
    return [(i, ours, theirs) for i, ours, theirs in found if ours != theirs]
