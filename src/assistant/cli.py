"""The `assistant` command (ARCHITECTURE.md §8.3, §9.1)."""

import argparse
from collections.abc import Sequence


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(prog="assistant")
    named = commands.add_subparsers(dest="command", required=True)
    named.add_parser("run", help="work through the whole queue and write submissions.json")
    return commands


def main(argv: Sequence[str] | None = None) -> int:
    parser().parse_args(argv)
    return 0
