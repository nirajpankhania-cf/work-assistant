"""The Timesheet agent (ARCHITECTURE.md §4.2 steps 3 to 5): what gather read, linked and put to the rules."""

import json
from collections.abc import Callable
from datetime import date

from pydantic import JsonValue

from core.agents.evidence import is_quoted_from, pick_project, pick_session, pick_shortened, read_answer
from core.contracts import (
    About,
    AnswerFact,
    Decision,
    Finding,
    Id,
    Proposal,
    Support,
    TimesheetDraft,
    TimesheetExtras,
    TimesheetFacts,
    TimesheetIntent,
    WorkClaim,
)
from core.names import Known, agreed
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import (
    ChargeCode,
    Node,
    OpenEntries,
    TaskGraph,
    TimesheetRow,
    TotalRow,
    TravelDayCode,
    UnknownNode,
    WeekTimesheet,
    WeekTotals,
)
from core.ports.model import ModelPort
from core.records import Answer, CalendarEvent, Project, Timesheet
from core.report.outcome import IN_FORCE
from workflows.timesheet.evidence import Found, found_for
from workflows.timesheet.kept import Kept
from workflows.timesheet.link import named_project, names_entry, shortened_project
from workflows.timesheet.rules import (
    InternalCodes,
    OpenEvent,
    Session,
    Stated,
    Week,
    answered,
    draft,
    session,
    settle,
)

TimesheetProposal = Proposal[TimesheetFacts, TimesheetDraft]


def specialist(
    policies: tuple[Id, ...], internal: InternalCodes
) -> Callable[[SpecialistInput], TimesheetProposal]:
    """`policies` are the IDs of the policies that govern a timesheet, as the caller read them."""

    def propose_week(given: SpecialistInput) -> TimesheetProposal:
        frame, graph = given.frame, given.graph
        assert isinstance(frame.intent, TimesheetIntent)
        monday = frame.intent.week_start
        kept = Kept(graph, frame.task_id)
        kept.decide(_governed(graph, frame.task_id, policies))
        if monday is None:  # nothing was read, and no week is guessed
            facts = TimesheetFacts(week_start=None, entries=(), confirmed_minutes=0, open_items=())
            return TimesheetProposal(facts=facts, decisions=tuple(kept.decided))
        sheets = graph.query(WeekTimesheet(week_start=monday))
        if sheets:
            week = _filed(kept, monday, sheets)
        else:
            week = _Work(kept, given.models, internal, monday, found_for(graph, frame.task_id)).week()
        ruling = settle(week)
        made = draft(ruling, frame.employee_id)
        return TimesheetProposal(
            facts=ruling.facts,
            draft=made,
            write_extras=TimesheetExtras() if made else None,
            needs=ruling.needs,
            blockers=ruling.blockers,
            findings=ruling.findings,
            decisions=tuple(kept.decided),
        )

    return propose_week


def _governed(graph: TaskGraph, task_id: Id, policies: tuple[Id, ...]) -> Decision:
    in_force = [each for each in policies if graph.node(each).props.get("status") == IN_FORCE]
    return Decision(
        decision_id=f"{task_id}:week:policies",
        rule="C1",
        claim="These policies govern the timesheet.",
        supported_by=tuple(Support(source_id=each, quote=None) for each in in_force),
    )


def _filed(kept: Kept, monday: date, sheets: tuple[TimesheetRow, ...]) -> Week:
    """A week with a timesheet reports the hours that were filed. The first is the one the outcome names."""
    first = sheets[0].timesheet_id
    kept.decide(
        Decision(
            decision_id=f"filed:{first}",
            rule="C10",
            claim=f"Timesheet {first} is already filed for this week.",
            supported_by=(Support(source_id=first, quote=None),),
        )
    )
    kept.withdraw_the_rest()
    sheet = Timesheet.model_validate_json(json.dumps(kept.graph.node(first).props))
    totals = tuple(TotalRow(day=each.day, code=each.code, minutes=each.minutes) for each in sheet.entries)
    return Week(week_start=monday, totals=totals, existing=sheets)


