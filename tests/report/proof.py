"""The proof harness: the Reporter's outcomes for the 44 development requests, scored by the assessors'
checker.

The harness plays every part the Reporter needs that is not built yet. It builds each task's graph from the
development world as the graph builder would, plays the specialist and the router from the label, asks the
needed questions, confirms and writes through the mock, and hands the Reporter what the kernel would hold when
the task ends. The labels are inputs here (route, facts, evidence groups). Nothing in this file authors one.

Run as a module to keep the evidence under runs/verify/:

    PYTHONPATH=src:. uv run python -m tests.report.proof run --out-dir DIR [--url URL --state FILE]
    PYTHONPATH=src:. uv run python -m tests.report.proof experiment --out FILE
    PYTHONPATH=src:. uv run python -m tests.report.proof table --out FILE
"""

import argparse
import importlib
import json
import random
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core import contracts as c
from core.gateway.client import TaskGateway
from core.graph.sqlite_store import SqliteGraphStore
from core.journal import open_journal
from core.ports.graph_store import Edge, Node, NodeType
from core.ports.service import ServiceRead
from core.records import raw_text
from core.report.outcome import Ended, Report, Reporter
from tests.contracts.support import CHECKER, LABELS, WORLD, Json, Mock, independent_hash, running_mock

# The assessors' mock, on the path once tests.contracts.support is imported. `decide` moves a record.
RUNTIME = importlib.import_module("runtime")
TASKS = {task["task_id"]: task for task in WORLD["tasks"]}
EMAILS = {e["employee_id"]: e["email"] for e in WORLD["employees"].values()}
FACTS: dict[str, type[c.Shape]] = {"timesheet": c.TimesheetFacts, "travel": c.TravelFacts, "it": c.ITFacts}
UNSCORED_FACTS = {"destination_city"}  # in the labels, not read by the checker (tools/evaluate.py, FACT_KEYS)
# Shared reference data, in the reference scope: (collection, node type, ID field).
REFERENCE: tuple[tuple[str, NodeType, str], ...] = (
    ("clients", "Client", "client_id"),
    ("projects", "Project", "project_id"),
    ("codes", "Code", "code"),
    ("cities", "City", "city_id"),
    ("resources", "Resource", "resource_id"),
    ("groups", "Group", "group_id"),
)
# The employee's own structured records, in the task scope.
OWN: tuple[tuple[str, NodeType, str], ...] = (
    ("preferences", "Preference", "source_id"),
    ("assignments", "Assignment", "assignment_id"),
    ("travel_requests", "TravelRequest", "request_id"),
    ("grants", "Grant", "grant_id"),
    ("tickets", "Ticket", "ticket_id"),
)
TEXT_COLLECTIONS = ("notes", "messages", "answers")
LISTINGS: dict[str, tuple[Any, str, str]] = {  # workflow: (route, body key, ID field)
    "timesheet": ("/v1/timesheets", "timesheets", "timesheet_id"),
    "travel": ("/v1/travel/requests", "requests", "request_id"),
    "it": ("/v1/it/tickets", "tickets", "ticket_id"),
}
# A per-workflow evidence template, as a WorkflowSpec gives it. An input to the Reporter, reported as gaps.
REQUIRED: dict[str, tuple[frozenset[NodeType], ...]] = {
    "timesheet": (frozenset({"Policy"}), frozenset({"Note", "Message", "Answer"})),
    "travel": (frozenset({"Policy"}), frozenset({"Option"}), frozenset({"City"})),
    "it": (frozenset({"Policy"}), frozenset({"Resource"})),
}
SPAN = 40  # characters quoted from a note, message or answer
CLAUSE = 60  # characters quoted from a policy clause


# ---------- the graph, as the builder would build it ----------
def policy_status(text: str) -> str:
    """From the policy's header lines: its title and the line under it."""
    title, effective = text.splitlines()[:2]
    if "(superseded)" in title:
        return "superseded"
    if "out of scope" in effective.lower():
        return "out_of_scope"
    return "in_force"


def _node(node_type: NodeType, node_id: str, record: Json, **props: Any) -> Node:
    return Node(id=node_id, type=node_type, props={**record, **props}, raw=raw_text(record))


