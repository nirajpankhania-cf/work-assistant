"""How `src/` may use LangGraph (ARCHITECTURE.md §4.1 rules 1 and 7).

No prebuilt agent or tool node, no model with bound tools, and no node that moves the graph without an edge.
A `Command` or a `Send` reaches a node no declared edge leads to, and the compiled graph does not show it.
The rule covers the kernel and every plug-in. It is a scan, not a wall: the write boundary is the wall (§5.1).
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
FRAMEWORK = "langgraph"
# Each rule and the names that break it, wherever they appear: imported, called, read or looked up by text.
BANNED: dict[str, frozenset[str]] = {
    "no prebuilt agent or tool node": frozenset({"prebuilt"}),
    "no model with bound tools": frozenset({"bind_tools"}),
    "no Command": frozenset({"Command"}),
    "no Send": frozenset({"Send"}),
}


def _names(source: str) -> set[str]:
    """Every name the source could reach something by: each part of an import, a name, an attribute, a
    whole text, and each part of a dotted text. A star import from the framework brings in every name."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {part for alias in node.names for part in alias.name.split(".")}
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").split(".")
            found |= {*module, *(alias.name for alias in node.names)}
            if module[0] == FRAMEWORK and any(alias.name == "*" for alias in node.names):
                found |= {name for names in BANNED.values() for name in names}
        elif isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found |= set(node.value.split("."))
    return found


def _files_breaking(rule: str, src: Path) -> list[Path]:
    return sorted(
        path.relative_to(src)
        for path in src.rglob("*.py")
        if BANNED[rule] & _names(path.read_text(encoding="utf-8"))
    )


@pytest.mark.parametrize("rule", BANNED, ids=str)
def test_nothing_under_src_breaks_the_rule(rule: str) -> None:
    assert _files_breaking(rule, SRC) == []


def test_the_task_graph_exists_and_imports_the_framework() -> None:
    # If this fails the scan is looking in the wrong place, and the rules above pass for no reason.
    assert FRAMEWORK in _names((SRC / "core/orchestration/graph.py").read_text(encoding="utf-8"))


PLANTED: dict[str, tuple[str, str]] = {
    "prebuilt_import": ("no prebuilt agent or tool node", "import langgraph.prebuilt"),
    "prebuilt_from": ("no prebuilt agent or tool node", "from langgraph.prebuilt import create_react_agent"),
    "prebuilt_from_package": ("no prebuilt agent or tool node", "from langgraph import prebuilt as ready"),
    "prebuilt_attribute": (
        "no prebuilt agent or tool node",
        "import langgraph\nlanggraph.prebuilt.ToolNode([])",
    ),
    "prebuilt_import_module": (
        "no prebuilt agent or tool node",
        'import importlib\nimportlib.import_module("langgraph.prebuilt")',
    ),
    "prebuilt_dunder_import": ("no prebuilt agent or tool node", '__import__("langgraph.prebuilt")'),
    "bind_tools_call": (
        "no model with bound tools",
        "def node(model, tools):\n    return model.bind_tools(tools)",
    ),
    "bind_tools_getattr": (
        "no model with bound tools",
        'def node(model):\n    return getattr(model, "bind_tools")',
    ),
    "command_from": ("no Command", "from langgraph.types import Command"),
    "command_alias": ("no Command", "from langgraph.types import Command as Jump"),
    "command_attribute": (
        "no Command",
        'import langgraph.types as t\ndef node(s):\n    return t.Command(goto="submit")',
    ),
    "command_getattr": ("no Command", 'import langgraph.types as t\njump = getattr(t, "Command")'),
    "command_star": ("no Command", "from langgraph.types import *"),
    "command_inside_a_function": ("no Command", "def node(s):\n    from langgraph.types import Command"),
    "send_from": ("no Send", "from langgraph.types import Send"),
    "send_alias": ("no Send", "from langgraph.constants import Send as Fan"),
    "send_attribute": (
        "no Send",
        'import langgraph.types\ndef edge(s):\n    return langgraph.types.Send("submit", s)',
    ),
    "send_star": ("no Send", "from langgraph.types import *"),
}


@pytest.mark.parametrize(("rule", "source"), PLANTED.values(), ids=list(PLANTED))
def test_planted_violation_in_a_plug_in_is_found(tmp_path: Path, rule: str, source: str) -> None:
    planted = tmp_path / "workflows" / "travel" / "agent.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")

    assert _files_breaking(rule, tmp_path) == [Path("workflows/travel/agent.py")]
