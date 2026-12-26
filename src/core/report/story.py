"""What happened to each request of a run, from its journal, its traces and its graph (D-71).

It only reads. Unlike the numbers in ops.py, a story holds the employee's own words, drafts and answers.
"""

from dataclasses import dataclass
from pathlib import Path

from core.contracts import About, SealedDraft, WriteResult
from core.graph.export import Picture, UnknownTask, picture
from core.graph.sqlite_store import saved_graph
from core.journal import JournalReader, only_reading
from core.ports.graph_store import Node
from core.report.ops import Line, Request, metrics_of, trace_of

GRAPH_FILE = "graph.sqlite"


@dataclass(frozen=True, slots=True)
class Question:
    about: str
    answer: str


@dataclass(frozen=True, slots=True)
class Shown:
    """A draft that was sealed to be shown to the employee, and the reply."""

    draft: SealedDraft
    reply: str


@dataclass(frozen=True, slots=True)
class Story:
    request: Request
    asked: str  # empty: there is no saved graph
    message: str
    questions: tuple[Question, ...]
    untold: int  # answers in the journal whose subject the graph does not hold
    drafts: tuple[Shown, ...]
    receipt: WriteResult | None
    trail: tuple[Line, ...]  # each step, call and model answer, in the order they started
    picture: Picture | None


def stories_of(state_folder: Path) -> tuple[Story, ...]:
    """Raises JournalUnread when no run left a journal in the folder."""
    requests = metrics_of(state_folder, {}).requests
    with only_reading(state_folder) as journal:
        return tuple(_story(journal, state_folder, request) for request in requests)


def _story(journal: JournalReader, state_folder: Path, request: Request) -> Story:
    task_id = request.task_id
    try:
        nodes, edges = saved_graph(state_folder / GRAPH_FILE, task_id)
        found = picture(task_id, nodes, edges)
    except UnknownTask:
        nodes, found = (), None
    questions = _questions(journal, task_id, nodes)
    stored = journal.outcome_for(task_id)
    return Story(
        request=request,
        asked=found.asked if found else "",
        message=stored.outcome.employee_message if stored else "",
        questions=questions,
        untold=journal.answer_count(task_id) - len(questions),
        drafts=tuple(Shown(draft, _reply(journal, draft)) for draft in journal.sealed_drafts(task_id)),
        receipt=journal.receipt_for(task_id),
        trail=tuple(sorted(trace_of(state_folder, task_id).lines, key=_place)),
        picture=found,
    )


def _questions(journal: JournalReader, task_id: str, nodes: tuple[Node, ...]) -> tuple[Question, ...]:
    """The journal finds an answer by its subject, so each subject that a question can have is looked up."""
    told = []
    for node in nodes:
        if node.type == "CalendarEvent":
            about, subject = About(type="event", id=node.id), _entry(node)
        elif node.id == task_id:
            about, subject = About(type="task", id=node.id), "The request itself"
        else:
            continue
        if answer := journal.answer_for(task_id, about):
            told.append(Question(subject, answer.text))
    return tuple(told)


def _entry(node: Node) -> str:
    title = "a private entry" if node.props.get("private") else node.props.get("title")
    return f"Calendar {node.id} {node.props.get('day')}: {title}"


def _reply(journal: JournalReader, draft: SealedDraft) -> str:
    if any(mismatch.sealed_id == draft.sealed_id for mismatch in journal.hash_mismatches(draft.task_id)):
        return "The service confirmed another draft, so nothing may be sent"
    if yes := journal.confirmation_for(draft.sealed_id):
        return f"Confirmed by the employee. Reference {yes.confirmation_id}"
    if no := journal.decline_for(draft.sealed_id):
        fields = f" ({', '.join(no.fields)})" if no.fields else ""
        return f"Declined by the employee: {no.reading}{fields}".replace("_", " ")
    return "No reply is recorded"


def _place(line: Line) -> tuple[int, ...]:
    """The number of a span is given when it starts, so a step comes before the calls it makes."""
    return tuple(int(part) for part in line.id.split("."))
