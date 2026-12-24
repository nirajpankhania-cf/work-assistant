"""The process that works the requests, one at a time, and can be stopped in the middle of one (§8.3).

A call that never ends cannot be stopped from inside. Measured on 2026-12-23: a time limit looked at between
two nodes never ended a reply that drips one byte a second, and the HTTP library's own limit does not either.
Stopping the process always did. A stopped process sends nothing more, which a stopped thread cannot promise.
"""

import multiprocessing
import os
import signal
import sys
import threading
from collections.abc import Callable
from multiprocessing.connection import wait
from multiprocessing.process import BaseProcess

from core.contracts import OUTCOME, Outcome
from core.run.queue import Received

if sys.platform == "win32":  # Pipe() gives another class there
    from multiprocessing.connection import PipeConnection as Connection
else:
    from multiprocessing.connection import Connection

_NEW_PROCESS = multiprocessing.get_context("spawn")  # a copy of this process would copy its open files
Start = Callable[[], Callable[[Received, int], Outcome]]


class RunStopped(Exception):
    """The run cannot go on, whatever the next request is. The message is fixed words, so it may be shown."""


class Worker:
    """`start` runs once in the new process, so what it builds, such as a sign-in, serves every request."""

    def __init__(self, start: Start) -> None:
        self._start = start
        self._running: tuple[BaseProcess, Connection] | None = None

    def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
        """None: the request raised, took its process down, or was stopped when its seconds ran out."""
        _, pipe = self._running = self._running or self._begin()
        try:
            pipe.send((dict(task), attempt))
            if not pipe.poll(seconds):
                self.stop()
                return None
            said: str | RunStopped | None = pipe.recv()
        except (EOFError, OSError):  # the process is gone
            self.stop()
            return None
        if isinstance(said, RunStopped):
            raise said
        return OUTCOME.validate_json(said) if said else None

    def stop(self) -> None:
        """Ends the process now, whatever it is doing."""
        if self._running is not None:
            process, pipe = self._running
            process.kill()
            process.join()
            pipe.close()
            self._running = None

    def _begin(self) -> tuple[BaseProcess, Connection]:
        ours, theirs = _NEW_PROCESS.Pipe()
        process = _NEW_PROCESS.Process(target=_serve, args=(self._start, theirs), daemon=True)
        process.start()
        theirs.close()  # so that a process that ends closes the pipe, and we stop waiting for it
        return process, ours


def _serve(start: Start, pipe: Connection) -> None:
    """The life of the new process: one request in, one answer out."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is the run's to handle, and it stops this process
    threading.Thread(target=_end_with_the_run, daemon=True).start()
    try:
        work = start()
    except Exception as failed:  # its type alone: its text may hold a setting
        pipe.send(RunStopped(f"the worker could not start: {type(failed).__name__}"))
        return
    while True:
        task, attempt = pipe.recv()
        try:
            said: str | RunStopped | None = work(task, attempt).model_dump_json()
        except RunStopped as stopped:
            said = stopped
        except Exception:  # its text may hold anything, so it is not passed on
            said = None
        pipe.send(said)


def _end_with_the_run() -> None:
    """A killed run cannot stop its worker, which would go on with its request beside the next run."""
    run = multiprocessing.parent_process()
    if run is not None:
        wait([run.sentinel])
        os._exit(1)
