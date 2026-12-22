"""Works the 18 development timesheet requests against a mock that is already running, and prints the proof.

For the verify-work-assistant skill, which launches the mock on a fresh state file:
    PYTHONPATH=src:. uv run python -m tests.workflows.timesheet.verify_run --url URL --out DIR [--change NAME]
It prints the label table, then one line per draft with the employee's reply. With `--change`, one field of
every draft is changed first, and every reply must be a decline.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from core.gateway.client import TaskGateway, read_queue
from core.graph.build import GraphBuilder, Reference
from core.graph.sqlite_store import SqliteGraphStore
from tests.contracts.support import WORLD, Mock
from tests.workflows.timesheet import labelled


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--change", choices=sorted(labelled.CHANGES))
    asked = parser.parse_args()
    mock, store = Mock(asked.url), SqliteGraphStore(asked.out / "graph.sqlite")
    tasks = [task for task in read_queue(asked.url)["tasks"] if task["task_id"] in labelled.PROJECT]
    first = TaskGateway(asked.url, tasks[0]["task_id"], tasks[0]["employee_id"])
    reference = GraphBuilder(
        first.client("evidence"),
        store,
        tasks[0]["task_id"],
        tasks[0]["employee_id"],
        policy_reader=first.client("router"),
    ).load_reference(on=date.fromisoformat(WORLD["as_of"]))
    assert isinstance(reference, Reference)
    worked = {task["task_id"]: labelled.work(mock, store, task, reference) for task in tasks}
    store.close()
    lines = [labelled.row(task_id, worked[task_id]) for task_id in sorted(worked)]
    expected = 409 if asked.change else 201
    for task_id in sorted(worked):
        made = labelled.draft_of(worked[task_id])
        if made is None:
            lines.append(f"{task_id}  no draft: {worked[task_id].ruling.result}")
            continue
        sent = labelled.CHANGES[asked.change](made) if asked.change else made
        status, body = mock.call("POST", "/v1/confirmations", task_id, {"task_id": task_id, "draft": sent})
        said = body.get("confirmation_id") or body.get("comment")
        mark = "ok" if status == expected else "WRONG"
        lines.append(f"{task_id}  {asked.change or 'as drafted':<16} {status} {mark}  {said}")
    print("\n".join(lines))
    return 1 if any("WRONG" in line for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
