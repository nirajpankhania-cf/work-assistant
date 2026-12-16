"""The ports and their two stubs."""

import json
import re
from datetime import date

import pytest

from core import contracts as c
from core.ports import graph_store as g
from core.ports import model as m
from core.ports import service as s
from tests.contracts.support import ROOT, WORLD, service_raw
from tests.fakes import InMemoryGraphStore, NoRecordedAnswer, ReplayModel

API = (ROOT / "docs/API.md").read_text(encoding="utf-8")
DAY = date(2030, 1, 7)


# ---------- service ----------
def test_read_routes_are_exactly_the_documented_get_routes() -> None:
    found = set(re.findall(r"GET (/[^\s`?]+)", API))
    documented = {re.sub(r"\{[a-z_]+\}", "{id}", path) for path in found}

    assert {re.sub(r"\{[a-z_]+\}", "{id}", route) for route in s.GET_ROUTES} == documented


def test_write_routes_are_exactly_the_documented_writes() -> None:
    section = API.split("## Write (systems of record)")[1].split("## Operations")[0]

    assert set(s.WRITE_ROUTES.values()) == set(re.findall(r"POST (/[^\s`]+)", section))


def test_every_kind_of_write_has_a_route() -> None:
    assert set(s.WRITE_ROUTES) == set(c.WriteKind.__args__)  # type: ignore[attr-defined]


def test_read_of_a_write_only_route_is_refused() -> None:
    with pytest.raises(c.ContractError):
        s.ServiceRead.model_validate({"route": "/v1/confirmations"})


# ---------- graph store ----------
def test_stored_record_returns_the_same_raw_text_for_every_record() -> None:
    store = InMemoryGraphStore()
    records = {
        i: rec for kind in ("notes", "codes", "resources", "tickets") for i, rec in WORLD[kind].items()
    }
    for record_id, record in records.items():
        store.put_reference(g.Node(id=record_id, type="Note", raw=service_raw(record)))

    reader = store.task("T-1", "E-1")

    assert {i: reader.node(i).raw for i in records} == {i: service_raw(rec) for i, rec in records.items()}


def test_node_of_another_task_is_not_visible() -> None:
    store = InMemoryGraphStore()
    store.task("T-1", "E-1").put_node(g.Node(id="N-1", type="Note"))

    with pytest.raises(g.UnknownNode):
        store.task("T-2", "E-1").node("N-1")


def test_scripted_query_returns_its_typed_rows() -> None:
    query = g.OwnerQueue(resource_id="R-1", request_date=DAY)
    row = g.OwnerRow(queue="Platform", owner_id="E-9")
    store = InMemoryGraphStore({query: (row,)})

    rows = store.task("T-1", "E-1").query(query)

    assert rows[0].queue == "Platform"


def test_query_without_a_script_fails_loudly() -> None:
    with pytest.raises(NoRecordedAnswer):
        InMemoryGraphStore().task("T-1", "E-1").query(g.TaskCitations())


def test_queries_cover_the_documented_names() -> None:
    names = {query.name for query in g.ALL_QUERIES}

    assert names == {
        "Q1",
        "Q1b",
        "Q2a",
        "Q2b",
        "Q3",
        "Q4",
        "Q5_ticket",
        "Q5_trip",
        "Q5_timesheet",
        "Q6",
        "Q7",
    }


# ---------- model ----------
CALL = m.ModelCall(call_id="M3", role="reader.mid", prompt_version="1", input="Invented message")


def test_replayed_reply_is_validated_into_the_asked_shape() -> None:
    recorded = json.dumps({"source_id": "N-1", "quote": "two hours"})
    model = ReplayModel({CALL: recorded})

    assert model.ask(CALL, c.Span).output == c.Span(source_id="N-1", quote="two hours")


def test_replayed_reply_that_does_not_fit_is_a_schema_failure() -> None:
    with pytest.raises(m.ModelFailure) as caught:
        ReplayModel({CALL: '{"source_id": 1}'}).ask(CALL, c.Span)

    assert caught.value.kind == "bad_schema"


def test_call_that_was_not_recorded_fails_loudly() -> None:
    with pytest.raises(NoRecordedAnswer):
        ReplayModel({}).ask(CALL, c.Span)


def test_failure_of_an_unrecorded_call_does_not_repeat_the_input() -> None:
    with pytest.raises(NoRecordedAnswer) as caught:
        ReplayModel({}).ask(CALL, c.Span)

    assert "Invented message" not in str(caught.value)
