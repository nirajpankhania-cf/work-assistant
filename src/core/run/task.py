"""One task, from its queue record to its outcome (ARCHITECTURE.md §4.1): the composition root for a task.

`run_task` builds the gateway, the journal, the graph store and its builder, the Liaison, the write boundary
and the Reporter, and runs the task graph over the node bodies below. What the kernel does not build is
handed in as `Agents`: the Router's reading of the request, the plug-ins, the policy numbers and the models.

What a node hands the next is in the graph store, and TaskState holds its ID. What stopped a task is held
here, in memory, until `route` reads it: TaskState has no field for it.
"""

import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, cast

from pydantic import JsonValue, TypeAdapter, ValidationError

from core.agents.liaison import Liaison
from core.agents.router import nearest_workflow, pick_policy
from core.agents.submitter import list_records, still_quoted
from core.contracts import (
    About,
    Agent,
    Confirmation,
    ContractError,
    Draft,
    NodeError,
    PolicyParams,
    Proposal,
    RequestFrame,
    RouteDecision,
    SealedDraft,
    TimesheetIntent,
    Workflow,
    WriteKind,
    WriteResult,
)
from core.gateway.client import TaskGateway
from core.graph.build import GraphBuilder, ReadFailed, Source
from core.graph.sqlite_store import SqliteGraphStore
from core.guards.preflight import Estimate, Refused, check_and_seal
from core.journal import Journal, NotConfirmed, open_journal
from core.orchestration.graph import Bodies, TaskGraphBuilder, Update, run_to_end, task_graph
from core.orchestration.handover import Evidence, answer_pointer
from core.orchestration.registry import EvidenceRead, SpecialistInput, WorkflowSpec
from core.orchestration.state import StateId, TaskState
from core.ports.employee_channel import Confirmed, DeclineReply, EmployeeChannel
from core.ports.graph_store import Edge, Node, TaskGraph, UnknownNode
from core.ports.model import ModelPort
from core.ports.service import GetRoute, ServiceFailure
from core.ports.telemetry import Span
from core.records import Answer
from core.report import wording
from core.report.message import told
from core.report.outcome import Ended, Report, Reporter
from core.router.decide import Event, NotCovered, WriteEnded, became_incident, decide, first_action
from core.router.outside import outside_policies
from core.run import guard_spans
from core.run.deadline import Deadline, ModelsUntil
from core.run.queue import has_a_cut
from core.telemetry.tracing import Tracing
from core.write_boundary import WriteBoundary, boundary_for

Received = Mapping[str, Any]
GRAPH_FILE = "graph.sqlite"
# Where the graph is. The journal says what the world was told (rule 9).
CHECKPOINT_FILE = "checkpoints.sqlite"
_STATE_ID: TypeAdapter[str] = TypeAdapter(StateId)
# The agent whose handle a plug-in's specialist reads through (§2.3).
_SPECIALISTS: Mapping[Workflow, Agent] = {"timesheet": "timesheet", "travel": "travel", "it": "access"}
_SOURCES: Mapping[GetRoute, Source] = {
    "/v1/employees/{id}/calendar": "calendar",
    "/v1/employees/{id}/notes": "notes",
    "/v1/employees/{id}/messages": "messages",
}
_WORKFLOW_OF: Mapping[WriteKind, Workflow] = {
    "timesheet_create": "timesheet",
    "travel_create": "travel",
    "travel_amend": "travel",
    "ticket_create": "it",
    "ticket_comment": "it",
}


@dataclass(frozen=True, slots=True)
class Agents:
    """What the kernel is handed and does not build."""

    frame: Callable[[Received], RequestFrame]  # the Router's reading of the request (M1)
    specs: Mapping[Workflow, WorkflowSpec[Any, Any]]  # as `load_specs` returned them
    policy: PolicyParams  # the Router's reading of the policies in force (M8)
    models: ModelPort
    evidence: Mapping[Workflow, Evidence] = field(
        default_factory=dict
    )  # run by `gather`, after its own reads
    estimate: Estimate | None = None  # the Travel plug-in's rule, which preflight is owed (D-40)
    served_policies: Mapping[str, str] = field(default_factory=dict)  # each text as served, by policy ID


