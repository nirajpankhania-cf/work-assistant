"""The evidence graph on SQLite (§3.3), behind the port in core/ports/graph_store.py.

One file, opened again by a run that resumes. Each task reads through its own connection, which can
see the reference scope and that task's scope and nothing else, and can only read.
"""

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from core.contracts import Shape
from core.graph.export import UnknownTask, mermaid, picture
from core.ports.graph_store import (
    ChargeCode,
    Edge,
    EffectiveAccess,
    Node,
    OpenEntries,
    OpenTicket,
    OwnerQueue,
    Query,
    UnknownNode,
    WeekTimesheet,
)

type Value = str | int | float | None

_HERE = Path(__file__).parent
_REF = "ref"
# The newer record wins: a record re-read before a write replaces the one read earlier (§3.2).
_PUT_NODE = """
INSERT INTO nodes(scope, id, type, props, raw) VALUES(?,?,?,?,?)
ON CONFLICT(scope, id) DO UPDATE SET type=excluded.type, props=excluded.props, raw=excluded.raw
"""
# One statement, so a repeat cannot slip in between a check and an insert.
# `IS` compares NULL dates as equal. A unique index would not: SQLite treats NULLs as distinct.
_PUT_EDGE = """
INSERT INTO edges(scope, src, type, dst, valid_from, valid_to, props)
SELECT ?1,?2,?3,?4,?5,?6,?7 WHERE NOT EXISTS (
  SELECT 1 FROM edges WHERE scope=?1 AND src=?2 AND type=?3 AND dst=?4
    AND valid_from IS ?5 AND valid_to IS ?6 AND props=?7)
"""
# The task's own record first, then the shared one.
_NODE = "SELECT id, type, props, raw FROM nodes WHERE id=? ORDER BY scope='ref' LIMIT 1"
# In a task's read connection this view hides the table of the same name, so every statement,
# whatever it filters on, sees 'ref' and one task. The task is a bound value, never text in the SQL.
_SCOPED_VIEW = (
    "CREATE TEMP VIEW {table} AS SELECT * FROM main.{table} WHERE scope IN (SELECT scope FROM reader_scope)"
)
_SCOPED_TABLES = ("nodes", "edges")
_READ_ACTIONS = frozenset(
    {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
)
# What each typed question binds in its statement, where the names or the values differ from its fields.
# A question not listed binds its own fields. The task and the employee always come from the handle.
_BINDINGS: dict[type[Query[Any]], Callable[[Any], dict[str, Value]]] = {
    ChargeCode: lambda q: {"project": q.project_id, "day": q.day.isoformat()},
    OpenEntries: lambda q: {
        "monday": q.week_start.isoformat(),
        "friday": (q.week_start + timedelta(days=4)).isoformat(),
    },
    EffectiveAccess: lambda q: {"resource": q.resource_id},
    OwnerQueue: lambda q: {"resource": q.resource_id, "request_date": q.request_date.isoformat()},
    OpenTicket: lambda q: {"resource": q.resource_id},
    WeekTimesheet: lambda q: {"monday": q.week_start.isoformat()},
}


class QueryNotBuilt(Exception):
    """The catalogue has no statement for this question. There is no ad hoc SQL."""


class EdgeRefused(Exception):
    """A STATES edge to a work claim whose source is not known to be the employee's own words (§5.3)."""


def named_statements(text: str) -> dict[str, str]:
    """Split a file of statements, each under a `-- name: X` line, into a catalogue."""
    parts = re.split(r"^-- name: (\w+)\n", text, flags=re.MULTILINE)
    names = parts[1::2]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(f"statement names used more than once: {repeated}")
    return {name: sql.strip() for name, sql in zip(names, parts[2::2], strict=True)}


def _sql(file_name: str) -> str:
    return (_HERE / file_name).read_text(encoding="utf-8")


def _canonical(props: Mapping[str, Any]) -> str:
    """One text per value, so the same props always compare equal as stored."""
    return json.dumps(props, sort_keys=True, separators=(",", ":"))


def _own_fields(query: Query[Any]) -> dict[str, Value]:
    return query.model_dump(mode="json")


def _row_type(query: Query[Any]) -> type[Shape]:
    """The row shape a question names in `Query[Row]`."""
    for base in type(query).__mro__:
        generic = getattr(base, "__pydantic_generic_metadata__", None)
        if generic and generic["origin"] is Query:
            row: type[Shape] = generic["args"][0]
            return row
    raise TypeError(f"{type(query).__name__} names no row shape")


def _reads_only_through_the_scoped_views(
    action: int, _arg1: str | None, _arg2: str | None, database: str | None, via: str | None
) -> int:
    """SQLite asks this before each step of a task's statement. SQL cannot switch it off.

    `via` is the view the read comes through. A read of the file itself is allowed only through
    the two scoped views, so naming `main.nodes` in a statement does not get around them.
    """
    if action == sqlite3.SQLITE_READ and database == "main" and via not in _SCOPED_TABLES:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in _READ_ACTIONS else sqlite3.SQLITE_DENY


def _open_confined(path: Path, task_id: str) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("CREATE TEMP TABLE reader_scope(scope TEXT PRIMARY KEY)")
    connection.executemany("INSERT INTO reader_scope VALUES(?)", [(_REF,), (task_id,)])
    for table in _SCOPED_TABLES:
        connection.execute(_SCOPED_VIEW.format(table=table))
    # The typed views in the file read the real tables. These copies read the two views above.
    connection.executescript(_sql("views.sql").replace("CREATE VIEW", "CREATE TEMP VIEW"))
    connection.set_authorizer(_reads_only_through_the_scoped_views)
    return connection


def _put(writes: sqlite3.Connection, scope: str, item: Node | Edge) -> None:
    if isinstance(item, Node):
        writes.execute(_PUT_NODE, (scope, item.id, item.type, _canonical(item.props), item.raw))
        return
    starts = item.valid_from.isoformat() if item.valid_from else None
    ends = item.valid_to.isoformat() if item.valid_to else None
    writes.execute(_PUT_EDGE, (scope, item.src, item.type, item.dst, starts, ends, _canonical(item.props)))


def saved_graph(path: Path, task_id: str) -> tuple[tuple[Node, ...], tuple[Edge, ...]]:
    """What a run saved about one request: its own records, and the shared ones it does not replace.

    The file is opened read-only, so none is made and none is changed. Raises UnknownTask.
    """
    scope = (task_id, _REF)
    try:
        reads = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            own = "SELECT 1 FROM nodes WHERE scope=? AND id=? AND type='Task'"
            if reads.execute(own, (task_id, task_id)).fetchone() is None:
                raise UnknownTask
            sql = "SELECT id, type, props, raw FROM nodes WHERE scope IN (?,?) ORDER BY scope='ref' DESC, id"
            nodes = {
                row[0]: Node(id=row[0], type=row[1], props=json.loads(row[2]), raw=row[3])
                for row in reads.execute(sql, scope)
            }  # the shared scope first, so the task's own record takes its place
            edges = [
                Edge(src=src, type=kind, dst=dst)
                for src, kind, dst in reads.execute(
                    "SELECT src, type, dst FROM edges WHERE scope IN (?,?)", scope
                )
            ]
        finally:
            reads.close()
    except sqlite3.DatabaseError:  # its message can quote a path
        raise UnknownTask from None
    return tuple(nodes.values()), tuple(edges)


def saved_order(path: Path, task_id: str) -> tuple[str, ...]:
    """The IDs of a request's own records, in the order in which each was first saved. Read-only."""
    try:
        reads = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            found = reads.execute("SELECT id FROM nodes WHERE scope=? ORDER BY rowid", (task_id,)).fetchall()
        finally:
            reads.close()
    except sqlite3.DatabaseError:  # its message can quote a path
        raise UnknownTask from None
    return tuple(each for (each,) in found)


class SqliteTaskGraph:
    """One task's view. It reads through the confined connection and writes its own scope only."""

    def __init__(
        self,
        reads: sqlite3.Connection,
        writes: sqlite3.Connection,
        queries: Mapping[str, str],
        task_id: str,
        employee_id: str,
    ) -> None:
        self._reads = reads
        self._writes = writes
        self._queries = queries
        self._task_id = task_id
        self._employee_id = employee_id

    def node(self, node_id: str) -> Node:
        row = self._reads.execute(_NODE, (node_id,)).fetchone()
        if row is None:
            raise UnknownNode(node_id)
        return Node(id=row[0], type=row[1], props=json.loads(row[2]), raw=row[3])

    def query[RowT: Shape](self, query: Query[RowT]) -> tuple[RowT, ...]:
        if query.name not in self._queries:
            raise QueryNotBuilt(query.name)
        bind: Callable[[Any], dict[str, Value]] = _BINDINGS.get(type(query), _own_fields)
        bound = {**bind(query), "task": self._task_id, "employee": self._employee_id}
        cursor = self._reads.execute(self._queries[query.name], bound)
        columns = [column[0] for column in cursor.description]
        row_type = _row_type(query)
        # Through JSON, so a date column is read as a date. A row that does not fit raises ContractError.
        rows = [
            row_type.model_validate_json(json.dumps(dict(zip(columns, row, strict=True)))) for row in cursor
        ]
        return tuple(rows)  # type: ignore[arg-type]  # the row type is read from the question at run time

    def put_node(self, node: Node) -> None:
        _put(self._writes, self._task_id, node)

    def put_edge(self, edge: Edge) -> None:
        if edge.type == "STATES" and not self._may_state(edge):
            raise EdgeRefused(edge.type)
        _put(self._writes, self._task_id, edge)

    def _may_state(self, edge: Edge) -> bool:
        """Only the employee's own words make a work claim. What cannot be checked is refused."""
        try:
            if self.node(edge.dst).type != "WorkClaim":
                return True
            return self.node(edge.src).props.get("author_role") == "employee"
        except UnknownNode:
            return False


class SqliteGraphStore:
    def __init__(self, path: Path, queries: Mapping[str, str] | None = None) -> None:
        """`queries` is the catalogue of named statements. Left out, it is `queries.sql`."""
        self._path = path
        self._queries = named_statements(_sql("queries.sql")) if queries is None else dict(queries)
        self._readers: dict[str, sqlite3.Connection] = {}
        self._writer = sqlite3.connect(path, isolation_level=None)
        if self._writer.execute("SELECT 1 FROM sqlite_master WHERE name='nodes'").fetchone() is None:
            self._writer.executescript(_sql("schema.sql") + _sql("views.sql"))

    def put_reference(self, item: Node | Edge) -> None:
        _put(self._writer, _REF, item)

    def task(self, task_id: str, employee_id: str) -> SqliteTaskGraph:
        if task_id == _REF:
            raise ValueError("'ref' is the shared scope, not a task")
        if task_id not in self._readers:
            self._readers[task_id] = _open_confined(self._path, task_id)
        return SqliteTaskGraph(self._readers[task_id], self._writer, self._queries, task_id, employee_id)

    def export(self, task_id: str) -> str:
        return mermaid(picture(task_id, *saved_graph(self._path, task_id)))

    def close(self) -> None:
        for connection in (self._writer, *self._readers.values()):
            connection.close()
