"""Checks the hand-labelled reader examples: what is still blank, and any label that cannot be right.

It never says what a label should be. Run: PYTHONPATH=src uv run python -m evals.reader_examples
"""

import re
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

from core.contracts import AccessLevel, History, PreferenceConstraint

EXAMPLES = Path(__file__).parent / "readers" / "it_and_travel.toml"
ALLOWED: dict[str, tuple[str, ...]] = {
    "level": (*get_args(AccessLevel), "unknown"),
    "history": get_args(History),
    "prefer_refundable": ("yes", "no"),
}
KINDS = get_args(PreferenceConstraint.model_fields["kind"].annotation)
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def blanks(example: dict[str, Any]) -> list[str]:
    return [field for field, value in example.items() if value == ""]


def problems(example: dict[str, Any]) -> list[str]:
    """Each one starts with the field's name. A blank label is not a problem yet."""
    return [problem for problem in _found(example) if example[problem.split(":")[0]] != ""]


def _found(example: dict[str, Any]) -> Iterator[str]:
    text, rewrite = example["text"], example["rewrite"]
    for field, allowed in ALLOWED.items():
        if field in example and example[field] not in allowed:
            yield f"{field}: must be one of {', '.join(allowed)}"
    if rewrite == text:
        yield "rewrite: is the same as the text"
    match example["call"]:
        case "M1":
            name = example["resource_mention"]
            if name != "none" and name not in text:
                yield "resource_mention: is not in the text"
            elif name != "none" and name not in rewrite:
                yield "rewrite: does not keep the resource name"
        case "M14":
            for field, source in (("quote", text), ("rewrite_quote", rewrite)):
                quote = example[field]
                if (quote == "none") != (example["history"] == "unknown"):
                    yield f'{field}: is "none" only when the history is "unknown"'
                elif quote != "none" and quote not in source:
                    yield f"{field}: is not in the {'text' if source is text else 'rewrite'}"
        case "M5":
            yield from _limits(example)


def _limits(example: dict[str, Any]) -> Iterator[str]:
    limits, quotes = example["flight_limits"], example["rewrite_quotes"]
    if not isinstance(limits, list):
        yield "flight_limits: must be a list, [] for none"
        return
    for limit in limits:
        if set(limit) != {"kind", "time", "quote"} or limit["kind"] not in KINDS:
            yield f"flight_limits: needs kind, time and quote, and kind is one of {', '.join(KINDS)}"
        elif (limit["kind"] == "other") != (limit["time"] == ""):
            yield 'flight_limits: time is "" for "other" and only then'
        elif limit["time"] and not CLOCK.fullmatch(limit["time"]):
            yield "flight_limits: time must look like 08:30"
        elif not limit["quote"] or limit["quote"] not in example["text"]:
            yield "flight_limits: a quote is not in the text"
    if not isinstance(quotes, list) or len(quotes) != len(limits):
        yield "rewrite_quotes: needs one quote for each flight limit"
    elif any(not quote or quote not in example["rewrite"] for quote in quotes):
        yield "rewrite_quotes: a quote is not in the rewrite"


def main() -> int:
    examples = tomllib.loads(EXAMPLES.read_text(encoding="utf-8"))["example"]
    wrong = 0
    for example in examples:
        if empty := blanks(example):
            print(f"{example['id']}: still blank: {', '.join(empty)}")
        for problem in problems(example):
            wrong += 1
            print(f"{example['id']}: PROBLEM {problem}")
    print(f"{sum(not blanks(example) for example in examples)} of {len(examples)} complete, {wrong} problems")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