class _Work:
    """One week's work: the sessions the rules count, the entries they cover, and what is still open."""

    def __init__(
        self, kept: Kept, models: ModelPort, internal: InternalCodes, monday: date, found: Found
    ) -> None:
        self._kept, self._graph = kept, kept.graph
        self._models, self._internal, self._monday, self._found = models, internal, monday, found
        self._projects = [self._node(each, Project) for each in found.project_ids]
        self._stated: dict[Id, WorkClaim] = {}  # each claim that is counted
        self._unallocated = [_unread(each) for each in found.unread]

    def week(self) -> Week:
        self._count(self._found.claim_ids)
        self._link()
        self._read_answers()
        self._kept.withdraw_the_rest()  # before Q2b sums
        return Week(
            week_start=self._monday,
            totals=self._graph.query(WeekTotals()),
            open=self._open(),
            unallocated=tuple(self._unallocated),
        )

    # ---------- counting ----------
    def _count(self, claim_ids: tuple[Id, ...]) -> None:
        for claim_id in claim_ids:
            claim = self._node(claim_id, WorkClaim)
            made = session(self._charged(claim_id, claim), self._internal, self._monday)
            if isinstance(made, Session):
                self._stated[claim_id] = claim
                props: dict[str, JsonValue] = {"day": made.day.isoformat(), "code": made.code}
                props |= {"minutes": made.minutes, "category": made.category}
                self._kept.put(Node(id=_session_id(claim_id), type="Session", props=props))
                self._kept.decide(made.decision)
            elif made is not None:
                self._unallocated.append(made)

    def _charged(self, claim_id: Id, claim: WorkClaim) -> Stated:
        """The rows the rules charge by: the codes of the project meant, or of the trip."""
        if claim.category == "travel":
            return Stated(claim_id, claim, trips=self._graph.query(TravelDayCode(day=claim.day)))
        project_id = self._project_meant(claim) if claim.category == "project" else None
        if project_id is None:
            return Stated(claim_id, claim)
        return Stated(
            claim_id, claim, codes=self._graph.query(ChargeCode(project_id=project_id, day=claim.day))
        )

    def _project_meant(self, claim: WorkClaim) -> Id | None:
        """A name or alias by code, whole or in short, or else M6. None is never a guess."""
        words = self._words_for(claim)
        if named := self._named(words):
            return named
        names = [(each.name, *each.aliases, self._client_name(each)) for each in self._projects]
        index = pick_project(self._graph, self._models, words, names)
        if index is not None:
            return self._projects[index].project_id
        known = [
            Known(each.project_id, (each.name, *each.aliases), client=self._client_name(each))
            for each in self._projects
        ]

        def read_again() -> int | None:
            week = self._matched_by_code()
            return pick_shortened(self._graph, self._models, claim.span.quote, week=week, projects=names)

        return agreed(words, known, read_again)

    def _words_for(self, claim: WorkClaim) -> str:
        # A mention the source does not hold is a reader's own word for it.
        said = claim.project_mention or ""
        return said if is_quoted_from(said, self._kept.text(claim.span.source_id)) else claim.span.quote

    def _named(self, words: str) -> Id | None:
        clients = [self._client_name(each) for each in self._projects]
        return named_project(words, self._projects) or shortened_project(words, self._projects, clients)

    def _matched_by_code(self) -> list[tuple[str, int]]:
        """The project work of the week that code matched by its name, whole or in two words or more of it."""
        position = {each.project_id: index for index, each in enumerate(self._projects)}
        noted = [self._node(each, WorkClaim) for each in self._found.claim_ids]
        found = [
            (claim.span.quote, self._named(self._words_for(claim)))
            for claim in noted
            if claim.category == "project"
        ]
        return [(quote, position[project_id]) for quote, project_id in found if project_id]

    def _client_name(self, project: Project) -> str:
        return str(self._graph.node(project.client_id).props["name"])

    # ---------- linking ----------
    def _link(self) -> None:
        """C3. An entry that a counted claim names is the same session, so no question is asked about it.

        By code first, for every entry. M6 then sees only the claims that cover no entry yet. What an earlier
        run linked is linked again, or asked about.
        """
        waiting = [each for each in self._found.event_ids if self._may_be_covered(each)]
        linked: set[Id] = set()
        for find in (self._named_in, self._picked):
            for event_id in tuple(waiting):
                entry = self._node(event_id, CalendarEvent)
                free = [
                    claim_id
                    for claim_id, claim in self._stated.items()
                    if claim.day == entry.day and claim_id not in linked
                ]
                claim_id = find(entry, free)
                if claim_id is not None:
                    self._kept.link(event_id, _session_id(claim_id))
                    linked.add(claim_id)
                    waiting.remove(event_id)
        for event_id in waiting:
            if event_id in self._kept.ever_linked:
                self._reopen(event_id)

    def _may_be_covered(self, event_id: Id) -> bool:
        """No note closes a hold (C4), and what the employee said about an entry is never overruled."""
        is_open = event_id in {
            row.event_id for row in self._graph.query(OpenEntries(week_start=self._monday))
        }
        if self._graph.node(event_id).props.get("is_hold") or self._answer(event_id) is not None:
            return False
        return is_open or event_id in self._kept.ever_linked

    def _reopen(self, event_id: Id) -> None:
        """The old link is still in the graph. Q2a gives a hold whatever links it has."""
        node = self._graph.node(event_id)
        held: dict[str, JsonValue] = {**node.props, "is_hold": True}
        self._graph.put_node(Node(id=node.id, type=node.type, props=held, raw=node.raw))

    def _named_in(self, entry: CalendarEvent, free: list[Id]) -> Id | None:
        quotes = ((claim_id, self._stated[claim_id].span.quote) for claim_id in free)
        return next((claim_id for claim_id, quote in quotes if names_entry(quote, entry.title or "")), None)

    def _picked(self, entry: CalendarEvent, free: list[Id]) -> Id | None:
        slot = (entry.day, entry.start, entry.end, entry.title or "")
        index = pick_session(
            self._graph, self._models, slot, [self._stated[each].span.quote for each in free]
        )
        return None if index is None else free[index]

    # ---------- answers ----------
    def _read_answers(self) -> None:
        """M4, C4 and C6. What the employee said about each entry they were asked about."""
        for event_id in self._found.event_ids:
            answer = self._answer(event_id)
            if answer is None:
                continue
            about = About(type="event", id=event_id)
            read = read_answer(graph=self._graph, models=self._models, answer=answer, about=about)
            if read.unread:  # part of the answer is in no fact, so its time may be missing
                self._unallocated.append(_unread(answer.answer_id))
            if read.disposition == "work":
                self._count(read.claim_ids)
            for fact in _settling(read.facts, read.disposition):
                made = answered(fact)
                if made is not None and made.decision is not None:
                    self._kept.decide(made.decision)

    def _answer(self, event_id: Id) -> Answer | None:
        try:
            pointer = self._graph.node(answer_pointer(About(type="event", id=event_id)))
        except UnknownNode:
            return None
        told = self._graph.node(str(pointer.props["answer_id"]))
        return Answer(answer_id=told.id, text=str(told.props["text"]))

    # ---------- what the rules are given ----------
    def _open(self) -> tuple[OpenEvent, ...]:
        rows = self._graph.query(OpenEntries(week_start=self._monday))
        entries = [self._node(row.event_id, CalendarEvent) for row in rows]
        return tuple(
            OpenEvent(
                event_id=each.event_id,
                day=each.day,
                start=each.start,
                end=each.end,
                is_hold=bool(self._graph.node(each.event_id).props.get("is_hold")),
                # An unread source may cover the entry, and it keeps the week unsent whatever the answer is.
                asked=bool(self._found.unread) or self._answer(each.event_id) is not None,
            )
            for each in entries
        )

    def _node[RecordT: (Project, WorkClaim, CalendarEvent)](
        self, node_id: Id, shape: type[RecordT]
    ) -> RecordT:
        return shape.model_validate_json(json.dumps(self._graph.node(node_id).props))


def _settling(facts: tuple[AnswerFact, ...], disposition: str | None) -> tuple[AnswerFact, ...]:
    """The facts, or one that settles nothing when they disagree (C6)."""
    if disposition != "undecided" or not facts:
        return facts
    return (AnswerFact(about=facts[0].about, disposition="undecided", span=facts[0].span),)


def _unread(source_id: Id) -> Finding:
    """Work the source states and no claim holds. The week waits, because its time would be missing."""
    return Finding(
        finding_id=f"code_unresolved:{source_id}",
        agent="timesheet",
        kind="code_unresolved",
        subject_id=source_id,
        support=(source_id,),
    )


def _session_id(claim_id: Id) -> Id:
    return f"session:{claim_id}"