@dataclass(frozen=True, slots=True)
class Settings:
    service_url: str
    state_folder: Path
    on: date  # the day the run works for. A policy that takes effect after it is not in force (D-43).
    writes_enabled: bool
    now: Callable[[], datetime]
    wait: Callable[[int], None]
    run_attempt: int = 1
    connect: Callable[[str, str, str], TaskGateway] = TaskGateway
    deadline: Deadline | None = None  # of this task. None: no limit.
    tracing: Tracing = field(default_factory=Tracing)  # writes the trace file of each task (§7.2)


def run_task(task: Received, agents: Agents, settings: Settings) -> Report:
    """Runs one task to its one outcome. `task` is the request as the queue gave it."""
    with task_run(task, agents, settings) as running:
        report = running.run(running.graph())
        outcome = report.outcome
        running.span.set(
            {
                "assistant.workflow": outcome.workflow,
                "assistant.action": outcome.action,
                "assistant.workflow_state": outcome.workflow_state,
                "assistant.receipt_ref": outcome.receipt_ref,
                "assistant.run_attempt": settings.run_attempt,
            }
        )
        if running.reason is not None:  # a task whose graph broke has no route, and so no reason
            running.span.set({"assistant.reason": running.reason})
        return report


@contextmanager
def task_run(task: Received, agents: Agents, settings: Settings) -> Iterator["TaskRun"]:
    """The parts of one task, held open for one run of its graph, inside the span of the task."""
    task_id, employee_id = str(task["task_id"]), str(task["employee_id"])
    gateway = settings.connect(settings.service_url, task_id, employee_id)
    gateway.telemetry = settings.tracing
    # The journal first: one made in a folder that already holds a file takes no write intent.
    journal = open_journal(settings.state_folder)
    store = SqliteGraphStore(settings.state_folder / GRAPH_FILE)
    traced = settings.tracing.task(settings.state_folder, task_id, settings.run_attempt, gateway.register)
    try:
        with traced as span:
            saved: object = None
            with suppress(Exception):  # none was saved, or the file cannot be read, which ends in the graph
                saved = store.task(task_id, employee_id).node(task_id).props.get("utterance")
            # Before M1. From here on, nothing reads the text as the queue gave it.
            checked = gateway.checked_request(task, saved)
            yield TaskRun(checked, agents, settings, gateway, journal, store, span)
    finally:
        store.close()
        journal.close()


