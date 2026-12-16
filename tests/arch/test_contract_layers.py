"""The contracts stay at the bottom, and no development value is written into the code."""

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = sorted((ROOT / "src").rglob("*.py")) + sorted((ROOT / "src").rglob("*.sql"))
CONTRACT_FILES = [ROOT / "src/core/contracts.py", ROOT / "src/core/records.py"]
CONTRACT_FILES += sorted((ROOT / "src/core/ports").glob("*.py"))
ALLOWED_PACKAGES = {"core", "pydantic"}


def _imported(path: Path) -> set[str]:
    nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    names = {alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names}
    return names | {node.module for node in nodes if isinstance(node, ast.ImportFrom) and node.module}


def test_contracts_and_ports_import_no_http_model_or_framework_library() -> None:
    outside = {
        (path.name, name)
        for path in CONTRACT_FILES
        for name in _imported(path)
        if name.split(".")[0] not in ALLOWED_PACKAGES | set(sys.stdlib_module_names)
    }

    assert outside == set()


def test_code_under_src_holds_no_development_id_name_or_title() -> None:
    world = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
    people = {person["name"] for person in world["employees"].values()}
    things = {item["name"] for kind in ("clients", "projects", "resources") for item in world[kind].values()}
    codes = set(world["codes"])
    text = "\n".join(path.read_text(encoding="utf-8") for path in SOURCES)

    found = {value for value in people | things | codes if value in text}
    ids = re.findall(r"\b(?:WA|EV|NT|MSG|ANS|OPT|RES|GRP)-D?\d{3,}\b", text)

    assert (found, ids) == (set(), [])
