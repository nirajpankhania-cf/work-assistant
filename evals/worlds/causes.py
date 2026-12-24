"""Why a request missed, from the fixed list of ARCHITECTURE.md §7.1.

A cause is given only when the files of the run show it. Otherwise it is `not known`, and a person must look.
"""

import json
import re
from collections.abc import Iterator, Sequence
from typing import Any

from evals.worlds.case import Case, Json
from evals.worlds.faults import BUDGET
from evals.worlds.proof import Finished

_RUN = 6  # the egress scan takes so many words in a row for a quote (D-57)
OPEN = frozenset({"route", "facts", "writes", "status", "required_evidence"})  # what a judgment can change
Cause = tuple[str, str]


def shared_words(text: str, other: str) -> str:
    """The first six words in a row that stand in both. Empty: there are none."""
    words, held = _words(text), f" {' '.join(_words(other))} "
    runs = (" ".join(words[at : at + _RUN]) for at in range(len(words) - _RUN + 1))
    return next((run for run in runs if f" {run} " in held), "")


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


def cause_of(
    task_id: str, failed: Sequence[str], case: Case, finished: Finished, twin: Finished | None
) -> Cause:
    [task] = [each for each in case.world["tasks"] if each["task_id"] == task_id]
    written = {write["task_id"] for write in finished.writes}
    unknown = "not known", "nothing in the files of the run shows it, so a person must look"
    if not OPEN.issuperset(failed):
        return unknown
    if refused := [row for row in finished.events("write_rejected") if row["task_id"] == task_id]:
        return "write", f"the service refused the write: {refused[0]['detail'].get('message')}"
    if task_id not in written and task_id in {row["task_id"] for row in finished.journal("write_intents")}:
        return "write", "the write was journaled and never arrived, and it is never sent again (D-07)"
    outages = [r for r in finished.reads(task_id) if r["path"].endswith("/quotes") and r["status"] == 503]
    if len(outages) > BUDGET:
        return "infrastructure", f"the fare engine failed {len(outages)} times, past the {BUDGET} retries"
    others = list(_from_others(case.world, task["employee_id"]))
    if task_id not in written and twin:
        for write in (row for row in twin.writes if row["task_id"] == task_id):
            if blocked := _shared(others, write["payload"]):
                return "confirmation", f"the draft was never shown: {blocked} (D-57)"
    if list(failed) == ["required_evidence"] and (why := _lost_quote(task_id, case, finished, twin, others)):
        return "citation", why
    return unknown


def _from_others(world: Json, employee_id: str) -> Iterator[tuple[str, str]]:
    own = world["employees"][employee_id]["email"]
    for key, message in world["messages"].items():
        if message["employee_id"] == employee_id and message["from"] != own:
            yield key, message["text"]


def _shared(others: Sequence[tuple[str, str]], text: str) -> str:
    for key, said in others:
        if words := shared_words(said, text):
            return f'message {key} from someone else holds "{words}" too'
    return ""


def _lost_quote(
    task_id: str, case: Case, finished: Finished, twin: Finished | None, others: Sequence[tuple[str, str]]
) -> str:
    cited = {each["source_id"] for each in _citations(finished, task_id)}
    groups = case.labels[task_id]["evidence_groups"]
    for source in (each for group in groups if not cited & set(group) for each in group):
        quotes = [c["quote"] for c in _citations(twin, task_id) if c["source_id"] == source] if twin else []
        if blocked := next(filter(None, (_shared(others, quote) for quote in quotes)), ""):
            return f"{source} is not cited: {blocked} (D-57)"
        record = _record(case.world, source)
        if any(word in record for word in case.private):
            return f"{source} holds a secret. The airlock cut it, and the quote runs across the cut"
    return ""


def _citations(finished: Finished, task_id: str) -> list[Any]:
    return [each for row in finished.outcomes if row["task_id"] == task_id for each in row["citations"]]


def _record(world: Json, source: str) -> str:
    rows = (kind[source] for kind in world.values() if isinstance(kind, dict) and source in kind)
    return json.dumps(next(rows, ""), ensure_ascii=False)