class TaskRun:
    """The parts of one task, and what its nodes do with them."""

    def __init__(
        self,
        task: Received,
        agents: Agents,
        settings: Settings,
        gateway: TaskGateway,
        journal: Journal,
        store: SqliteGraphStore,
        span: Span,
    ) -> None:
        self.span = span  # of the whole task
        self._record, self._agents, self._on = task, agents, settings.on
        self._start = TaskState(
            task_id=str(task["task_id"]),
            employee_id=str(task["employee_id"]),
            run_attempt=settings.run_attempt,
        )
        self._checkpoints = settings.state_folder / CHECKPOINT_FILE
        self._task_id, self._employee_id = str(task["task_id"]), str(task["employee_id"])
        self._gateway, self._journal = gateway, journal
        self.register, self._tracing = gateway.register, settings.tracing
        self._deadline = settings.deadline
        self._models: ModelPort = agents.models
        if settings.deadline is not None:
            self._models = ModelsUntil(agents.models, settings.deadline)
        self._graph: TaskGraph = store.task(self._task_id, self._employee_id)
        # The policy routes are the Router's alone (§2.3), so the builder reads them through its handle.
        self._builder = GraphBuilder(
            gateway.client("evidence"),
            store,
            self._task_id,
            self._employee_id,
            policy_reader=gateway.client("router"),
        )
        self._boundary: WriteBoundary = boundary_for(
            gateway, journal, writes_enabled=settings.writes_enabled, now=settings.now, wait=settings.wait
        )
        self._reporter = Reporter(
            self._graph,
            journal.for_drafts(),
            gateway.client("reporter"),
            register=gateway.register,
            request_was_cut=has_a_cut(task),
        )
        # The outcome of a request that was never framed needs a workflow, and only its words name one.
        self._nearest = nearest_workflow(str(task.get("utterance", "")))
        self._framed_here = False  # so whatever was read for the task, this process read it
        self._loaded = False  # the gateway of this process has made the task's reads
        self._stopped: Event = None  # what stopped the task, for `route`
        self._write: WriteResult | None = None
        self.reported: Report | None = None
        self.reason: str | None = None  # why the task ended as it did, for its trace

    def bodies(self) -> Bodies:
        return Bodies(
            frame=self._frame,
            gather=self._gather,
            specialist=self._specialist,
            ask=self._ask,
            route=self._route,
            preflight=self._preflight,
            confirm=self._confirm,
            submit=self._submit,
            verify=_nothing_yet,
            message=_nothing_yet,
            report=self._report,
        )

    def graph(self, bodies: Bodies | None = None) -> TaskGraphBuilder:
        return task_graph(
            bodies or self.bodies(),
            is_confirmed=self._is_confirmed,
            is_late=self._is_late,
            telemetry=self._tracing,
        )

    def run(self, graph: TaskGraphBuilder) -> Report:
        """Runs the graph to the task's one outcome, whatever the graph does."""
        # The framework's own failures: its step limit, or a checkpoint file it cannot use.
        with suppress(Exception):
            run_to_end(graph, self._checkpoints, self._start)
        if self.reported is not None:
            return self.reported
        if not self._loaded:
            self._gateway.register.lose()  # an earlier process may have stored what this one never read
        workflow, write = self._nearest, self._write
        with suppress(Exception):  # the outcome does not depend on a journal that cannot be read
            if (receipt := self._receipt()) and (kind := self._sealed_kind()):
                workflow, write = _WORKFLOW_OF[kind], receipt
        failed = NodeError(node="graph", kind="bug")
        ended = Ended(self._task_id, self._employee_id, workflow, (), write=write, error=failed)
        return self._reported(ended)

    # ---------- the nodes ----------
    def _frame(self, _state: TaskState) -> Update:
        self._framed_here = True
        frame = self._agents.frame(self._record)
        if (frame.task_id, frame.employee_id) != (self._task_id, self._employee_id):
            raise ContractError("a frame of another task")  # both come from the queue record, never a model
        frame_id = f"{self._task_id}:frame"
        self._graph.put_node(Node(id=frame_id, type="RequestFrame", props=frame.model_dump(mode="json")))
        # A finished thread that runs again still holds how it ended. That is never what this frame says.
        ended: dict[str, object] = {"action": None, "reason": None}
        update = {**ended, "workflow": frame.intent.workflow, "frame_id": frame_id}
        if frame.unsupported is not None:
            self._stopped = NotCovered(unclear=frame.unsupported == "unclear")
            # An intent is written before the request goes out, so an earlier run may have sent it.
            sent = self._sealed_kind() if self._journal.reader().write_intent_for(self._task_id) else None
            if sent and frame.unsupported == "unclear":  # asked to say it again, they could make a second one
                self._stopped = WriteEnded(kind=sent, result=WriteResult(status="uncertain"))
            said = decide((), None, self._stopped)
            update |= {"action": said.action, "reason": said.reason}  # the edge to `route` reads this
            if sent is None:
                update["proposal_id"] = None  # of a lost run, and nothing is read to check it
            if frame.unsupported == "out_of_scope":
                with suppress(Exception):  # with no policy named, it is still a request to do nothing with
                    self._cite_policies()
        return update

    def _cite_policies(self) -> None:
        """No plug-in works on a request outside the pilot, so the kernel cites its policies (D-74).

        The pick is saved before it is cited. A step that runs again writes the same Decision and edges, and
        each is stored once, so a citation that stopped part way is finished.
        """
        if not (policy_ids := self._picked_policies()):
            return
        self._builder.load_reference(self._on)
        decision = f"{self._task_id}:frame:policies"
        props: dict[str, JsonValue] = {"claim": "These policies govern the request."}
        self._graph.put_node(Node(id=decision, type="Decision", props=props))
        # The ruling policy first: if the writes stop part way, the general one must not stand alone.
        for policy_id in policy_ids:
            self._graph.put_edge(Edge(src=decision, type="SUPPORTED_BY", dst=policy_id))

    def _picked_policies(self) -> list[str]:
        """The policies to cite, the ruling one first. Empty: none.

        A saved pick asks no reader again. It is dropped when one of its policies is no longer served.
        """
        saved = f"{self._task_id}:frame:pick"
        served = outside_policies(self._agents.served_policies, self._on)
        with suppress(UnknownNode):
            picked = cast(list[str], self._graph.node(saved).props["policy_ids"])
            still = {*served.for_every_request, *(each.policy_id for each in served.ruling)}
            return picked if still.issuperset(picked) else []
        if not (served.for_every_request and served.ruling):
            return []  # nothing could be named, so no reader is asked
        listed = [(each.title, each.text) for each in served.ruling]
        pick = pick_policy(str(self._record["utterance"]), listed, self._models)
        if pick is None:
            return []
        policy_ids = [served.ruling[pick].policy_id, *served.for_every_request]
        self._graph.put_node(Node(id=saved, type="Finding", props={"policy_ids": list(policy_ids)}))
        return policy_ids

    def _gather(self, state: TaskState) -> Update:
        if self._loaded:  # after a question: the answer is in the graph, and nothing else has changed
            return {}
        reference = _read(self._builder.load_reference(self._on))
        _read(self._builder.load_task(self._record, reference))
        spec, frame = self._spec(state), self._frame_of(state)
        for first, last, sources in _windows(frame, spec.evidence_plan):
            _read(self._builder.load_window(first, last, sources))
        if read := self._agents.evidence.get(spec.name):
            read(self._gateway.client("evidence"), self._builder, self._graph, frame)
        # SEAM (§4.1): the Evidence agent reads the loaded text into claims here (M2 to M5). It is not built.
        self._loaded = True
        return {}

    def _specialist(self, state: TaskState) -> Update:
        self._read_again(state)
        spec = self._spec(state)
        given = SpecialistInput(
            frame=self._frame_of(state),
            policy=self._agents.policy,
            graph=self._graph,
            service=self._gateway.client(_SPECIALISTS[spec.name]),
            models=self._models,
        )
        # Read again through the plug-in's own shapes: a proposal built around them stops here.
        proposal = _proposal_shape(spec).model_validate_json(spec.specialist(given).model_dump_json())
        proposal_id = f"{self._task_id}:proposal"
        self._graph.put_node(Node(id=proposal_id, type="Proposal", props=proposal.model_dump(mode="json")))
        answered = self._journal.reader().answer_for
        # A need whose answer is journaled is not asked again. If it is still a need, `route` ends the task.
        unasked = tuple(n.about.key for n in proposal.needs if answered(self._task_id, n.about) is None)
        return {"proposal_id": proposal_id, "need_ids": unasked}

    def _read_again(self, state: TaskState) -> None:
        """What an earlier process read (§4.1 rule 5). The register is never saved, so in a new process it is
        empty, and the gateway has listed no record. Raises what a failed read raises: nothing may be sent
        past an empty register."""
        nothing_was_read = state.frame_id is None or _said_by_frame(state) is not None
        if not (self._framed_here or self._loaded or nothing_was_read):
            self._gather(state)

    def _ask(self, state: TaskState) -> Update:
        self._read_again(state)
        line = _KeepsQuestions(self._gateway.channel())
        liaison = self._liaison(state, line)
        for need in (n for n in self._proposal_of(state).needs if n.about.key in state.need_ids):
            reply = liaison.ask(need)
            if not isinstance(reply, Answer):
                self._stopped = reply
                return {}  # the needs stay in the state, which is the stop
            told = {"answer_id": reply.answer_id, "about": need.about.key, "text": reply.text}
            self._graph.put_node(Node(id=reply.answer_id, type="Answer", props={**told}, raw=reply.text))
            pointer: dict[str, JsonValue] = {"answer_id": reply.answer_id}
            node_id = answer_pointer(need.about)
            if question := line.asked.get(need.about.key):
                pointer["question"] = question
            else:  # answered in an earlier process, which may have kept the wording
                with suppress(UnknownNode):
                    pointer = {**self._graph.node(node_id).props, **pointer}
            self._graph.put_node(Node(id=node_id, type="Finding", props=pointer))
        return {"need_ids": ()}

    def _route(self, state: TaskState) -> Update:
        spec = self._agents.specs.get(state.workflow) if state.workflow is not None else None
        rows = spec.action_rows if spec is not None else ()
        proposal = self._proposal_of(state) if state.proposal_id is not None else None
        stopped = self._landed() or self._stopped or _error_in(state)
        if stopped is None:  # said by `frame` in an earlier process
            stopped = _said_by_frame(state)
        if stopped is None and self._is_late():  # what is proposed may rest on a reading that was cut short
            stopped = NodeError(node="route", kind="timeout")
        first = None
        # Only on the pass before any stop: after one, the end is not a finding's doing.
        if stopped is None and proposal is not None:
            with suppress(Exception):  # what is kept for the trace never costs the request
                frame = self._frame_of(state)
                first = first_action(frame)
                if finding_id := became_incident(frame, proposal, answered=self._is_answered()):
                    guard_spans.became_incident(self._tracing, finding_id)
        return routed(decide(rows, proposal, stopped, first), stopped)

    def _preflight(self, state: TaskState) -> Update:
        proposal = self._proposal_of(state)
        shown = self._answered_draft()
        if shown and (shown.material, shown.write_extras) == (proposal.draft, proposal.write_extras):
            # An earlier process sealed it and the employee answered (§4.1 rule 4). A second copy of it could
            # not be shown, and the task would end as declined for the wrong reason.
            return {"sealed_id": in_state(shown.sealed_id)}
        self._read_again(state)
        if proposal.draft is None or proposal.write_extras is None:
            raise ContractError("a planned write with no draft")
        checked = check_and_seal(
            self._journal.for_drafts(),
            self._graph,
            self._task_id,
            proposal.draft,
            proposal.write_extras,
            self._agents.estimate,
            register=self._gateway.register,
        )
        guard_spans.preflight(self._tracing, checked)
        if isinstance(checked, Refused):
            self._stopped = checked
            return {"sealed_id": None}
        if checked.not_run:  # a check that did not run is not a pass (D-40). The sealed row is never shown.
            self._stopped = Refused(check=checked.not_run[0], field=None)
            return {"sealed_id": None}
        return {"sealed_id": in_state(checked.sealed.sealed_id)}

    def _confirm(self, state: TaskState) -> Update:
        sealed = self._sealed(state)
        if not self._loaded:  # a new process: its gateway would refuse the draft (D-46)
            reader = self._gateway.client("submitter")
            list_records(reader, sealed.material)
            still_quoted(reader, sealed)
        reply = self._liaison(state).confirm(sealed)
        guard_spans.confirmation(self._tracing, reply)
        if not isinstance(reply, Confirmation):
            self._stopped = reply
        return {}

    def _submit(self, _state: TaskState) -> Update:
        result = self._boundary.commit(self._task_id)  # the write does not read the state (§5.1)
        guard_spans.write_boundary(self._tracing, result)
        kind = self._sealed_kind()
        self._write = result
        self._stopped = (
            WriteEnded(kind=kind, result=result) if kind else NodeError(node="submit", kind="refused")
        )
        return {"write_status": result.status, "receipt_ref": result.record_id}

    def _report(self, state: TaskState) -> Update:
        try:
            self._read_again(state)
        except Exception:  # the last node ends the task with an outcome, whatever the reads do
            self._gateway.register.lose()
        self.reported, self.reason = self._reported(self._ended(state)), state.reason
        return {}

    # ---------- what the nodes share ----------
    def _reported(self, ended: Ended) -> Report:
        report = self._reporter.report(ended)
        drafted = ended.proposal is not None and ended.proposal.draft is not None
        guard_spans.citations(self._tracing, report, drafted=drafted)
        return report

    def _is_confirmed(self) -> bool:
        """The journal's word, by the task ID this process was given. The write boundary asks the same."""
        try:
            self._journal.reader().confirmed_draft(self._task_id)
        except NotConfirmed:
            return False
        return True

    def _is_answered(self) -> bool:
        """The employee answered a question about the request itself, in this process or an earlier one."""
        about = About(type="task", id=self._task_id)
        return self._journal.reader().answer_for(self._task_id, about) is not None

    def _answered_draft(self) -> SealedDraft | None:
        """The last draft sealed, if the employee said yes or no to it."""
        reader = self._journal.reader()
        for last in reader.sealed_drafts(self._task_id)[-1:]:
            if reader.confirmation_for(last.sealed_id) or reader.decline_for(last.sealed_id):
                return last
        return None

    def _receipt(self) -> WriteResult | None:
        """The journal's word that a record was written, whichever process wrote it."""
        return self._journal.reader().receipt_for(self._task_id)

    def _landed(self) -> WriteEnded | None:
        receipt, kind = self._receipt(), self._sealed_kind()
        return WriteEnded(kind=kind, result=receipt) if receipt and kind else None

    def _is_late(self) -> bool:
        """A task with a write intent is never late: its write may have landed, so it goes on to `submit`,
        which looks it up (§5.5)."""
        if self._deadline is None or not self._deadline.passed():
            return False
        return self._journal.reader().write_intent_for(self._task_id) is None

    def _ended(self, state: TaskState) -> Ended:
        workflow = state.workflow or self._nearest
        spec = self._agents.specs.get(workflow)
        route, error = _route_in(state), _error_in(state)
        proposal = self._proposal_of(state) if state.proposal_id is not None else None
        unclear = _said_by_frame(state) == NotCovered(unclear=True)  # its words need no plug-in
        return Ended(
            task_id=self._task_id,
            employee_id=self._employee_id,
            workflow=workflow,
            required_evidence=spec.required_evidence if spec is not None else (),
            route=route,
            proposal=proposal,
            write=self._receipt() or self._write,
            error=error,
            tell=partial(
                told, spec, route, proposal, error, names=self._names_of(proposal), register=self.register
            )
            if spec is not None or unclear
            else None,
        )

    def _names_of(self, proposal: Proposal[Any, Any] | None) -> Mapping[str, str]:
        """The words for the IDs of the facts, for the employee message alone."""
        return wording.names(proposal.facts, self._graph) if proposal is not None else {}

    def _spec(self, state: TaskState) -> WorkflowSpec[Any, Any]:
        if state.workflow is None:
            raise ContractError("no workflow in the state")
        return self._agents.specs[state.workflow]

    def _frame_of(self, state: TaskState) -> RequestFrame:
        return RequestFrame.model_validate_json(json.dumps(self._graph.node(state.frame_id or "").props))

    def _proposal_of(self, state: TaskState) -> Proposal[Any, Any]:
        props = self._graph.node(state.proposal_id or "").props
        return _proposal_shape(self._spec(state)).model_validate_json(json.dumps(props))

    def _liaison(self, state: TaskState, channel: EmployeeChannel | None = None) -> Liaison:
        decline_map = self._spec(state).decline_map
        return Liaison(
            self._task_id,
            self._journal.for_liaison(),
            channel or self._gateway.channel(),
            decline_map,
            register=self._gateway.register,
            words=lambda need: wording.asked(need, self._proposal_of(state).needs, self._graph),
        )

    def _sealed(self, state: TaskState) -> SealedDraft:
        drafts = self._journal.reader().sealed_drafts(self._task_id)
        [sealed] = [draft for draft in drafts if in_state(draft.sealed_id) == state.sealed_id]
        return sealed

    def _sealed_kind(self) -> WriteKind | None:
        """The kind of the draft the write was for: the confirmed one, or else the last one sealed."""
        reader = self._journal.reader()
        try:
            return reader.confirmed_draft(self._task_id).write_extras.kind
        except (NotConfirmed, ContractError):
            drafts = reader.sealed_drafts(self._task_id)
            return drafts[-1].write_extras.kind if drafts else None