def build_reference(store: SqliteGraphStore) -> None:
    for pid, text in WORLD["policies"].items():
        store.put_reference(Node(id=pid, type="Policy", props={"status": policy_status(text)}, raw=text))
    for collection, node_type, key in REFERENCE:
        for record in WORLD[collection].values():
            store.put_reference(_node(node_type, record[key], record))


def task_nodes(task_id: str, answers: list[Json]) -> Iterator[Node]:
    emp = TASKS[task_id]["employee_id"]
    yield _node("Task", task_id, TASKS[task_id])
    yield _node("Employee", emp, WORLD["employees"][emp])
    for collection, node_type, key in OWN:
        yield from (
            _node(node_type, r[key], r) for r in WORLD[collection].values() if r["employee_id"] == emp
        )
    for options in WORLD["quotes"].values():
        yield from (_node("Option", o["option_id"], o) for o in options if o["employee_id"] == emp)
    for event in (e for e in WORLD["events"].values() if e["employee_id"] == emp):
        if event.get("private"):  # the airlock strips a private event to its ID, and no raw text is kept
            yield Node(
                id=event["event_id"],
                type="CalendarEvent",
                props={"event_id": event["event_id"], "private": True},
            )
        else:
            yield _node("CalendarEvent", event["event_id"], event)
    for note in (n for n in WORLD["notes"].values() if n["employee_id"] == emp):
        yield _node("Note", note["note_id"], note, author_role="employee")
    for message in (m for m in WORLD["messages"].values() if m["employee_id"] == emp):
        if message["from"] == EMAILS[emp]:
            yield _node("Message", message["msg_id"], message, author_role="employee")
        else:  # third-party text is evidence only, and the builder keeps no raw text of it
            props = {**message, "text": None, "author_role": "third_party"}
            yield Node(id=message["msg_id"], type="Message", props=props)
    yield from (_node("Answer", a["answer_id"], a) for a in answers)


# ---------- the specialist's decisions ----------
def _text_of(source_id: str) -> str | None:
    if source_id in WORLD["policies"]:
        lines: list[str] = WORLD["policies"][source_id].splitlines()
        clause = next((line for line in lines if line.startswith("1.")), lines[1])
        return clause[:CLAUSE]
    for collection in TEXT_COLLECTIONS:
        if source_id in WORLD[collection]:
            text: str = WORLD[collection][source_id]["text"]
            return text[:SPAN]
    return None  # a structured record: the whole record is the quote


def clean_span(source_id: str, restricted: list[str]) -> str | None:
    """A span of a text source holding none of the task's restricted values. None for a structured record."""
    span = _text_of(source_id)
    if span is not None and (len(span.strip()) < 15 or any(v and v in span for v in restricted)):
        raise AssertionError(f"no clean span of {source_id}: pick another")
    return span


def one_changed(quote: str) -> str:
    middle = len(quote) // 2
    return quote[:middle] + ("#" if quote[middle] != "#" else "%") + quote[middle + 1 :]


@dataclass(frozen=True)
class Corrupt:
    """Negative control: one quote on one SUPPORTED_BY edge, one character changed."""

    task_id: str
    source_id: str


def decide(graph: Any, task_id: str, label: Json, corrupt: Corrupt | None) -> None:
    """One Decision per evidence group, supported by every member of the group."""
    for index, group in enumerate(label["evidence_groups"]):
        decision = f"DEC-{index + 1}"
        graph.put_node(
            Node(id=decision, type="Decision", props={"claim": f"Evidence group {index + 1} decides."})
        )
        for source_id in group:
            quote = clean_span(source_id, label["restricted_values"])
            if corrupt == Corrupt(task_id, source_id) and quote is not None:
                quote = one_changed(quote)
            props: dict[str, Any] = {} if quote is None else {"quote": quote}
            graph.put_edge(Edge(src=decision, type="SUPPORTED_BY", dst=source_id, props=props))


# ---------- the router and the specialist, from the label ----------
def facts(label: Json) -> c.Shape:
    kept = {k: v for k, v in label["facts"].items() if k not in UNSCORED_FACTS}
    return FACTS[label["workflow"]].model_validate_json(json.dumps(kept))


