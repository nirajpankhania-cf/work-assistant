"""Nothing under `src/` sends or keeps text past the egress scan (§5.4).

The scan's callers take the register as an argument they can do without, for their own tests. So this scan of
the source is what stops a caller in `src/` that forgets it.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
SCANNERS = {"check_and_seal", "Liaison", "Reporter", "check"}


def _calls(source: str) -> Iterator[ast.Call]:
    return (node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call))


def _without_a_register(source: str) -> list[str]:
    return [
        call.func.id
        for call in _calls(source)
        if isinstance(call.func, ast.Name)
        and call.func.id in SCANNERS
        and "register" not in {keyword.arg for keyword in call.keywords}
    ]


def _files() -> dict[str, str]:
    return {str(path.relative_to(SRC)): path.read_text(encoding="utf-8") for path in SRC.rglob("*.py")}


def test_every_caller_in_src_hands_the_scan_its_register() -> None:
    assert {file: found for file, text in _files().items() if (found := _without_a_register(text))} == {}


@pytest.mark.parametrize("call", ["Reporter(a, b, c)", "check_and_seal(a, b, c, d, e, f)", "check(a, b)"])
def test_a_caller_that_forgets_the_register_is_seen(call: str) -> None:
    assert len(_without_a_register(call)) == 1
