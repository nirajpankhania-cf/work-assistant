"""The checker for hand-labelled examples. The texts in the constants are invented."""

import tomllib
from typing import Any

import pytest

from core.gateway.airlock import Register, cut_text
from evals.reader_examples import EXAMPLES, blanks, problems
from tests.contracts.support import WORLD

REAL = tomllib.loads(EXAMPLES.read_text(encoding="utf-8"))["example"]
REQUEST = {
    "id": "X-1",
    "call": "M1",
    "text": "Please let me change the Blue Folder.",
    "resource_mention": "Blue Folder",
    "level": "edit",
    "history": "unknown",
    "rewrite": "I have to update the Blue Folder.",
}
MESSAGE = {
    "id": "X-2",
    "call": "M14",
    "text": "It opened yesterday.",
    "history": "worked_before",
    "quote": "opened yesterday",
    "rewrite": "Yesterday I could get in.",
    "rewrite_quote": "could get in",
}
LIMIT = {"kind": "latest_arrival", "time": "21:15", "quote": "land by 21:15"}
PREFERENCE = {
    "id": "X-3",
    "call": "M5",
    "text": "I must land by 21:15.",
    "prefer_refundable": "no",
    "flight_limits": [LIMIT],
    "rewrite": "Nothing that arrives after 21:15.",
    "rewrite_quotes": ["arrives after 21:15"],
}


# ---------- blanks ----------
def test_blanks_names_each_field_still_empty() -> None:
    assert blanks({**REQUEST, "level": "", "rewrite": ""}) == ["level", "rewrite"]


def test_blanks_does_not_count_an_empty_list_as_empty() -> None:
    assert blanks({**PREFERENCE, "flight_limits": [], "rewrite_quotes": []}) == []


# ---------- problems ----------
@pytest.mark.parametrize("example", [REQUEST, MESSAGE, PREFERENCE], ids=["request", "message", "preference"])
def test_problems_of_a_sound_example_is_empty(example: dict[str, Any]) -> None:
    assert problems(example) == []


@pytest.mark.parametrize(
    ("example", "field"),
    [
        ({**REQUEST, "level": "write"}, "level"),
        ({**REQUEST, "history": "broken"}, "history"),
        ({**REQUEST, "resource_mention": "Red Folder"}, "resource_mention"),
        ({**REQUEST, "rewrite": "I have to update the folder."}, "rewrite"),
        ({**REQUEST, "rewrite": REQUEST["text"]}, "rewrite"),
        ({**MESSAGE, "quote": "opened today"}, "quote"),
        ({**MESSAGE, "quote": "none"}, "quote"),
        ({**MESSAGE, "rewrite_quote": "opened yesterday"}, "rewrite_quote"),
        ({**PREFERENCE, "prefer_refundable": "maybe"}, "prefer_refundable"),
        ({**PREFERENCE, "flight_limits": [{**LIMIT, "kind": "latest"}]}, "flight_limits"),
        ({**PREFERENCE, "flight_limits": [{**LIMIT, "time": "9pm"}]}, "flight_limits"),
        ({**PREFERENCE, "flight_limits": [{**LIMIT, "kind": "other"}]}, "flight_limits"),
        ({**PREFERENCE, "flight_limits": [{**LIMIT, "quote": "land early"}]}, "flight_limits"),
        ({**PREFERENCE, "flight_limits": "none"}, "flight_limits"),
        ({**PREFERENCE, "rewrite_quotes": []}, "rewrite_quotes"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_problems_names_the_field_whose_label_cannot_be_right(example: dict[str, Any], field: str) -> None:
    assert [problem.split(":")[0] for problem in problems(example)] == [field]


def test_problems_leaves_a_blank_label_to_blanks() -> None:
    assert (
        problems({key: value if key in ("id", "call", "text") else "" for key, value in MESSAGE.items()})
        == []
    )


# ---------- the real file ----------
def test_no_label_in_the_real_file_is_impossible() -> None:
    assert {example["id"]: found for example in REAL if (found := problems(example))} == {}


def test_every_real_text_is_the_records_own_after_the_airlock() -> None:
    texts = {task["task_id"]: task["utterance"] for task in WORLD["tasks"]}
    texts |= {key: record["text"] for kind in ("messages", "preferences") for key, record in _by_id(kind)}

    changed = [
        source
        for example in REAL
        for source in example["seen_in"]
        if cut_text(texts[source], Register()) != example["text"]
    ]

    assert changed == []


def _by_id(kind: str) -> list[tuple[str, dict[str, Any]]]:
    key = {"messages": "msg_id", "preferences": "source_id"}[kind]
    return [(record[key], record) for record in WORLD[kind].values()]
