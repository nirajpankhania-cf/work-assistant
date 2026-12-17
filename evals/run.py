"""Run the assistant on a world and score it with the checker. Step 0 freezes the command line only.

python -m evals.run --world dev
python -m evals.run --world dev --task <id> --task <id>
python -m evals.run --world dev --submission examples.json     (scores a file, runs nothing)
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

Labels = dict[str, Any]  # the checker's labels file: one entry per task ID

WORLDS = ("dev", "renamed", "reworded", "policy-edges", "adversarial", "faults")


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
    options.add_argument("--task", action="append", help="only this request. May be given again")
    options.add_argument("--repeat", type=int, default=1, help="runs of one world, each on a fresh state")
    options.add_argument("--out", type=Path, default=Path("runs"), help="each run gets a dated folder here")
    options.add_argument("--submission", type=Path, help="score this file and do not run the assistant")
    options.add_argument("--replay", type=Path, help="recorded model replies, in place of live calls")
    return options


if __name__ == "__main__":
    parser().parse_args()
    raise SystemExit("evals.run is not built yet (PLAN.md, Day 4)")
