"""`scripts/phoenix.sh`, with a stand-in for `uvx` that keeps what it was given. It starts no Phoenix."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "phoenix.sh"
STAND_IN = """#!/bin/sh
echo "args $*"
echo "in $(pwd)"
env
"""


def _started(folder: Path, *ports: str, **settings: str) -> subprocess.CompletedProcess[str]:
    """The script, in a copy of the repository that holds nothing else."""
    (folder / "scripts").mkdir()
    (folder / "scripts" / SCRIPT.name).write_bytes(SCRIPT.read_bytes())
    (folder / "bin").mkdir()
    (folder / "bin" / "uvx").write_text(STAND_IN, encoding="utf-8")
    (folder / "bin" / "uvx").chmod(0o755)
    return subprocess.run(
        ["sh", str(folder / "scripts" / SCRIPT.name), *ports],
        env={"HOME": str(folder), "PATH": f"{folder / 'bin'}{os.pathsep}/usr/bin:/bin", **settings},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def test_phoenix_starts_on_this_machine_with_nothing_that_calls_out(tmp_path: Path) -> None:
    said = _started(tmp_path).stdout.splitlines()

    assert "args --python 3.12 --from arize-phoenix==23.5.0 phoenix serve" in said
    assert {
        "PHOENIX_HOST=127.0.0.1",
        "PHOENIX_PORT=6006",
        "PHOENIX_GRPC_PORT=4317",
        "PHOENIX_TELEMETRY_ENABLED=false",
        "PHOENIX_ALLOW_EXTERNAL_RESOURCES=false",
        "PHOENIX_DISABLE_AGENT_ASSISTANT=true",
    } <= set(said)


def test_phoenix_is_given_none_of_our_settings(tmp_path: Path) -> None:
    planted = {name: "planted" for name in ("AZURE_CLIENT_SECRET", "ASSISTANT_SERVICE_URL", "HTTP_PROXY")}

    said = _started(tmp_path, PHOENIX_HOST="0.0.0.0", **planted).stdout

    assert "planted" not in said
    assert "0.0.0.0" not in said


def test_phoenix_keeps_its_data_where_git_does_not_look(tmp_path: Path) -> None:
    said = _started(tmp_path).stdout.splitlines()

    folder = (tmp_path / ".state" / "phoenix").resolve()
    assert folder.is_dir()
    assert {f"PHOENIX_WORKING_DIR={folder}", f"in {folder}"} <= set(said)


def test_phoenix_takes_other_ports(tmp_path: Path) -> None:
    said = _started(tmp_path, "8821", "8822").stdout.splitlines()

    assert {"PHOENIX_PORT=8821", "PHOENIX_GRPC_PORT=8822"} <= set(said)


@pytest.mark.parametrize("asked", ["--help", "-h"])
def test_help_says_that_the_first_start_downloads(tmp_path: Path, asked: str) -> None:
    done = _started(tmp_path, asked)

    assert (done.returncode, "The first start downloads" in done.stdout) == (0, True)
    assert "args" not in done.stdout
