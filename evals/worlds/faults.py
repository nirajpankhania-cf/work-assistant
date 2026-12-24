"""The `faults` world: the development data with the mock's own faults set, and a command that is killed.

Lost replies, fare outages and kills change no answer: a run that recovers ends as its clean twin does. Two
cases need a judgment that the labels do not hold. There only what is always true is checked, and the question
is listed.
"""

import random
from collections.abc import Iterable

from evals.worlds.case import Case, Json, Kill

BUDGET = 5  # the retries of one fare read, src/workflows/travel/quotes.py. A test compares the two
_OUTAGE = "The fare engine fails more often than the retry budget. Which outcome is right for a new trip?"
_NEVER_SENT = (
    "The run was killed after the write was journaled and before it arrived. D-07 forbids a second try, so"
    " nothing is written. Is `clarify` the outcome you expect?"
)
_ROUTES = {
    ("timesheet", "create"): "/v1/timesheets",
    ("travel", "create"): "/v1/travel/requests",
    ("travel", "amend"): "/v1/travel/requests/[^/]+/amendments",
    ("it", "create"): "/v1/it/tickets",
    ("it", "comment"): "/v1/it/tickets/[^/]+/comments",
}
_CREATES = (("timesheet", "create"), ("travel", "create"), ("it", "create"))
_QUESTION = Kill("/v1/employees/[^/]+/questions", arrives=True)
_CONFIRMATION = Kill("/v1/confirmations", arrives=True)


def cases(world: Json, labels: Json, seed: int) -> list[Case]:
    dice = random.Random(seed)
    everything = tuple(task["task_id"] for task in world["tasks"])
    travel = tuple(i for i in everything if labels[i]["workflow"] == "travel")
    new_trips = [i for i in travel if not labels[i]["facts"]["request_ref"]]
    written = [i for i in everything if labels[i]["expected_write"]]
    fares = [key for key in world["quotes"] if ":" not in key]

    def with_faults(name: str, tasks: Iterable[str], **faults: object) -> Case:
        clean: Json = {"lost_ack": [], "quotes_unavailable": {}}
        return Case(name, {**world, "faults": {**clean, **faults}}, labels, tuple(tasks))

    def outage(failures: int) -> Case:
        return with_faults(
            f"fares-fail-{failures}", travel, quotes_unavailable=dict.fromkeys(fares, failures)
        )

    past = outage(BUDGET + 1)
    return [
        with_faults("lost-replies", everything, lost_ack=written),
        *(outage(failures) for failures in (1, 2, BUDGET)),
        Case(past.name, past.world, labels, travel, unsettled=dict.fromkeys(new_trips, _OUTAGE)),
        _killed_after(with_faults("killed-after", ()), dice),
        _killed_before(with_faults("killed-before", ()), dice),
    ]


def _by_kind(case: Case) -> dict[tuple[str, str], list[str]]:
    """The requests that end in each kind of write, and that ask nothing."""
    found: dict[tuple[str, str], list[str]] = {}
    for task_id, label in case.labels.items():
        if (write := label["expected_write"]) and not label["needed_refs"]:
            found.setdefault((write["system"], write["kind"]), []).append(task_id)
    return found


def _in_queue_order(case: Case, kills: dict[str, Kill]) -> tuple[tuple[str, ...], tuple[Kill, ...]]:
    """A kill whose request was worked in an earlier start would never come, so they keep its order."""
    order = sorted((t["received_at"], t["task_id"]) for t in case.world["tasks"] if t["task_id"] in kills)
    return tuple(task_id for _, task_id in order), tuple(kills[task_id] for _, task_id in order)


def _killed_after(case: Case, dice: random.Random) -> Case:
    """One request for each kind of write, killed when the write has arrived and its reply has not. One is
    killed at its question. The first request of the queue is also killed at its confirmation."""
    kills = {
        dice.choice(rows): Kill(_ROUTES[kind], arrives=True) for kind, rows in sorted(_by_kind(case).items())
    }
    asks = [i for i, x in case.labels.items() if x["expected_write"] and x["needed_refs"]]
    kills[dice.choice([i for i in asks if case.labels[i]["workflow"] == "travel"])] = _QUESTION
    tasks, ordered = _in_queue_order(case, kills)
    return Case(case.name, case.world, case.labels, tasks, kills=(_CONFIRMATION, *ordered))


def _killed_before(case: Case, dice: random.Random) -> Case:
    """One request for each kind of new record, killed when its write was leaving and never arrived."""
    rows = _by_kind(case)
    kills = {dice.choice(rows[kind]): Kill(_ROUTES[kind], arrives=False) for kind in _CREATES}
    tasks, ordered = _in_queue_order(case, kills)
    unsettled = dict.fromkeys(tasks, _NEVER_SENT)
    return Case(case.name, case.world, case.labels, tasks, kills=ordered, unsettled=unsettled)