class _KeepsQuestions:
    """The employee's channel, which also remembers the wording of each question that went out."""

    def __init__(self, channel: EmployeeChannel) -> None:
        self._channel = channel
        self.asked: dict[str, str] = {}  # by About.key

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        return self._channel.confirm(draft)

    def ask(self, about: About, question: str) -> Answer:
        self.asked[about.key] = question
        return self._channel.ask(about, question)  # the Liaison has scanned it


def _nothing_yet(_state: TaskState) -> Update:
    """`verify` and `message`. The Reporter reads the record's state inside `report` (D-41), and the message
    says that state, so it is filled there too (D-64)."""
    return {}


def routed(decision: RouteDecision, stopped: Event) -> Update:
    """What `route` writes. The write's status is written here too, so the edge out of `route` reads only
    what this update holds (D-48).

    A change is kept for the trace alone. One whose finding has an ID the state does not take is left out,
    because the state would refuse the whole update, and the request with it (D-89).
    """
    write = stopped.result if isinstance(stopped, WriteEnded) else None
    kept = _fits_the_state(decision.changed_by_finding)
    return {
        "action": decision.action,
        "reason": decision.reason,
        "missing": decision.missing,
        "changed_from": decision.changed_from if kept else None,
        "changed_by_finding": decision.changed_by_finding if kept else None,
        "write_status": write.status if write is not None else None,
        "receipt_ref": write.record_id if write is not None else None,
    }


