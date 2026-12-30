"""The IT plug-in as the kernel loads it."""

import pytest

from core import contracts as c
from core.orchestration.registry import WorkflowSpec, load_specs
from workflows.it.proposal import ITProposal
from workflows.it.spec import TEMPLATES, it_spec


def _spec() -> WorkflowSpec[c.ITFacts, c.ITDraft]:
    return it_spec(("POL-NOW",), lambda *_: None)


def test_it_spec_is_accepted_by_the_kernel() -> None:
    assert list(load_specs([_spec()])) == ["it"]


@pytest.mark.parametrize("template", TEMPLATES.values(), ids=["/".join(key) for key in TEMPLATES])
def test_every_template_is_long_enough_for_the_output_contract(template: str) -> None:
    assert len(template.format(resource="R")) >= 120


def test_brief_names_the_resource_it_is_about() -> None:
    facts = c.ITFacts(
        resource_id="RES-L", access_level="edit", ticket_type="none", queue="", existing_ticket=""
    )
    route = c.RouteDecision(action="no_action", reason="already_held")

    brief = _spec().brief_builder(route, ITProposal(facts=facts), "no_request")

    assert [(slot.slot, slot.phrase) for slot in brief.slots] == [("resource", "RES-L")]


@pytest.mark.parametrize("key", TEMPLATES, ids=["/".join(key) for key in TEMPLATES])
def test_every_template_asks_only_for_what_its_brief_gives(key: tuple[c.Action, str]) -> None:
    facts = c.ITFacts(
        resource_id="RES-L", access_level="edit", ticket_type="incident", queue="Desk", existing_ticket=""
    )
    route = c.RouteDecision(action="clarify", reason="record_unresolved")
    brief = _spec().brief_builder(route, ITProposal(facts=facts), key[1])

    assert TEMPLATES[key].format(**{slot.slot: slot.phrase for slot in brief.slots})


def test_submitted_request_message_says_who_decides_and_that_nothing_is_granted() -> None:
    text = TEMPLATES["submit", "pending_owner_approval"].format(resource="the Atlas board")

    assert text == (
        "I raised the request you confirmed for access to the Atlas board. It is waiting for approval from "
        "the owner of that resource, who decides next. Nothing has been granted yet."
    )
