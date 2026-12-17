"""Only the journal and the graph store under `src/` open SQLite. Everything else goes through them."""

from pathlib import Path

from tests.arch.test_http_boundary import SRC, _imported_modules

SQLITE_LIBRARY = "sqlite3"
ONLY_ALLOWED_IN = {Path("core/journal.py"), Path("core/graph/sqlite_store.py")}


def _sqlite_importers(src: Path) -> set[Path]:
    return {
        path.relative_to(src)
        for path in src.rglob("*.py")
        if SQLITE_LIBRARY in _imported_modules(path.read_text(encoding="utf-8"))
    }


def _plant(root: Path, *files: Path) -> None:
    for relative in files:
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text("import sqlite3", encoding="utf-8")


def test_only_the_journal_and_the_graph_store_under_src_import_sqlite3() -> None:
    assert _sqlite_importers(SRC) == ONLY_ALLOWED_IN


def test_planted_sqlite3_import_outside_the_two_stores_is_found(tmp_path: Path) -> None:
    planted = Path("core/agents/submitter.py")
    _plant(tmp_path, *ONLY_ALLOWED_IN, planted)

    assert _sqlite_importers(tmp_path) == ONLY_ALLOWED_IN | {planted}
