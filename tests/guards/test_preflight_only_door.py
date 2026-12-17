"""A draft reaches the journal only through `check_and_seal` (§5.6, D-40).

`seal` stays a public function for its own tests, and mypy accepts a caller that uses it. So this scan is
what stops one: under `src/`, only preflight.py names `seal` or the journal method that writes the row.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
PREFLIGHT = Path("core/guards/preflight.py")
UNCHECKED_WAYS_IN = {"seal", "record_sealed_draft"}


def _names_used(source: str) -> set[str]:
    """Every name, attribute, imported name and string in the source, so `getattr(x, "seal")` is seen too."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name.split(".")[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found


def _files_with_an_unchecked_way_in(src: Path) -> list[Path]:
    return sorted(
        path.relative_to(src)
        for path in src.rglob("*.py")
        if UNCHECKED_WAYS_IN & _names_used(path.read_text(encoding="utf-8"))
    )


def test_only_preflight_names_an_unchecked_way_to_seal_a_draft() -> None:
    assert _files_with_an_unchecked_way_in(SRC) == [PREFLIGHT]


@pytest.mark.parametrize(
    "source",
    [
        "from core.guards.preflight import seal",
        "from core.guards.preflight import seal as stamp",
        "from core.guards import preflight\npreflight.seal(1, 2, 3, 4)",
        'import core.guards.preflight as p\ngetattr(p, "seal")(1, 2, 3, 4)',
        "def node(journal, row):\n    journal.record_sealed_draft(row)",
    ],
    ids=["from", "alias", "attribute", "getattr", "journal_method"],
)
def test_planted_unchecked_seal_in_another_module_is_found(tmp_path: Path, source: str) -> None:
    planted = tmp_path / "core" / "orchestration" / "nodes.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")

    assert _files_with_an_unchecked_way_in(tmp_path) == [Path("core/orchestration/nodes.py")]
