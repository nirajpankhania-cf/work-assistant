"""Code under `src/` never opens `data/`, `feedback/`, `dev/` or `policies/` (CLAUDE.md rule 3, PLAN.md §14).

The holdout has only a service URL, so every read goes through the service API. Tests, evals and scripts
may open these folders, so only `src/` is scanned.

The scan reads the source and does not run it. A path is found in two ways:

- text that is a path into one of the folders, such as "data/dev" or "../feedback/x.json", anywhere;
- a folder name on its own, such as "data", only where a path is built: `Path("data")`, `root / "data"`,
  `open("data")`, `os.path.join(root, "data")`. Elsewhere a bare word is a dictionary key or a field name.

A name assembled at run time ("da" + "ta") is not found. Review catches that.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
FORBIDDEN = frozenset({"data", "feedback", "dev", "policies"})


# Calls and methods that take a path: pathlib, open, os and os.path, glob.
PATH_TAKERS = frozenset(
    {"Path", "PurePath", "PosixPath", "WindowsPath", "open", "join", "joinpath", "glob", "rglob", "listdir"}
)


def _is_path_text(text: str) -> bool:
    """Text with a separator whose first folder, after any "." or "..", is a forbidden one."""
    segments = text.replace("\\", "/").split("/")
    if len(segments) < 2:
        return False
    folders = [segment for segment in segments if segment not in {"", ".", ".."}]
    return bool(folders) and folders[0] in FORBIDDEN


def _bare_names(node: ast.AST) -> list[ast.expr]:
    """The arguments of `node` that sit where a path is built."""
    if isinstance(node, ast.Call):
        name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
        return list(node.args) if name in PATH_TAKERS else []
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return [node.left, node.right]
    return []


def _opens_a_forbidden_folder(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _is_path_text(node.value):
            return True
        if any(isinstance(arg, ast.Constant) and arg.value in FORBIDDEN for arg in _bare_names(node)):
            return True
    return False


def _paths_into_forbidden_folders(src: Path) -> list[str]:
    return sorted(
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if _opens_a_forbidden_folder(path.read_text(encoding="utf-8"))
    )


def test_nothing_under_src_opens_a_development_data_folder() -> None:
    assert _paths_into_forbidden_folders(SRC) == []


def _found_in(tmp_path: Path, source: str) -> list[str]:
    planted = tmp_path / "core" / "agents" / "evidence.py"
    planted.parent.mkdir(parents=True)
    planted.write_text(source, encoding="utf-8")
    return _paths_into_forbidden_folders(tmp_path)


@pytest.mark.parametrize(
    "source",
    [
        'open("data/dev/dataset.json")',
        'LABELS = "feedback/dev_labels.json"',
        'ROOT = "../policies/travel.md"',
        'BACKSLASH = "dev\\\\requests.json"',
        'from pathlib import Path\nPath("data")',
        'from pathlib import Path\nPath(__file__).parents[2] / "feedback"',
        'import os\nos.path.join(os.getcwd(), "policies")',
        'open("dev")',
        'root = "x"\nf"{root}/data/dev"',
    ],
    ids=[
        "path text in a call",
        "path text in a constant",
        "parent folder",
        "windows separator",
        "Path of a bare name",
        "path joined with a slash",
        "os.path.join",
        "open of a bare name",
        "inside an f-string",
    ],
)
def test_planted_path_into_a_forbidden_folder_is_found(tmp_path: Path, source: str) -> None:
    assert _found_in(tmp_path, source) == ["core/agents/evidence.py"]


@pytest.mark.parametrize(
    "source",
    [
        'ROUTE = "/v1/policies/{id}"',
        'body = {"data": 1}\nbody["data"]',
        'reply = {}\nreply.get("feedback")',
        'KIND = "dev"',
        'from pathlib import Path\nPath(__file__).parent / "journal.sql"',
        'NAME = "database/x"',
    ],
    ids=[
        "a service route",
        "a dictionary key",
        "a get by key",
        "a bare word outside a path",
        "a file beside the module",
        "a folder whose name only starts the same",
    ],
)
def test_text_that_is_not_a_path_into_a_forbidden_folder_is_not_found(tmp_path: Path, source: str) -> None:
    assert _found_in(tmp_path, source) == []


def test_the_scan_reads_the_real_source_files() -> None:
    # If this fails the scan is looking in the wrong place, and the rule above passes for no reason.
    assert Path("core/gateway/client.py") in {path.relative_to(SRC) for path in SRC.rglob("*.py")}
