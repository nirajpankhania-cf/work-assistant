"""Only the way out of an alert starts another program (§8.3, D-91). The run's own worker process is this same
program, started by `multiprocessing` in one file (D-61)."""

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
STARTERS = {"subprocess", "multiprocessing", "pty", "_posixsubprocess"}
# Functions of `os` and `asyncio` that start a program, and the pool of processes. Not `execute` of SQLite.
CALLS = re.compile(
    r"system|popen|exec[lv]\w*|spawn[lv]\w*|posix_spawnp?|fork(pty)?|startfile"
    r"|create_subprocess_\w+|subprocess_(exec|shell)|ProcessPoolExecutor"
)
ALLOWED = {
    "assistant/alert.py": {"subprocess"},
    "core/run/worker.py": {"multiprocessing"},
}


def _starts(source: str) -> set[str]:
    """What in this file can start a program: a module it imports, or a function by its name."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {module for alias in node.names for module in _starter(alias.name)}
        elif isinstance(node, ast.ImportFrom):
            found |= _starter(node.module or "")
            found |= {alias.name for alias in node.names if CALLS.fullmatch(alias.name)}
        elif isinstance(node, ast.Attribute) and CALLS.fullmatch(node.attr):
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):  # import_module("subprocess")
            found |= _starter(node.value)
    return found


def _starter(module: str) -> set[str]:
    return {name for name in STARTERS if module == name or module.startswith(f"{name}.")}


def test_only_the_alert_and_the_worker_start_a_process() -> None:
    files = {path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8") for path in SRC.rglob("*.py")}

    assert {file: found for file, text in files.items() if (found := _starts(text))} == ALLOWED


@pytest.mark.parametrize(
    "source",
    [
        "import subprocess",
        "import subprocess as quiet",
        "from subprocess import run",
        "from multiprocessing.context import SpawnProcess",
        'importlib.import_module("subprocess")',
        '__import__("subprocess")',
        "os.system(line)",
        "os.execv(path, given)",
        "from os import posix_spawn",
        "from concurrent.futures import ProcessPoolExecutor",
        "asyncio.create_subprocess_exec(path)",
    ],
    ids=str,
)
def test_a_planted_start_of_a_program_is_found(source: str) -> None:
    assert _starts(source) != set()
