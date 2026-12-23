"""The `assistant` command (ARCHITECTURE.md §8.3, §9.1)."""

import argparse
from collections.abc import Sequence
from pathlib import Path


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(prog="assistant")
    named = commands.add_subparsers(dest="command", required=True)
    run = named.add_parser("run", help="work through the whole queue and write submissions.json")
    run.add_argument(
        "--out", type=Path, required=True, help="the output folder. The same folder again resumes"
    )
    run.add_argument("--service-url", help="the company service. Default: ASSISTANT_SERVICE_URL")
    return commands


def main(argv: Sequence[str] | None = None) -> int:
    parser().parse_args(argv)
    return 0
