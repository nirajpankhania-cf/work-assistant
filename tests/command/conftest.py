"""The recorded readings, made once, and the command run as its own process."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.command.readings import record
from tests.command.test_command import COMMAND

Finished = subprocess.CompletedProcess[str]


@pytest.fixture(scope="session")
def replies(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return record(tmp_path_factory.mktemp("replies"))


def command(url: str, out: Path, replies: Path, *more: str) -> list[str]:
    return [str(COMMAND), "run", "--service-url", url, "--out", str(out), "--replay", str(replies), *more]


def finished(url: str, out: Path, replies: Path, *more: str, wait: float = 100, **settings: str) -> Finished:
    """The command in a process of its own, started in the output folder and waited for."""
    out.mkdir(exist_ok=True)
    return subprocess.run(
        command(url, out, replies, *more),
        cwd=out,
        env={**os.environ, **settings},
        capture_output=True,
        text=True,
        check=False,
        timeout=wait,
    )
