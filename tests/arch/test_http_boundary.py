"""All HTTP goes through `core/gateway/`. Nothing else under `src/` imports httpx."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
HTTP_LIBRARY = "httpx"
ONLY_ALLOWED_IN = Path("core") / "gateway"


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


def _http_importers_outside_the_gateway(src: Path) -> list[Path]:
    return sorted(
        path.relative_to(src)
        for path in src.rglob("*.py")
        if HTTP_LIBRARY in _imported_modules(path.read_text(encoding="utf-8"))
        and not path.relative_to(src).is_relative_to(ONLY_ALLOWED_IN)
    )


def test_nothing_under_src_outside_the_gateway_imports_httpx() -> None:
    assert _http_importers_outside_the_gateway(SRC) == []


def test_the_gateway_itself_imports_httpx() -> None:
    # If this fails the scan is looking in the wrong place, and the rule above passes for no reason.
    assert HTTP_LIBRARY in _imported_modules(
        (SRC / ONLY_ALLOWED_IN / "client.py").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "source",
    [
        "import httpx",
        "import httpx as web",
        "from httpx import Client",
        "import httpx._transports.default",
        'import importlib\nimportlib.import_module("httpx")',
        '__import__("httpx")',
        "def later():\n    import httpx",
    ],
    ids=["import", "alias", "from", "submodule", "import_module", "dunder_import", "inside_a_function"],
)
def test_planted_httpx_import_outside_the_gateway_is_found(tmp_path: Path, source: str) -> None:
    planted = tmp_path / "core" / "agents" / "evidence.py"
    allowed = tmp_path / "core" / "gateway" / "client.py"
    planted.parent.mkdir(parents=True)
    allowed.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")
    allowed.write_text("import httpx", encoding="utf-8")

    assert _http_importers_outside_the_gateway(tmp_path) == [Path("core/agents/evidence.py")]
