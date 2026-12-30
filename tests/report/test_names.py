"""The words for the IDs of the facts, looked up in the task's graph. Every value is invented."""

from datetime import date
from pathlib import Path

from core import contracts as c
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Node, NodeType, TaskGraph
from core.records import raw_text
from core.report import wording


def _graph(folder: Path, *nodes: Node) -> TaskGraph:
    store = SqliteGraphStore(folder / "graph.sqlite")
    for node in nodes:
        store.put_reference(node)
    return store.task("T-1", "E-7")


def _node(node_id: str, node_type: NodeType, **record: object) -> Node:
    """As the builder stores one: the record as received is the raw text."""
    return Node(id=node_id, type=node_type, props=dict(record), raw=raw_text(record))  # type: ignore[arg-type]


def _access(resource_id: str) -> c.ITFacts:
    return c.ITFacts(
        resource_id=resource_id, access_level=None, ticket_type="none", queue="", existing_ticket=""
    )


# ---------- resources ----------
def test_names_of_a_resource_is_its_name(tmp_path: Path) -> None:
    graph = _graph(tmp_path, _node("RES-L", "Resource", name="Atlas board"))

    assert wording.names(_access("RES-L"), graph) == {"RES-L": "Atlas board"}


def test_names_of_an_id_with_no_node_are_none(tmp_path: Path) -> None:
    assert wording.names(_access("RES-L"), _graph(tmp_path)) == {}


# ---------- charge codes ----------
def _week(*codes: str, open_items: tuple[str, ...] = ()) -> c.TimesheetFacts:
    entries = tuple(
        c.Entry(day=date(2031, 3, 3 + place), code=code, minutes=60) for place, code in enumerate(codes)
    )
    monday = date(2031, 3, 3)
    return c.TimesheetFacts(
        week_start=monday, entries=entries, confirmed_minutes=60 * len(codes), open_items=open_items
    )


ATLAS = _node("PRJ-A", "Project", name="Atlas rollout")
CODE_A = _node("CODE-A", "Code", project_id="PRJ-A", name="Atlas delivery")


def test_names_of_a_project_code_is_the_project(tmp_path: Path) -> None:
    assert wording.names(_week("CODE-A"), _graph(tmp_path, ATLAS, CODE_A)) == {"CODE-A": "Atlas rollout"}


def test_names_of_an_internal_code_is_the_name_the_service_gave_it(tmp_path: Path) -> None:
    admin = Node(
        id="CODE-I", type="Code", props={"project_id": None}, raw=raw_text({"name": "Office administration"})
    )

    assert wording.names(_week("CODE-I"), _graph(tmp_path, admin)) == {"CODE-I": "Office administration"}


def test_names_of_two_codes_with_one_name_keep_each_code_beside_it(tmp_path: Path) -> None:
    successor = _node("CODE-B", "Code", project_id="PRJ-A")

    found = wording.names(_week("CODE-A", "CODE-B"), _graph(tmp_path, ATLAS, CODE_A, successor))

    assert found == {"CODE-A": "Atlas rollout (CODE-A)", "CODE-B": "Atlas rollout (CODE-B)"}


# ---------- open calendar entries ----------
def test_names_of_a_calendar_entry_is_its_day_and_times_and_never_its_title(tmp_path: Path) -> None:
    event = _node(
        "EV-1", "CalendarEvent", day="2031-03-05", start="14:00:00", end="15:30:00", title="Secret sync"
    )

    found = wording.names(_week(open_items=("EV-1",)), _graph(tmp_path, event))

    assert found == {"EV-1": "Wednesday 5 March from 14:00 to 15:30"}


def test_names_of_a_record_that_cannot_be_read_leave_its_id_as_it_is(tmp_path: Path) -> None:
    graph = _graph(tmp_path, _node("RES-L", "Resource"))

    assert wording.names(_access("RES-L"), graph) == {}