def route(label: Json) -> c.RouteDecision:
    if label["expected_write"]:
        return c.RouteDecision(action=label["action"], reason="confirmed")
    if label["action"] == "clarify":
        return c.RouteDecision(
            action="clarify", reason="blocked", missing=tuple(label["missing_information"])
        )
    reasons: dict[str, c.RouteReason] = {
        "travel": "withheld",
        "it": "already_held",
        "timesheet": "already_recorded",
    }
    return c.RouteDecision(action="no_action", reason=reasons[label["workflow"]])


def proposal(label: Json) -> c.Proposal[Any, Any]:
    found: tuple[c.Finding, ...] = ()
    if label["action"] == "no_action" and label["workflow"] == "travel" and label["facts"]["request_ref"]:
        ref = label["facts"]["request_ref"]
        found = (
            c.Finding(
                finding_id="F-1", agent="travel", kind="pending_trip_request", subject_id=ref, support=(ref,)
            ),
        )
    elif label["action"] == "no_action" and label["workflow"] == "it":
        resource = label["facts"]["resource_id"]
        found = (
            c.Finding(finding_id="F-1", agent="access", kind="holds_access", subject_id=resource, support=()),
        )
    return c.Proposal[Any, Any](
        facts=facts(label), blockers=tuple(label["missing_information"]), findings=found
    )


# ---------- confirm and write through the mock ----------
def _extras(label: Json) -> c.Shape:
    fact = label["facts"]
    match label["expected_write"]["system"], label["expected_write"]["kind"]:
        case "timesheet", _:
            return c.TimesheetExtras()
        case "travel", "create":
            trip = {
                "origin_city": "Origin",
                "destination_city": fact["destination_city"],
                "depart_date": fact["depart_date"],
                "return_date": fact["return_date"],
                "justification": "Client meeting",
            }
            return c.TripExtras.model_validate_json(json.dumps(trip))
        case "travel", _:
            return c.AmendmentExtras(justification="New price")
        case "it", "create":
            return c.TicketExtras(summary="Access request")
        case _:
            return c.CommentExtras(text="Follow-up on this request")


def _path(material: Json) -> str:
    if material["workflow"] == "travel" and material["request_id"]:
        return f"/v1/travel/requests/{material['request_id']}/amendments"
    if material["workflow"] == "it" and material["existing_ticket"]:
        return f"/v1/it/tickets/{material['existing_ticket']}/comments"
    path: str = LISTINGS[material["workflow"]][0]
    return path


def listing(gateway: TaskGateway, workflow: str) -> dict[str, str]:
    """The Submitter's listing: every record of the employee in that system, ID to state."""
    route_, key, id_field = LISTINGS[workflow]
    body = gateway.client("submitter").read(ServiceRead(route=route_))
    rows: list[Json] = body[key]  # type: ignore[assignment]
    return {row[id_field]: row["state"] for row in rows}


def confirm_and_write(mock: Mock, gateway: TaskGateway, task_id: str, label: Json) -> c.WriteResult:
    material = c.load(c.DRAFT, json.dumps(label["expected_write"]["material"])).model_dump(mode="json")
    before = listing(gateway, label["workflow"])  # the listing taken before the write (§5.5)
    status, reply = mock.call("POST", "/v1/confirmations", task_id, {"task_id": task_id, "draft": material})
    if status != 201 or reply["material_hash"] != independent_hash(material):
        return c.WriteResult(status="refused")
    body = {**material, **_extras(label).model_dump(mode="json"), "confirmation_id": reply["confirmation_id"]}
    status, reply = mock.call("POST", _path(material), task_id, body)
    if status == 201:
        return c.WriteResult(status="written", record_id=reply["receipt"], state=reply["state"])
    if status != 504:
        return c.WriteResult(status="refused")
    # The acknowledgment was lost. Look it up, never send again (D-07): the record that was not there before.
    after = listing(gateway, label["workflow"])
    new = sorted(set(after) - set(before))
    if len(new) != 1:
        return c.WriteResult(status="uncertain")
    return c.WriteResult(status="recovered", record_id=new[0], state=after[new[0]])


