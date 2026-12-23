"""The `assistant` command (ARCHITECTURE.md §8.3, §9.1)."""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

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
    _writes_enabled(settings)
    return 0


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
