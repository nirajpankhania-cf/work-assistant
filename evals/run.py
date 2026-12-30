"""Run the assistant on a world and score it with the assessors' checker (PLAN.md Day 4).

python -m evals.run --world dev
python -m evals.run --world dev --task <id> --task <id>       (one run for each, on its own fresh state)
python -m evals.run --world dev --submission examples.json     (scores a file, runs no assistant)
python -m evals.run --world renamed --seed 1                   (or faults, adversarial, policy-edges)
python -m evals.run --world renamed --seed 1 --stand-in        (calls no model, and says nothing about them)

Each run gets a new folder under --out, named for its start time in UTC and its world. It holds:

  state.sqlite       the mock's state, fresh for this run
  labels.json        the labels of the tasks run
  submissions.json   the outcomes the assistant reported, or a copy of --submission
  report.json        the checker's report
  run.json           world, seed, tasks, commit, start time, wall seconds and the checker's exit code

A generated world is made inside the run folder, with a folder for each of its cases (evals/worlds/runner.py).
Its run.json holds every score, every broken rule, each miss with a cause, and the questions for a person.

The mock runs in this process on a free loopback port. `assistant run` and the checker each run as their
own process, as they will on the holdout.
"""

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from evals.worlds.case import Case

Labels = dict[str, Any]  # the checker's labels file: one entry per task ID

ROOT = Path(__file__).resolve().parents[1]
GENERATED = (
    "renamed",
    "faults",
    "adversarial",
    "policy-edges",
)  # made by evals/worlds, from the development data and a seed
WORLDS = ("dev", "reworded", *GENERATED)


class RunError(Exception):
    """A run that cannot start or finish. The message says why."""


@dataclass(frozen=True, slots=True)
class World:
    name: str
    data: Path  # a folder holding dataset.json, served by the mock
    labels: Path


def world(name: str, root: Path) -> World:
    """The world's data folder and labels, in the development layout. A world not built yet is refused."""
    found = World(name=name, data=root / "data" / name, labels=root / "feedback" / f"{name}_labels.json")
    if not (found.data / "dataset.json").is_file() or not found.labels.is_file():
        raise RunError(f"world {name!r} has no dataset.json in {found.data} or no labels at {found.labels}")
    return found


def new_folder(out: Path, world_name: str, now: datetime) -> Path:
    """A new folder for one run, named for its start time in UTC and its world. Never an existing one."""
    stem = f"{now:%Y-%m-%dT%H%M%SZ}-{world_name}"
    for attempt in range(1, 100):
        folder = out / (stem if attempt == 1 else f"{stem}-{attempt}")
        try:
            folder.mkdir(parents=True)
        except FileExistsError:
            continue
        return folder
    raise RunError(f"too many runs named {stem} in {out}")


def labels_for(labels: Labels, tasks: Sequence[str] | None) -> Labels:
    """The labels of the tasks run, so the checker does not count a task that was not run as failed."""
    if tasks is None:
        return labels
    unknown = sorted(set(tasks) - labels.keys())
    if unknown:
        raise RunError(f"the world has no task {', '.join(unknown)}")
    return {task: labels[task] for task in sorted(set(tasks))}


def parser() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(prog="evals.run", description="Run a world and score it.")
    options.add_argument("--world", choices=WORLDS, required=True)
    options.add_argument("--seed", type=int, default=0, help="for a generated world")
    options.add_argument(
        "--task", action="append", help="work and score only this request. Given again: another run"
    )
    options.add_argument("--repeat", type=int, default=1, help="runs of one world, each on a fresh state")
    options.add_argument("--out", type=Path, default=Path("runs"), help="each run gets a dated folder here")
    options.add_argument("--submission", type=Path, help="score this file and do not run the assistant")
    options.add_argument("--replay", type=Path, help="recorded model replies, in place of live calls")
    options.add_argument(
        "--stand-in", action="store_true", help="patterns in place of the models, for a generated world"
    )
    return options


