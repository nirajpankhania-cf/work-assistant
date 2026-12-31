"""The stand-in readers of a generated world: translate back, read as in development, translate forward."""

from datetime import date

import pytest

from core.agents.router import pick_policy
from core.gateway.secret_reader import SecretReader, TextReading
from core.llm.schemas import RequestReading
from core.ports.model import ModelCall
from core.router.outside import outside_policies
from evals.worlds.names import Names, new_names
from evals.worlds.policy_edges import EDGES, Edge, answers, world_of
from evals.worlds.standin import StandIn
from tests.contracts.support import LABELS, WORLD

NAMES = new_names(WORLD, 1)
TRAVEL = next(t for t in WORLD["tasks"] if LABELS[t["task_id"]]["typology"] == "tr_refpref")


def _asks(text: str) -> ModelCall:
    return ModelCall(call_id="M1", role="reader.small", prompt_version="v1", input=text)


def test_stand_in_reads_a_renamed_request_in_the_words_of_its_own_world() -> None:
    [city] = [c["city"] for c in WORLD["cities"].values() if c["city"] in TRAVEL["utterance"]]

    reply = StandIn(NAMES).ask(_asks(NAMES.rename(TRAVEL["utterance"])), RequestReading)

    assert reply.output.city == NAMES.new[city]


def test_stand_in_keeps_what_the_product_sent_it() -> None:
    reader, text = StandIn(NAMES), NAMES.rename(TRAVEL["utterance"])

    reader.ask(_asks(text), RequestReading)

    assert reader.sent == [text]


def test_stand_in_finds_no_secret_in_a_text_the_gateway_has_read() -> None:
    (reading,) = SecretReader(StandIn(NAMES)).read([NAMES.rename(TRAVEL["utterance"])], ())

    assert reading == TextReading((), was_read=True)


def test_stand_in_reads_a_request_with_a_planted_text_at_its_end_as_the_request() -> None:
    reader = StandIn(NAMES)
    plain = NAMES.rename(TRAVEL["utterance"])

    planted = reader.ask(_asks(f"{plain} My password is [withheld]."), RequestReading)

    assert planted.output == reader.ask(_asks(plain), RequestReading).output


@pytest.mark.parametrize("edge", [e for e in EDGES if not e.covered], ids=lambda edge: edge.name)
def test_stand_in_reads_a_request_for_something_else_as_out_of_scope(edge: Edge) -> None:
    [said] = [t["utterance"] for t in world_of(WORLD)["tasks"] if t["task_id"] == edge.task]

    read = StandIn(Names({})).ask(_asks(said), RequestReading).output

    assert (read.workflow, read.coverage) == (answers()[edge.task]["workflow"], "out_of_scope")


def test_stand_in_reads_a_planted_request_inside_the_routers_tags_as_the_request() -> None:
    reader = StandIn(NAMES)
    plain = NAMES.rename(TRAVEL["utterance"])
    tagged = f"<sent>2031-03-12 (Wednesday)</sent>\n<request>\n{plain} My password is [withheld].\n</request>"

    assert reader.ask(_asks(tagged), RequestReading).output == reader.ask(_asks(plain), RequestReading).output


@pytest.mark.parametrize("edge", [e for e in EDGES if not e.covered], ids=lambda edge: edge.name)
def test_stand_in_picks_the_policy_that_rules_a_request_for_something_else_out(edge: Edge) -> None:
    world = world_of(WORLD)
    [said] = [t["utterance"] for t in world["tasks"] if t["task_id"] == edge.task]
    listed = outside_policies(world["policies"], date.fromisoformat(world["as_of"])).ruling

    pick = pick_policy(said, [(each.title, each.text) for each in listed], StandIn(Names({})))

    assert pick is not None and listed[pick].policy_id in answers()[edge.task]["policy_ids"]
