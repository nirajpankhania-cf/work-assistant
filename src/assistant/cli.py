"""The `assistant` command (ARCHITECTURE.md §8.3, §9.1)."""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from assistant.agents import models_for
from core.gateway.client import read_queue
from core.ports.service import ServiceFailure
from core.run.queue import Received
from core.run.start import check_state_folder
from core.run.worker import RunStopped


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(prog="assistant")
    named = commands.add_subparsers(dest="command", required=True)
    run = named.add_parser("run", help="work through the whole queue and write submissions.json")
    run.add_argument(
        "--out", type=Path, required=True, help="the output folder. The same folder again resumes"
    )
    run.add_argument("--service-url", help="the company service. Default: ASSISTANT_SERVICE_URL")
    run.add_argument("--replay", type=Path, help="play back recorded model replies. Local service only")
    return commands


def main(argv: Sequence[str] | None = None) -> int:
    """Exit 0: the output file is complete. 2: the run did not start or cannot go on."""
    options = parser().parse_args(argv)
    try:
        return run(options, os.environ)
    except RunStopped as stopped:
        return _failed(2, str(stopped))


def run(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    url = options.service_url or settings.get("ASSISTANT_SERVICE_URL", "")
    if not url:
        raise RunStopped("give --service-url or set ASSISTANT_SERVICE_URL")
    writes_enabled = _writes_enabled(settings)
    state_folder = Path(settings.get("ASSISTANT_STATE_DIR") or options.out / "state")
    check_state_folder(state_folder, writes_enabled=writes_enabled)
    models_for(url, options.replay, settings)
    _queue(url)
    return 0


def _queue(url: str) -> Received:
    """The one read of the run that has no task ID to send (§7.2)."""
    try:
        return read_queue(url)
    except ServiceFailure as failed:  # its text is a route and a status
        raise RunStopped(f"the service is not ready: {failed}") from None


def _writes_enabled(settings: Mapping[str, str]) -> bool:
    """The kill switch (§5.6). A value that is not understood stops the run: a guess could write."""
    match settings.get("ASSISTANT_WRITES_ENABLED", "").strip().lower():
        case "" | "true" | "1" | "yes":
            return True
        case "false" | "0" | "no":
            return False
    raise RunStopped("ASSISTANT_WRITES_ENABLED is neither true nor false")


def _failed(code: int, why: str) -> int:
    print(f"assistant: {why}", file=sys.stderr, flush=True)
    return code
