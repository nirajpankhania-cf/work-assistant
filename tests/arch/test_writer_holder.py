"""Only `core/write_boundary.py` may hold the writer (§5.1). The gateway makes it and the port names it."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
# The writer's port, its class and the gateway method that hands it out. A string counts too: it catches
# `getattr(gateway, "record_writer")`.
WRITER_NAMES = frozenset({"RecordWriter", "ServiceWriter", "record_writer"})
ONLY_HOLDER = Path("core") / "write_boundary.py"
MAKERS = (Path("core") / "gateway", Path("core") / "ports")


def _names_in(node: ast.AST) -> list[str]:
    """Every identifier or text a node could use to reach the writer."""
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return [name]
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return [name]  # a wrapper that hands the writer on
        case ast.alias(name=name, asname=alias):
            return [*name.split("."), *([alias] if alias else [])]
        case ast.ImportFrom(module=str(module)):
            return module.split(".")
        case ast.Constant(value=str(text)):
            return [text]
    return []


def _references(source: str) -> set[str]:
    return {name for node in ast.walk(ast.parse(source)) for name in _names_in(node)} & WRITER_NAMES


def _holders_outside_the_boundary(src: Path) -> list[Path]:
    return sorted(
        relative
        for path in src.rglob("*.py")
        if (relative := path.relative_to(src)) != ONLY_HOLDER
        and not any(relative.is_relative_to(maker) for maker in MAKERS)
        and _references(path.read_text(encoding="utf-8"))
    )


def test_nothing_under_src_but_the_write_boundary_refers_to_the_writer() -> None:
    assert _holders_outside_the_boundary(SRC) == []


def test_the_scan_sees_the_writer_where_the_gateway_hands_it_out() -> None:
    # If this fails the scan is looking in the wrong place, and the rule above passes for no reason.
    assert "record_writer" in _references(
        (SRC / "core" / "gateway" / "client.py").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "source",
    [
        "from core.ports.service import RecordWriter",
        "from core.gateway.client import ServiceWriter as Hidden",
        "import core.gateway.client as gateway_module\nmaker = gateway_module.ServiceWriter",
        "writer = gateway.record_writer()",
        'writer = getattr(gateway, "record_writer")()',
        "def later(gateway):\n    return gateway.record_writer()",
        "def keep(writer: RecordWriter) -> None:\n    pass",
        'def keep(writer: "RecordWriter") -> None:\n    pass',
        "def record_writer(gateway):\n    return gateway",
    ],
    ids=[
        "import",
        "alias",
        "module_attribute",
        "attribute_call",
        "getattr_string",
        "inside_a_function",
        "annotation",
        "string_annotation",
        "wrapper_definition",
    ],
)
def test_planted_reference_to_the_writer_outside_the_boundary_is_found(tmp_path: Path, source: str) -> None:
    planted = tmp_path / "core" / "agents" / "submitter.py"
    allowed = tmp_path / "core" / "write_boundary.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")
    allowed.write_text("writer = gateway.record_writer()", encoding="utf-8")

    assert _holders_outside_the_boundary(tmp_path) == [Path("core/agents/submitter.py")]


def test_planted_write_boundary_that_holds_the_writer_is_not_reported(tmp_path: Path) -> None:
    allowed = tmp_path / "core" / "write_boundary.py"
    allowed.parent.mkdir(parents=True)
    allowed.write_text(
        "from core.ports.service import RecordWriter\n\ndef commit(gateway) -> None:\n"
        "    writer: RecordWriter = gateway.record_writer()\n",
        encoding="utf-8",
    )

    assert _holders_outside_the_boundary(tmp_path) == []
