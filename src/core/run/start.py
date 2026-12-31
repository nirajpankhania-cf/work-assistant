"""What a run reads and checks once, before its first request (ARCHITECTURE.md §7.2, §8.3).

A failure of the service, of a policy read, of every reader or of the state folder stops the run here, while
nothing has been asked, confirmed or written. Everything else has a fallback, and is only a warning.
"""

import json
from collections.abc import Callable, Sequence
from contextlib import closing
from datetime import date
from functools import partial
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any

from pydantic import JsonValue

from core.agents.router import Unframed, frame_request, has_no_words
from core.contracts import ContractError
from core.journal import open_journal
from core.ports.model import ModelPort
from core.ports.service import ServiceFailure, ServiceRead, ServiceReader
from core.records import Task
from core.run.queue import Received
from core.run.worker import RunStopped


def tried[AnswerT](read: Callable[[], AnswerT], wait: Callable[[float], None]) -> AnswerT:
    """The answer of a read, tried three times (X1). Only for a read: a write is never sent again (D-07)."""
    for pause in (0.5, 2):
        try:
            return read()
        except ServiceFailure:
            wait(pause)
    return read()


class Patient:
    """A handle that tries each read three times."""

    def __init__(self, service: ServiceReader, wait: Callable[[float], None]) -> None:
        self._service, self._wait = service, wait

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        return tried(partial(self._service.read, call), self._wait)


def day_of_the_run(router: ServiceReader) -> date:
    """The day the service works for, which is not the day on this machine's clock."""
    try:
        given = router.read(ServiceRead(route="/health")).get("as_of")
    except ServiceFailure as failed:  # its text is a route and a status
        raise RunStopped(f"the service is not ready: {failed}") from None
    try:
        return date.fromisoformat(str(given))
    except ValueError:
        raise RunStopped("the service gives no day to work for") from None


def served_policies(router: ServiceReader) -> dict[str, str]:
    """The text of every served policy, by its ID. Raises RunStopped when they cannot all be read."""
    try:
        listed: Any = router.read(ServiceRead(route="/v1/policies"))["policies"]
        ids = [str(row["policy_id"]) for row in listed]
        return {i: str(router.read(ServiceRead(route="/v1/policies/{id}", id=i))["text"]) for i in ids}
    except (ServiceFailure, LookupError, TypeError):
        raise RunStopped("the policies cannot be read") from None


def check_readers(
    tasks: Sequence[Received], on: date, models: ModelPort, checked: Callable[[Received], Received]
) -> None:
    """Has the first request with words read once. The reader tries every model before it gives up (§8.1).
    `checked` gives a request as any model may read it, so M9 has read it first (§5.4)."""
    for task in tasks:
        try:
            typed = Task.model_validate_json(json.dumps(checked(task)))
        except (ContractError, ServiceFailure):  # the second: IDs that the gateway refuses
            continue  # it ends as `clarify` when its turn comes
        if has_no_words(typed):
            continue
        framed = frame_request(typed, on, models)
        if isinstance(framed, Unframed) and framed.error.kind == "dependency_down":
            raise RunStopped("no reader model answers")
        return


WRITES_OFF = "writes_off"  # a file in a state folder that a run with writes off has worked in


def check_state_folder(folder: Path, *, writes_enabled: bool) -> None:
    """Opens the journal and writes one file beside it. The journal comes first: it marks a used folder."""
    try:
        with closing(open_journal(folder)) as journal, TemporaryFile(dir=folder):
            lost = journal.no_writes is not None
    except Exception as failed:  # its text may hold a path
        raise RunStopped(f"the state folder cannot be used: {type(failed).__name__}") from None
    if writes_enabled and (folder / WRITES_OFF).exists():
        raise RunStopped(
            "the state folder was used with writes off, so what that run finished would never be sent. "
            "Use a new folder, but only if nothing was written from this one: a new one would write it again"
        )
    if lost and writes_enabled:
        raise RunStopped(
            "the state folder is from an earlier run and its journal is lost, so nothing may be written. "
            "Use the right folder, or set ASSISTANT_WRITES_ENABLED=false to go on without writes"
        )
