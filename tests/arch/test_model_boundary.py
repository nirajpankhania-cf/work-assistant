"""Only the provider module imports the Azure SDK (INFRASTRUCTURE.md §3)."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
SDK_OWNERS = {"azure": [Path("core/llm/providers/azure_foundry.py")]}


def _is_dynamic_import(call: ast.Call) -> bool:
    name = getattr(call.func, "attr", None) or getattr(call.func, "id", None)
    return (
        name in {"import_module", "__import__"} and bool(call.args) and isinstance(call.args[0], ast.Constant)
    )


def _imported_modules(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and _is_dynamic_import(node):
            found.add(str(ast.literal_eval(node.args[0])).split(".")[0])
    return found


def _importers(sdk: str, src: Path) -> list[Path]:
    return sorted(
        path.relative_to(src)
        for path in src.rglob("*.py")
        if sdk in _imported_modules(path.read_text(encoding="utf-8"))
    )


@pytest.mark.parametrize("sdk", SDK_OWNERS, ids=str)
def test_sdk_is_imported_only_by_its_provider_module(sdk: str) -> None:
    assert _importers(sdk, SRC) == SDK_OWNERS[sdk]


@pytest.mark.parametrize(
    "source",
    [
        "import azure.identity",
        "import azure.identity as sign_in",
        "from azure.identity import DefaultAzureCredential",
        'import importlib\nimportlib.import_module("azure.identity")',
        '__import__("azure.core")',
        "def later():\n    from azure.core import exceptions",
    ],
    ids=["import", "alias", "from", "import_module", "dunder_import", "inside_a_function"],
)
def test_planted_azure_import_elsewhere_is_found(tmp_path: Path, source: str) -> None:
    planted = tmp_path / "core" / "agents" / "evidence.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")

    assert _importers("azure", tmp_path) == [Path("core/agents/evidence.py")]