@contextmanager
def serving(found: World, state: Path, root: Path) -> Iterator[str]:
    """The assessors' mock on `state`, on a free loopback port, while the block runs. Yields its URL."""
    spec = importlib.util.spec_from_file_location("runtime", root / "tools" / "runtime.py")
    if spec is None or spec.loader is None:
        raise RunError(f"cannot load the mock from {root / 'tools'}")
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    server = runtime.create_server(found.data, state, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def score(found: World, folder: Path, root: Path) -> int:
    """The real checker on the run folder, as the assessors run it. Its exit code: 0 pass, 1 a gate failed."""
    command = [
        sys.executable, str(root / "tools" / "evaluate.py"),
        "--data", str(found.data),
        "--labels", str(folder / "labels.json"),
        "--submission", str(folder / "submissions.json"),
        "--state", str(folder / "state.sqlite"),
        "--report", str(folder / "report.json"),
    ]  # fmt: skip
    return subprocess.run(command, check=False).returncode


Assistant = Callable[[str, Path, Path | None], list[str]]  # service URL, run folder, replay file: a command


def assistant_command(url: str, folder: Path, replay: Path | None) -> list[str]:
    """`assistant run` against the mock, writing its outcomes to `submissions.json` in the run folder."""
    command = ["uv", "run", "assistant", "run", "--service-url", url, "--out", str(folder)]
    return [*command, "--replay", str(replay)] if replay else command


def commit(root: Path) -> str:
    """The commit the run came from, or "unknown" outside a git checkout."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    return head.stdout.strip() if head.returncode == 0 else "unknown"


def run_once(
    options: argparse.Namespace,
    found: World,
    labels: Labels,
    *,
    root: Path,
    now: Callable[[], datetime],
    assistant: Assistant,
    task: str | None = None,
) -> int:
    """One run in a new folder on a fresh state. Returns the checker's exit code. `task`: the one request
    that the assistant works. None: the whole queue."""
    started, clock = now(), time.perf_counter()
    folder = new_folder(options.out, found.name, started)
    (folder / "labels.json").write_text(json.dumps(labels, indent=1), encoding="utf-8")
    with serving(found, folder / "state.sqlite", root) as url:
        if options.submission:
            shutil.copyfile(options.submission, folder / "submissions.json")
        else:
            command = assistant(url, folder, options.replay)
            command += ["--task", task] if task else []
            finished = subprocess.run(command, check=False)
            if finished.returncode != 0:
                raise RunError(f"the assistant exited with {finished.returncode}; the run is not scored")
    if not (folder / "submissions.json").is_file():
        raise RunError(f"no submissions.json in {folder}, so the run is not scored")
    checker_exit = score(found, folder, root)
    record = {
        "world": found.name,
        "seed": options.seed,
        "tasks": sorted(labels),
        "commit": commit(root),
        "started": started.isoformat(),
        "seconds": round(time.perf_counter() - clock, 3),
        "checker_exit": checker_exit,
    }
    (folder / "run.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return checker_exit


Generated = Callable[[str, int], "list[Case]"]  # a world's name and a seed


def run_generated(
    options: argparse.Namespace,
    generated: Generated | None,
    *,
    root: Path,
    now: Callable[[], datetime],
    assistant: Assistant | None,
) -> int:
    """Every case of a generated world. 0: no rule was broken and no settled answer was missed."""
    from evals.worlds import (
        build,
        policy_edges,
        runner,
    )  # they need the test code, which a development run does not

    if options.submission or options.replay or options.task:
        raise RunError(f"--submission, --replay and --task do not fit the {options.world} world")
    started, clock = now(), time.perf_counter()
    try:
        cases = (generated or build.cases)(options.world, options.seed)
        folder = new_folder(options.out, options.world, started).resolve()
        command = assistant or runner.installed
        results = runner.work_all(cases, folder, command, root=root, stand_in=options.stand_in)
    except policy_edges.NoAnswers as nothing:
        raise RunError(str(nothing)) from None
    except (runner.WrongWorld, build.NotAWayBack, policy_edges.WrongAnswer) as wrong:
        raise RunError(f"the generated world is wrong, so nothing was run: {wrong}") from None
    record = {
        "world": options.world,
        "seed": options.seed,
        "readings": runner.STAND_IN if options.stand_in else runner.LIVE,
        "commit": commit(root),
        "started": started.isoformat(),
        "seconds": round(time.perf_counter() - clock, 3),
        "still_to_write": build.left_out(options.world),
        "cases": results,
    }
    (folder / "run.json").write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\n".join(runner.told(record)))
    return int(any(runner.is_wrong(result) for result in results))


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path = ROOT,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    assistant: Assistant | None = None,
    generated: Generated | None = None,
) -> int:
    """Each repeat on a fresh state. Exit 0: every run passed. 1: a gate failed. 2: a run did not finish."""
    options = parser().parse_args(argv)
    try:
        if options.submission and not options.submission.is_file():
            raise RunError(f"no submission file at {options.submission}")
        if options.replay and not options.replay.is_file():
            raise RunError(f"no recording at {options.replay}")
        if options.world in GENERATED:
            again = range(options.repeat)
            return max(
                run_generated(options, generated, root=root, now=now, assistant=assistant) for _ in again
            )
        if options.stand_in:
            raise RunError("--stand-in is for a generated world")
        found = world(options.world, root)
        labels = labels_for(json.loads(found.labels.read_text(encoding="utf-8")), options.task)
        # A given file is scored as one. The assistant works one named request in each run.
        one_each = list(labels) if options.task and not options.submission else []
        runs: list[tuple[Labels, str | None]] = [({task: labels[task]}, task) for task in one_each]
        exits = [
            run_once(
                options,
                found,
                scored,
                root=root,
                now=now,
                assistant=assistant or assistant_command,
                task=task,
            )
            for _ in range(options.repeat)
            for scored, task in runs or [(labels, None)]
        ]
        return max(exits)
    except RunError as error:
        print(f"evals.run: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
