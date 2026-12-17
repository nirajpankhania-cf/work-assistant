"""The kernel never imports a plug-in: nothing under `src/core/` imports `workflows` (§2.5).

A plug-in's rule reaches the kernel as an argument, passed in by the composition root.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
KERNEL = Path("core")
PLUG_INS = "workflows"


def _is_dynamic_import(call: ast.Call) -> bool:
    name = getattr(call.func, "attr", None) or getattr(call.func, "id", None)
    return (
        name in {"import_module", "__import__"} and bool(call.args) and isinstance(call.args[0], ast.Constant)
    )


def _imported_modules(source: str) -> set[str]:
    """The first part of every module named, however it is imported. A relative import names its siblings."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= {node.module.split(".")[0]} if node.module else {alias.name for alias in node.names}
        elif isinstance(node, ast.Call) and _is_dynamic_import(node):
            found.add(str(ast.literal_eval(node.args[0])).split(".")[0])
    return found


def _kernel_files_importing_a_plug_in(src: Path) -> list[Path]:
    return sorted(
        path.relative_to(src)
        for path in (src / KERNEL).rglob("*.py")
        if PLUG_INS in _imported_modules(path.read_text(encoding="utf-8"))
    )


def test_nothing_under_core_imports_workflows() -> None:
    assert _kernel_files_importing_a_plug_in(SRC) == []


def test_a_plug_in_exists_and_imports_the_kernel() -> None:
    # If this fails the scan is looking in the wrong place, and the rule above passes for no reason.
    plug_in_imports = {
        name for path in (SRC / PLUG_INS).rglob("*.py") for name in _imported_modules(path.read_text("utf-8"))
    }

    assert str(KERNEL) in plug_in_imports


@pytest.mark.parametrize(
    "source",
    [
        "import workflows",
        "import workflows.travel.rules as rules",
        "from workflows.travel import rules",
        "from workflows.travel.rules import estimate",
        "from .. import workflows",
        "from ..workflows.travel import rules",
        'import importlib\nimportlib.import_module("workflows.travel.rules")',
        '__import__("workflows")',
        "def later():\n    from workflows.travel.rules import estimate",
    ],
    ids=[
        "import",
        "submodule_alias",
        "from_package",
        "from_module",
        "relative_name",
        "relative_module",
        "import_module",
        "dunder_import",
        "inside_a_function",
    ],
)
def test_planted_plug_in_import_in_the_kernel_is_found(tmp_path: Path, source: str) -> None:
    planted = tmp_path / "core" / "guards" / "preflight.py"
    plug_in = tmp_path / "workflows" / "travel" / "rules.py"
    planted.parent.mkdir(parents=True)
    plug_in.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")
    plug_in.write_text("from core import records", encoding="utf-8")

    assert _kernel_files_importing_a_plug_in(tmp_path) == [Path("core/guards/preflight.py")]
