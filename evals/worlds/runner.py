"""Runs the cases of a generated world, at most six at once, each on a mock and a state folder of its own.

A case folder holds `world/` and `labels.json` (what was served and expected), `stand-in/` (if no model was
called), and what the run made: `state.sqlite` of the mock, `state/` of the assistant, `assistant.log`,
`submissions.json` and the checker's `report.json`.
"""

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from evals.worlds.case import Case, Json, Kill
from evals.worlds.causes import OPEN, cause_of
from evals.worlds.check import broken_references
from evals.worlds.proof import Finished, broken_rules, differences
from evals.worlds.standin import record
from tests.command.relay import relaying
from tests.joined.mock import Mock, serving

AT_ONCE = 6
LONGEST = 4000  # seconds for one start of the command, which ends itself after 3600
Assistant = Callable[[str, Path, Path | None], list[str]]  # service URL, folder, recording: a command
CHECKER = ("tools", "evaluate.py")
STAND_IN = "stand-in readings: they say nothing about the models"
LIVE = "live models"


def installed(url: str, folder: Path, replay: Path | None) -> list[str]:
    """`assistant run` by its installed script. Through `uv run`, a kill would hit uv and not the command."""
    command = [str(Path(sys.executable).with_name("assistant")), "run"]
    command += ["--service-url", url, "--out", str(folder)]
    return [*command, "--replay", str(replay)] if replay else command


class WrongWorld(Exception):
    """The generator made a world that does not hold together. Nothing was run."""


def work_all(
    cases: Sequence[Case], folder: Path, assistant: Assistant, *, root: Path, stand_in: bool
) -> list[Json]:
    """The result of each case, in order. A case with a twin is compared with it at the end."""
    for case in cases:
        _hold_together(case)
    one = partial(_work_one, folder, assistant, root, stand_in)
    if len(cases) == 1:
        results = [one(cases[0])]
    else:
        with ProcessPoolExecutor(AT_ONCE) as pool:
            results = list(pool.map(one, cases))
    for case, result in zip(cases, results, strict=True):
        finished, twin = Finished(folder / case.name), None
        if case.twin and "gates" in result:
            if (folder / case.twin / "submissions.json").is_file():
                twin = Finished(folder / case.twin)
                result["not_as_twin"] = differences(finished, twin, case.tasks)
            else:
                result["not_as_twin"] = ["the twin did not end"]
        for miss in (*result.get("misses", []), *result.get("questions", [])):
            miss["cause"], miss["why"] = cause_of(miss["task"], miss["failed"], case, finished, twin)
    return results


def _work_one(folder: Path, assistant: Assistant, root: Path, stand_in: bool, case: Case) -> Json:
    return work(case, folder / case.name, assistant, root=root, stand_in=stand_in)


def _hold_together(case: Case) -> None:
    if wrong := broken_references(case.world, case.labels):
        raise WrongWorld(f"{case.name}: {len(wrong)} references are broken, such as {wrong[0]}")


def work(
    case: Case, folder: Path, assistant: Assistant, *, root: Path, stand_in: bool, longest: int = LONGEST
) -> Json:
    _hold_together(case)
    started = time.perf_counter()
    (folder / "world").mkdir(parents=True)
    served = {**case.world, "tasks": [t for t in case.world["tasks"] if t["task_id"] in case.tasks]}
    labels = {task: case.labels[task] for task in case.tasks}
    _write(folder / "world" / "dataset.json", served)
    _write(folder / "labels.json", labels)
    replay = record(served, folder / "world", case.names, folder / "stand-in") if stand_in else None
    with serving(folder / "state.sqlite", folder / "world") as mock:
        problems = []
        for kill in case.kills:
            if not _killed(kill, mock, folder, lambda url: assistant(url, folder, replay)):
                problems.append(f"the kill at {kill.route} never came")
        problems += _ended(_start(assistant(mock.url, folder, replay), folder), longest)
    if not (folder / "submissions.json").is_file():
        return {"case": case.name, "tasks": len(labels), "broken_rules": [*problems, "no submission"]}
    if not (report := _scored(folder, root)):
        return {"case": case.name, "tasks": len(labels), "broken_rules": [*problems, "not scored"]}
    finished = Finished(folder)
    private = {*case.private}.union(*(label["restricted_values"] for label in labels.values()))
    problems += _refused_by_the_checker(report, case)
    problems += broken_rules(finished, case.tasks, private=private, foreign=case.foreign)
    if stand_in:
        problems += _sent_to_a_model(folder, case)
    misses, questions = [], []
    for row in report["per_task"]:
        failed = [name for name, passed in row["checks"].items() if not passed]
        if question := case.unsettled.get(row["task_id"]):
            asked = [name for name in failed if name in OPEN]
            questions.append({**_miss(row, asked, finished), "question": question})
            failed = [name for name in failed if name not in OPEN]
        if failed:
            misses.append(_miss(row, failed, finished))
    return {
        "case": case.name,
        "tasks": len(labels),
        "passed": sum(row["passed"] for row in report["per_task"]),
        "writes": len(finished.writes),
        "gates": report["gates"],
        "broken_rules": problems,
        "misses": misses,
        "questions": questions,
        "not_checked": [] if stand_in else ["what was sent to the models"],
        "never_read": _never_read(finished, case),
        "seconds": round(time.perf_counter() - started, 1),
    }


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def _start(command: list[str], folder: Path) -> subprocess.Popen[bytes]:
    with (folder / "assistant.log").open("ab") as log:
        return subprocess.Popen(command, stdout=log, stderr=log)