def _fits_the_state(an_id: str | None) -> bool:
    try:
        _STATE_ID.validate_python(an_id)
    except ValidationError:
        return False
    return True


def _said_by_frame(state: TaskState) -> NotCovered | None:
    """What `frame` said of a request that no plug-in works on, read back from what it wrote.

    Every other `record_unresolved` follows a question, so its task has a proposal.
    """
    if state.reason == "unsupported":
        return NotCovered()
    if state.reason == "record_unresolved" and state.proposal_id is None:
        return NotCovered(unclear=True)
    return None


def in_state(sealed_id: str) -> str:
    """A sealed ID as TaskState takes it. Preflight builds `<task>/draft-<n>` and the state allows no `/`.
    Neither is ours to change, and a task ID holds neither character, so nothing is lost."""
    return sealed_id.replace("/", "|")


def _read[LoadedT](loaded: LoadedT | ReadFailed) -> LoadedT:
    if isinstance(loaded, ReadFailed):
        raise ServiceFailure(loaded.kind, loaded.retry_after)
    return loaded


def _windows(
    frame: RequestFrame, plan: tuple[EvidenceRead, ...]
) -> list[tuple[date, date, tuple[Source, ...]]]:
    """The days and the sources to read for this request (§3.2). The week of a timesheet is one window."""
    week = tuple(_SOURCES[read.route] for read in plan if read.window == "request_week")
    if any(read.window not in ("none", "request_week") for read in plan):
        raise NotImplementedError("a window the Evidence agent picks")
    if not week or not isinstance(frame.intent, TimesheetIntent) or frame.intent.week_start is None:
        return []
    return [(frame.intent.week_start, frame.intent.week_start + timedelta(days=6), week)]


def _proposal_shape(spec: WorkflowSpec[Any, Any]) -> type[Proposal[Any, Any]]:
    shape: type[Proposal[Any, Any]] = Proposal[spec.facts_schema, spec.draft_schema]  # type: ignore[name-defined]
    return shape


def _error_in(state: TaskState) -> NodeError | None:
    if state.error_node is None or state.error_kind is None:
        return None
    return NodeError(node=state.error_node, kind=state.error_kind, field=state.error_field)


def _route_in(state: TaskState) -> RouteDecision | None:
    if state.action is None or state.reason is None:
        return None
    try:
        return RouteDecision(
            action=state.action,
            reason=state.reason,
            missing=state.missing,
            changed_from=state.changed_from,
            changed_by_finding=state.changed_by_finding,
        )
    except ContractError:  # a state that no route of ours wrote
        return None
