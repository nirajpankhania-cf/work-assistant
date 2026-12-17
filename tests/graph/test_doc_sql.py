"""The SQL printed in docs/ARCHITECTURE.md §3.3 and §3.4 is the SQL the store runs."""

import re
from pathlib import Path

import pytest

from core.graph.sqlite_store import named_statements

ROOT = Path(__file__).resolve().parents[2]
DOCUMENT = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
GRAPH = ROOT / "src" / "core" / "graph"
QUERIES = named_statements((GRAPH / "queries.sql").read_text(encoding="utf-8"))
# Where each statement is printed: the text that comes before its code block, and the
# `-- Qxx` line inside the block when one block prints several statements.
PRINTED_AT = {
    "Q1": ("**Q1. ", None),
    "Q1b": ("resolves through **Q1b**", None),
    "Q2a": ("**Q2. ", "Q2a"),
    "Q2b": ("**Q2. ", "Q2b"),
    "Q3": ("**Q3. ", None),
    "Q4": ("**Q4. ", None),
    "Q5_ticket": ("**Q5. ", "Q5_ticket"),
    "Q5_trip": ("**Q5. ", "Q5_trip"),
    "Q5_timesheet": ("**Q5. ", "Q5_timesheet"),
    "Q6": ("**Q6. ", None),
    "Q7": ("**Q7. ", None),
}


def _block_after(marker: str) -> str:
    found = re.search(re.escape(marker) + r".*?```sql\n(.*?)```", DOCUMENT, flags=re.DOTALL)
    assert found is not None, f"no SQL block after {marker!r}"
    return found.group(1)


def _printed(name: str) -> str:
    marker, part = PRINTED_AT[name]
    block = _block_after(marker)
    if part is None:
        return block
    parts = re.split(r"^-- (Q\w+)\n", block, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True)).get(part, "")


def _one_line(sql: str) -> str:
    """The statements alone: comment lines and line breaks are not part of what runs."""
    return " ".join(" ".join(line for line in sql.splitlines() if not line.startswith("--")).split())


@pytest.mark.parametrize("name", sorted(PRINTED_AT), ids=sorted(PRINTED_AT))
def test_statement_printed_in_the_document_is_the_one_in_queries_sql(name: str) -> None:
    assert _one_line(_printed(name)) == _one_line(QUERIES[name])


def test_every_statement_in_queries_sql_is_printed_in_the_document() -> None:
    assert sorted(QUERIES) == sorted(PRINTED_AT)


@pytest.mark.parametrize(
    ("marker", "file_name"),
    [("### 3.3 Storage", "schema.sql"), ("**Views.**", "views.sql")],
    ids=["tables", "views"],
)
def test_tables_and_views_printed_in_the_document_are_the_ones_in_the_files(
    marker: str, file_name: str
) -> None:
    assert _one_line(_block_after(marker)) == _one_line((GRAPH / file_name).read_text(encoding="utf-8"))
