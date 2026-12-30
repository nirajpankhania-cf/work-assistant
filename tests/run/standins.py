"""Stand-ins for what is not built, for tests only: the Router's request frame (M1), a Timesheet plug-in whose
specialist returns the proposal worked in examples/worked-task.json, the policy numbers and the models.

The Evidence agent is not built either, so the specialist here reads no claim. It asks the one question the
worked example asks, and when the answer is in the graph it returns the worked draft and cites what the
worked example cites, as far as the graph holds the quoted text.
"""

import json
from collections.abc import Mapping
from datetime import date, datetime, time
from typing import Any

from core import contracts as c
from core.agents.router import Framed
from core.orchestration.registry import ActionRow, EvidenceRead, SpecialistInput, WorkflowSpec
from core.ports.graph_store import Edge, Node, TaskGraph, UnknownNode
from core.ports.model import ModelCall, ModelFailure, ModelReply
from core.run.task import Agents
from tests.contracts.support import ROOT

WORKED: dict[str, Any] = json.loads((ROOT / "examples/worked-task.json").read_text(encoding="utf-8"))
TASK: dict[str, Any] = WORKED["task"]  # as the queue gives it
_ASKED = WORKED["steps"][2]["questions"][0]
ANSWER_ID: str = _ASKED["answer"]["answer_id"]
HOLD_EVENT: str = _ASKED["about"].split(":")[1]
DRAFT = c.TimesheetDraft.model_validate_json(json.dumps(WORKED["steps"][3]["draft"]))
FACTS = c.TimesheetFacts.model_validate_json(json.dumps(WORKED["submission"]["facts"]))
ON = date.fromisoformat(TASK["received_at"][:10])  # the day the run works for
Timesheet = c.Proposal[c.TimesheetFacts, c.TimesheetDraft]


def frame(task: Mapping[str, Any]) -> c.RequestFrame:
    return c.RequestFrame(
        task_id=task["task_id"],
        employee_id=task["employee_id"],
        received_at=datetime.fromisoformat(task["received_at"]),
        as_of=ON,
        intent=c.TimesheetIntent(week_start=DRAFT.week_start),
    )


def not_covered(task: Mapping[str, Any]) -> c.RequestFrame:
    return c.RequestFrame.model_validate({**frame(task).model_dump(), "unsupported": "out_of_scope"})


def _cite(graph: TaskGraph) -> tuple[str, ...]:
    """One Decision for each citation of the worked example whose quote the graph holds.

    A third-party message has no text past the airlock, so a quote from one is never stored here.
    """
    made: list[str] = []
    for index, cited in enumerate(WORKED["submission"]["citations"]):
        try:
            text = graph.node(cited["source_id"]).raw
        except UnknownNode:
            continue
        if text is None or cited["quote"] not in text:
            continue
        decision = f"DEC-{index + 1}"
        graph.put_node(Node(id=decision, type="Decision", props={"claim": cited["claim"]}))
        graph.put_edge(
            Edge(src=decision, type="SUPPORTED_BY", dst=cited["source_id"], props={"quote": cited["quote"]})
        )
        made.append(decision)
    return tuple(made)


def _need(graph: TaskGraph) -> c.QuestionNeed:
    event = graph.node(HOLD_EVENT).props
    times = tuple((name, str(event[name])) for name in ("event_id", "day", "start", "end"))
    about = c.About(type="event", id=HOLD_EVENT)
    return c.QuestionNeed(about=about, reason="hold", field="unallocated_time", template_vars=times)


def worked_proposal(given: SpecialistInput, draft: c.TimesheetDraft = DRAFT) -> Timesheet:
    try:
        given.graph.node(ANSWER_ID)
    except UnknownNode:
        nothing_yet = c.TimesheetFacts(
            week_start=DRAFT.week_start, entries=(), confirmed_minutes=0, open_items=(HOLD_EVENT,)
        )
        return Timesheet(facts=nothing_yet, needs=(_need(given.graph),))
    return Timesheet(facts=FACTS, draft=draft, write_extras=c.TimesheetExtras(), decisions=_cite(given.graph))


def _no_brief(_route: c.RouteDecision, _proposal: Any, _state: str) -> c.MessageBrief:
    raise AssertionError("the Messenger is not built, so no brief is asked for")


def spec(specialist: Any = worked_proposal) -> WorkflowSpec[c.TimesheetFacts, c.TimesheetDraft]:
    own = "/v1/employees/{id}"
    return WorkflowSpec(
        name="timesheet",
        intent_schema=c.TimesheetIntent,
        facts_schema=c.TimesheetFacts,
        draft_schema=c.TimesheetDraft,
        material_fields=frozenset({"employee_id", "week_start", "entries"}),
        evidence_plan=(
            EvidenceRead(route=f"{own}/calendar", window="request_week"),  # type: ignore[arg-type]
            EvidenceRead(route=f"{own}/notes", window="request_week"),  # type: ignore[arg-type]
            EvidenceRead(route=f"{own}/messages", window="request_week"),  # type: ignore[arg-type]
        ),
        get_allowlist=frozenset(),
        specialist=specialist,
        write_kinds=frozenset({"timesheet_create"}),
        action_rows=(
            ActionRow(when=lambda p: p.draft is not None, action="submit", reason="confirmed", states=()),
        ),
        decline_map={},
        brief_builder=_no_brief,
        message_templates={},
        required_evidence=(frozenset({"Policy"}), frozenset({"Note", "Message", "Answer"})),
    )


class NoModel:
    def ask[OutputT: c.Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        raise ModelFailure(call.call_id, "not_configured")


POLICY = c.PolicyParams(
    limit_usd_by_tier=((1, 500),),
    same_day_departure_from=time(12, 0),
    same_day_return_until=time(16, 0),
    arrival_buffer_minutes=120,
    departure_buffer_minutes=90,
    service_desk_queue="service-desk",
)


def agents(specialist: Any = worked_proposal, framer: Any = frame) -> Agents:
    return Agents(
        frame=lambda task: Framed(framer(task)),
        specs={"timesheet": spec(specialist)},
        policy=POLICY,
        models=NoModel(),
    )
