"""Run by test_kill.py in a process of its own, against the live mock the test is serving.

usage: kill_child.py <service url> <state folder> <task id> <mode>

The test has sealed the task's draft in the journal, and for the two write modes the employee confirmed it.

  die_after_post     runs the real commit. The mock saves the write; the child then says "ready" and waits to
                     be killed, before the write boundary can journal the receipt.
  die_after_confirm  shows the draft through the real Liaison. The mock counts and answers; the child then
                     says "ready" and waits to be killed, before the Liaison can journal the reply.
  commit             a second process, on a new gateway that has read nothing. Commits and prints the result.
  confirm            a first process: makes the reads, seals the labelled draft, shows it, prints the reply.
  die_before_intent  a new gateway that has read nothing runs the real commit. The write boundary makes its
                     reads; the child then says "ready" and waits to be killed, with no intent journaled.
  die_before_post    the same, but the intent is journaled, and the child waits before the write is sent.
"""

import sys
import time
from pathlib import Path

from pydantic import JsonValue

from core.agents.liaison import Liaison
from core.contracts import About, Draft, WriteKind
from core.journal import WriteIntent, WriteJournal
from core.ports.employee_channel import Confirmed, DeclineReply, EmployeeChannel
from core.ports.service import RecordWriter, WriteReceipt
from core.records import Answer
from core.write_boundary import WriteBoundary
from tests.joined.cases import labelled
from tests.joined.wiring import NOW, joined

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


class _DiesBeforeThePost:
    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        _hold("was sent no write: the reads are made and the intent is journaled")
        raise AssertionError("not reached")


class _DiesBeforeTheIntent:
    """The Submitter's journal, except that the process stops where the intent would be written."""

    def __init__(self, journal: WriteJournal) -> None:
        self._journal = journal

    def __getattr__(self, name: str) -> object:
        return getattr(self._journal, name)

    def record_write_intent(self, intent: WriteIntent) -> None:
        _hold("was sent no write: the reads are made and no intent is journaled")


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
    reads_first = mode in ("die_after_post", "die_after_confirm", "confirm")
    with joined(url, case, state_folder, reads=reads_first) as task:
        if mode == "confirm":
            print(task.confirm(task.seal()).model_dump_json(), flush=True)
        elif mode == "die_before_post":
            task.boundary(writer=_DiesBeforeThePost()).commit(task_id)
        elif mode == "die_before_intent":
            WriteBoundary(
                _DiesBeforeTheIntent(task.journal.for_submitter()),  # type: ignore[arg-type]
                task.gateway.client("submitter"),
                task.gateway.record_writer(),
                writes_enabled=True,
                now=lambda: NOW,
                wait=lambda _: None,
            ).commit(task_id)
        elif mode == "die_after_post":
            task.boundary(writer=_DiesAfterThePost(task.gateway.record_writer())).commit(task_id)
        elif mode == "die_after_confirm":
            [sealed] = task.journal.reader().sealed_drafts(task_id)
            channel = _DiesAfterTheReply(task.gateway.channel())
            Liaison(task_id, task.journal.for_liaison(), channel, {}).confirm(sealed)
        else:
            print(task.commit().model_dump_json(), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4])
