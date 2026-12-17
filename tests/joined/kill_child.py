"""Run by test_kill.py in a process of its own, against the live mock the test is serving.

usage: kill_child.py <service url> <state folder> <task id> <die_after_post|die_after_confirm|commit>

The test has sealed the task's draft in the journal, and for the two write modes the employee confirmed it.

  die_after_post     runs the real commit. The mock saves the write; the child then says "ready" and waits to
                     be killed, before the write boundary can journal the receipt.
  die_after_confirm  shows the draft through the real Liaison. The mock counts and answers; the child then
                     says "ready" and waits to be killed, before the Liaison can journal the reply.
  commit             a second process, on a new gateway that has read nothing. Commits and prints the result.
"""

import sys
import time
from pathlib import Path

from pydantic import JsonValue

from core.agents.liaison import Liaison
from core.contracts import About, Draft, WriteKind
from core.ports.employee_channel import Confirmed, DeclineReply, EmployeeChannel
from core.ports.service import RecordWriter, WriteReceipt
from core.records import Answer
from tests.joined.cases import labelled
from tests.joined.wiring import joined

LONGER_THAN_ANY_TEST = 60


def _hold(what: str) -> None:
    print(f"ready: the service {what}, the journal has no row for it yet", flush=True)
    time.sleep(LONGER_THAN_ANY_TEST)
    raise AssertionError("the child was not killed")


class _DiesAfterThePost:
    def __init__(self, writer: RecordWriter) -> None:
        self._writer = writer

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        self._writer.post(kind, record_id, body)
        _hold("saved the write")
        raise AssertionError("not reached")


class _DiesAfterTheReply:
    def __init__(self, channel: EmployeeChannel) -> None:
        self._channel = channel

    def ask(self, about: About, question: str) -> Answer:
        raise AssertionError("this child asks nothing")

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        self._channel.confirm(draft)
        _hold("counted and answered the confirmation")
        raise AssertionError("not reached")


def main(url: str, state_folder: Path, task_id: str, mode: str) -> None:
    case = labelled(task_id)
    with joined(url, case, state_folder, reads=mode != "commit") as task:
        if mode == "die_after_post":
            task.boundary(writer=_DiesAfterThePost(task.gateway.record_writer())).commit(task_id)
        elif mode == "die_after_confirm":
            [sealed] = task.journal.reader().sealed_drafts(task_id)
            channel = _DiesAfterTheReply(task.gateway.channel())
            Liaison(task_id, task.journal.for_liaison(), channel, {}).confirm(sealed)
        else:
            print(task.commit().model_dump_json(), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4])