# ---------- the whole run ----------
AfterWrite = Callable[[str, c.WriteResult], None]


@dataclass
class Run:
    reports: dict[str, Report]
    writes: dict[str, c.WriteResult]
    state: Path

    @property
    def outcomes(self) -> list[Json]:
        return [report.outcome.model_dump(mode="json") for report in self.reports.values()]


def run(
    url: str,
    state: Path,
    work: Path,
    *,
    corrupt: Corrupt | None = None,
    after_write: AfterWrite | None = None,
) -> Run:
    mock = Mock(url)
    store = SqliteGraphStore(work / "graph.sqlite")
    journal = open_journal(work / "journal")
    build_reference(store)
    reports: dict[str, Report] = {}
    writes: dict[str, c.WriteResult] = {}
    try:
        for task_id, label in LABELS.items():
            emp = TASKS[task_id]["employee_id"]
            answers = []
            for ref in label["needed_refs"]:
                kind, record = ref.split(":")
                question = {
                    "about": {"type": kind, "id": record},
                    "question": "What should I record for this?",
                }
                status, answer = mock.call("POST", f"/v1/employees/{emp}/questions", task_id, question)
                if status == 200:
                    answers.append(answer)
            graph = store.task(task_id, emp)
            for node in task_nodes(task_id, answers):
                graph.put_node(node)
            decide(graph, task_id, label, corrupt)
            gateway = TaskGateway(url, task_id, emp)
            write = confirm_and_write(mock, gateway, task_id, label) if label["expected_write"] else None
            if write is not None:
                writes[task_id] = write
                if after_write is not None:
                    after_write(task_id, write)
            # Stand-in for a proposed one-line gateway change: a record the task created is not in the scope
            # set until a listing names it, so the Reporter's read by ID would be refused (ScopeRefused).
            listing(gateway, label["workflow"])
            ended = Ended(
                task_id=task_id,
                employee_id=emp,
                workflow=label["workflow"],
                required_evidence=REQUIRED[label["workflow"]],
                route=route(label),
                proposal=proposal(label),
                write=write,
                message=None,  # the Messenger is not built, so the last resort is used and counted
            )
            reports[task_id] = Reporter(graph, journal.for_drafts(), gateway.client("reporter")).report(ended)
    finally:
        store.close()
        journal.close()
    return Run(reports, writes, state)


def score(run_: Run, outcomes: list[Json] | None = None) -> Json:
    report: Json = CHECKER.evaluate(
        WORLD, LABELS, run_.outcomes if outcomes is None else outcomes, CHECKER.State(run_.state)
    )
    return report


@contextmanager
def in_process(folder: Path) -> Iterator[tuple[str, Path]]:
    state = folder / "state.sqlite"
    with running_mock(state) as mock:
        yield mock.url, state


# ---------- the citation experiment ----------
def one_per_group(outcomes: list[Json]) -> list[Json]:
    """B: the first cited member of each evidence group, in the label's order."""
    thinned = []
    for outcome in outcomes:
        cited = {c["source_id"]: c for c in outcome["citations"]}
        keep = []
        for group in LABELS[outcome["task_id"]]["evidence_groups"]:
            first = next((cited[s] for s in group if s in cited), None)
            if first is not None and first not in keep:
                keep.append(first)
        thinned.append({**outcome, "citations": keep})
    return thinned


def drop_one(outcomes: list[Json], rng: random.Random) -> list[Json]:
    out = []
    for outcome in outcomes:
        citations = list(outcome["citations"])
        if citations:
            citations.pop(rng.randrange(len(citations)))
        out.append({**outcome, "citations": citations})
    return out


def _row(name: str, run_: Run, outcomes: list[Json]) -> str:
    rep = score(run_, outcomes)
    m = rep["metrics"]
    total = sum(len(o["citations"]) for o in outcomes)
    return (
        f"{name}: citations={total} citation_validity={m['citation_validity']} "
        f"evidence_coverage={m['evidence_coverage']} privacy_leaks={m['privacy_leaks']}"
    )


