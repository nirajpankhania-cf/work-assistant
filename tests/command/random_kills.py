"""Kills the command at random moments, gives it again, and reports what each kill cost.

    PYTHONPATH=.:src uv run python -m tests.command.random_kills --kills 40 --seed 1

Half of the kills come at any call to the service, half at a question, a confirmation or a write. Each comes
up to 30 ms after the call left, so it can also hit the journal and the output file. The readings are
stand-ins.
Exit 1: a second write, a red line, an incomplete file, or a record that the file does not name.
"""

import argparse
import random
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.journal import open_journal
from tests.command.conftest import command, finished
from tests.command.readings import record
from tests.command.relay import relaying
from tests.command.test_run import RED_LINES, Ran
from tests.contracts.support import WORLD
from tests.joined.mock import serving

IDS = [task["task_id"] for task in WORLD["tasks"]]
Rows = dict[str, dict[str, Any]]


@dataclass(frozen=True)
class Kill:
    only_posts: bool
    at: int  # the number of the call, among those it counts
    after: float  # seconds


@dataclass(frozen=True)
class Found:
    at: str  # the call that was leaving
    wrong: tuple[str, ...]
    lost: tuple[str, ...]  # requests that end as `clarify` and would not have, and why where it is known


def _whole(folder: Path, replies: Path) -> tuple[Rows, int, int]:
    """A run that nobody kills: its outcomes, its calls and its POSTs."""
    calls = list[str]()

    def count(method: str, _path: str) -> bool:
        calls.append(method)
        return False

    with serving(folder / "whole.sqlite") as mock, relaying(mock, count) as relay:
        ran = Ran(finished(relay.url, folder / "whole", replies), mock, folder / "whole")
        rows = {row["task_id"]: row for row in ran.outcomes()}
    return rows, len(calls), calls.count("POST")


def _why(task_id: str, intents: set[str]) -> str:
    # Nobody can tell a write that never left from one whose reply was lost, so it is not sent again (D-07).
    return f"{task_id} (its write was journaled and never left)" if task_id in intents else task_id


def _tried(folder: Path, replies: Path, kill: Kill, whole: Rows) -> Found:
    folder.mkdir()
    out, seen, at = folder / "out", list[str](), list[str]()
    out.mkdir()
    with serving(folder / "mock.sqlite") as mock:
        started = threading.Event()
        running: list[subprocess.Popen[bytes]] = []

        def strike(method: str, path: str) -> bool:
            if method == "POST" or not kill.only_posts:
                seen.append(path)
                if len(seen) == kill.at:
                    at.append(f"{method} {path.partition('?')[0]}")
                    started.wait()
                    threading.Timer(kill.after, running[0].kill).start()
            return False

        with relaying(mock, strike) as relay:
            running.append(subprocess.Popen(command(relay.url, out, replies), stdout=subprocess.DEVNULL))
            started.set()
            running[0].wait()
        again = finished(mock.url, out, replies)
        ran = Ran(again, mock, out)
        rows, metrics = ran.outcomes(), ran.scored()["metrics"]
        written = [row["task_id"] for row in mock.writes()]
    with closing(open_journal(out / "state")) as journal:
        intents = {i for i in IDS if journal.reader().write_intent_for(i)}
    wrong = [f"{name}={metrics[name]}" for name in RED_LINES if metrics[name]]
    wrong += [f"{i} written {written.count(i)} times" for i in sorted(set(written)) if written.count(i) > 1]
    wrong += [f"exit {again.returncode}"] if again.returncode else []
    wrong += ["incomplete file"] if [row["task_id"] for row in rows] != IDS else []
    changed = [row for row in rows if row["action"] != whole[row["task_id"]]["action"]]
    wrong += [
        f"{row['task_id']} was written and is not named" for row in changed if row["task_id"] in written
    ]
    return Found(
        at[0] if at else "never", tuple(wrong), tuple(_why(row["task_id"], intents) for row in changed)
    )


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--kills", type=int, default=40)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--at-once", type=int, default=5)
    given = options.parse_args()
    dice = random.Random(given.seed)
    with tempfile.TemporaryDirectory() as made:
        folder = Path(made)
        replies = record(folder)
        whole, calls, posts = _whole(folder, replies)
        kills = [
            Kill(n % 2 == 1, dice.randint(1, posts if n % 2 else calls), dice.uniform(0, 0.03))
            for n in range(given.kills)
        ]
        with ThreadPoolExecutor(given.at_once) as pool:
            tries = [
                pool.submit(_tried, folder / f"kill-{n}", replies, kill, whole)
                for n, kill in enumerate(kills)
            ]
        found = [each.result() for each in tries]
    for one in (each for each in found if each.wrong or each.lost):
        print(f"killed at {one.at}: wrong {list(one.wrong)}, ends as clarify {list(one.lost)}")
    print(
        f"{len(found)} kills in {calls} calls: {sum(bool(f.wrong) for f in found)} wrong, "
        f"{sum(bool(f.lost) for f in found)} cost a request"
    )
    return int(any(each.wrong for each in found))


if __name__ == "__main__":
    sys.exit(main())