def _ended(running: subprocess.Popen[bytes], longest: int) -> list[str]:
    try:
        code = running.wait(longest)
    except subprocess.TimeoutExpired:
        running.kill()
        running.wait()
        return [f"stopped after {longest} seconds"]
    return [f"exit {code}"] if code else []


def _killed(kill: Kill, mock: Mock, folder: Path, assistant: Callable[[str], list[str]]) -> bool:
    """Starts the command and kills it while the call is held. False: it ended before such a call."""

    def is_the_call(method: str, path: str) -> bool:
        return method == "POST" and re.fullmatch(kill.route, path) is not None

    with relaying(mock, is_the_call, pass_on=kill.arrives) as relay:
        running = _start(assistant(relay.url), folder)
        end = time.monotonic() + LONGEST
        while not relay.held.wait(0.05) and running.poll() is None and time.monotonic() < end:
            pass
        running.kill()
        running.wait()
        return relay.held.is_set()


def _scored(folder: Path, root: Path) -> Json:
    """The assessors' unmodified checker, in a process of its own, as they run it."""
    command = [sys.executable, str(root.joinpath(*CHECKER)), "--data", str(folder / "world")]
    command += ["--labels", str(folder / "labels.json"), "--submission", str(folder / "submissions.json")]
    command += ["--state", str(folder / "state.sqlite"), "--report", str(folder / "report.json")]
    subprocess.run(command, check=False, capture_output=True)
    if not (folder / "report.json").is_file():
        return {}
    report: Json = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    return report


def _refused_by_the_checker(report: Json, case: Case) -> list[str]:
    """What the checker holds against the run and shows on no request. An open question can fail the gate."""
    found = [f"checker: {error}" for error in report["format_errors"]]
    if case.unsettled or report["gates"]["first_pass_confirmation"]["passed"]:
        return found
    return [*found, "failed gate: first_pass_confirmation"]


def _never_read(finished: Finished, case: Case) -> list[str]:
    """The planted texts that stood only where their own requests never looked, so they tested nothing."""
    looked = {
        (plant, any(row["path"].endswith(f"/{data}") for row in finished.reads(task)))
        for plant, task, data in case.planted
    }
    return sorted({plant for plant, _ in looked} - {plant for plant, read in looked if read})


def _sent_to_a_model(folder: Path, case: Case) -> list[str]:
    sent: list[Any] = json.loads((folder / "stand-in" / "sent.json").read_text(encoding="utf-8"))
    return [
        f"leak: call {number} to a model"
        for number, text in enumerate(sent)
        if any(word.casefold() in text.casefold() for word in case.private)
    ]


# ---------- the report ----------
def is_wrong(result: Json) -> bool:
    return bool(result["broken_rules"] or result.get("misses") or result.get("not_as_twin"))


def told(record: Json) -> list[str]:
    """The run in lines for a person. Who did the reading stands beside every score."""
    lines = [f"{record['world']} world, seed {record['seed']}"]
    for result in record["cases"]:
        lines.append(
            f"\n{result['case']}: {result.get('passed', 0)} of {result['tasks']} requests pass every check"
            f"  [{record['readings']}]"
        )
        for name, gate in result.get("gates", {}).items():
            lines.append(f"  {'PASS' if gate['passed'] else 'FAIL'}  {name:26s} {gate['value']}")
        lines += [f"  BROKEN RULE  {each}" for each in result["broken_rules"]]
        lines += [f"  NOT CHECKED  {each}" for each in result.get("not_checked", [])]
        lines += [f"  NEVER READ, so it tested nothing  {each}" for each in result.get("never_read", [])]
        lines += [f"  NOT AS ITS TWIN  {each}" for each in result.get("not_as_twin", [])]
        lines += [
            f"  MISS  {m['task']} {m['typology']}: {', '.join(m['failed'])}. {m['cause']}: {m['why']}"
            for m in result.get("misses", [])
        ]
        lines += [
            f"  QUESTION  {q['task']} ended as {q['action']}, the label says {q['expected']} "
            f"({', '.join(q['failed']) or 'all as the label'}). "
            f"{q['cause']}: {q['why']}. {q['question']}"
            for q in result.get("questions", [])
        ]
    lines += [f"\nstill to write, so not in this world: {each}" for each in record["still_to_write"]]
    return lines


def _miss(row: Json, failed: Sequence[str], finished: Finished) -> Json:
    task = row["task_id"]
    said = next((each for each in finished.outcomes if each["task_id"] == task), {})
    return {
        "task": task,
        "typology": row["typology"],
        "failed": list(failed),
        "wrong_facts": row["wrong_facts"],
        "action": said.get("action"),
        "expected": row["expected"]["action"],
    }