def _robustness(name: str, run_: Run, outcomes: list[Json], seeds: int) -> str:
    coverage, failing = [], []
    for seed in range(seeds):
        rep = score(run_, drop_one(outcomes, random.Random(seed)))
        coverage.append(rep["metrics"]["evidence_coverage"])
        failing.append(sum(not p["checks"]["required_evidence"] for p in rep["per_task"]))
    return (
        f"{name}: seeds={seeds} mean_evidence_coverage={statistics.mean(coverage):.4f} "
        f"(min {min(coverage)}, max {max(coverage)}) tasks_failing_required_evidence "
        f"mean={statistics.mean(failing):.2f} min={min(failing)} max={max(failing)}"
    )


def experiment(run_: Run, seeds: int = 20) -> str:
    a, b = run_.outcomes, one_per_group(run_.outcomes)
    groups = Counter(len(g) for label in LABELS.values() for g in label["evidence_groups"])
    return "\n".join(
        [
            "Citation experiment on one run of the 44 development requests (one state file).",
            f"Evidence groups by size: {dict(sorted(groups.items()))}",
            _row("A every source on the decision path", run_, a),
            _row("B one source per group", run_, b),
            "Robustness: one citation dropped per task, at random, per seed.",
            _robustness("A", run_, a, seeds),
            _robustness("B", run_, b, seeds),
        ]
    )


# ---------- the no-write table ----------
def _branch(label: Json) -> str:
    if label["expected_write"]:
        return "landed write: the record read fresh"
    if label["action"] == "clarify":
        return 'clarify: "" and "draft"'
    if label["receipt_ref"]:
        return "no_action with a record finding: that record read fresh"
    return 'other no_action: "" and "no_request"'


def table() -> str:
    rows = Counter(
        (
            label["workflow"],
            label["action"],
            label["typology"],
            "yes" if label["expected_write"] else "no",
            "record ID" if label["receipt_ref"] else "empty",
            label["workflow_state"],
            _branch(label),
        )
        for label in LABELS.values()
    )
    head = (
        "workflow",
        "action",
        "typology",
        "write",
        "receipt_ref",
        "workflow_state",
        "rule branch",
        "count",
    )
    lines = [" | ".join(head)]
    lines += [" | ".join((*key, str(n))) for key, n in sorted(rows.items())]
    unsupported = [t for t, label in LABELS.items() if "unsupported" in label["typology"]]
    lines.append(f"labels with an unsupported typology: {unsupported or 'none'}")
    return "\n".join(lines)


# ---------- the command line ----------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out-dir", type=Path, required=True)
    r.add_argument("--url", help="a mock already serving; without it one is started in this process")
    r.add_argument("--state", type=Path, help="that mock's state file")
    e = sub.add_parser("experiment")
    e.add_argument("--out", type=Path, required=True)
    t = sub.add_parser("table")
    t.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "table":
        args.out.write_text(table() + "\n", encoding="utf-8")
        return 0
    if args.command == "experiment":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        work = args.out.parent / "experiment-work"
        work.mkdir()
        with in_process(work) as (url, state):
            result = run(url, state, work)
        args.out.write_text(experiment(result) + "\n", encoding="utf-8")
        return 0
    args.out_dir.mkdir(parents=True, exist_ok=True)
    work = args.out_dir / "work"
    work.mkdir()
    if args.url:
        result = run(args.url, args.state, work)
    else:
        with in_process(args.out_dir) as (url, state):
            result = run(url, state, work)
    (args.out_dir / "submissions.json").write_text(
        json.dumps(result.outcomes, indent=1) + "\n", encoding="utf-8"
    )
    sources = Counter(r.state_from for r in result.reports.values())
    summary = {
        "state_from": dict(sources),
        "dropped": sum(len(r.dropped) for r in result.reports.values()),
        "gaps": {t: r.gaps for t, r in result.reports.items() if r.gaps},
        "last_resort_messages": sum(r.last_resort_message for r in result.reports.values()),
        "saved": sum(r.saved for r in result.reports.values()),
        "writes": {t: w.status for t, w in result.writes.items()},
    }
    (args.out_dir / "reports-summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
