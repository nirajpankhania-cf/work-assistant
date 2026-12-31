"""`scripts/phoenix.sh`, with a stand-in for `uvx` that keeps what it was given. It starts no Phoenix."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "phoenix.sh"
SERVE = "--python 3.12 --from arize-phoenix==23.5.0 phoenix serve"
DOWNLOADS = "Phoenix 23.5.0 is not on this machine yet. Downloading it, about 650 MB on disk."
KEEPS_THE_CALL = """#!/bin/sh
echo "$*" >>"$HOME/calls"
"""
STARTS = """echo "args $*"
echo "in $(pwd)"
env
"""
STAND_IN = KEEPS_THE_CALL + STARTS

# What uv 0.14.0 says offline when the package, one of its files or Python 3.12 is not on the machine.
NOT_THERE = {
    "package": "hint: Packages were unavailable because the network was disabled.",
    "file": "cause: Network connectivity is disabled, but the requested data wasn't found in the cache",
    "python": "hint: A managed Python download is available for Python 3.12, but uv is set to offline mode",
}


def _failing(offline_call: str, said: str) -> str:
    """A stand-in that fails, with those words, for an offline call that ends like that."""
    fails = f"""case "$*" in --offline*"{offline_call}") echo "{said}" >&2; exit 7 ;; esac\n"""
    return KEEPS_THE_CALL + fails + STARTS


def _started(
    folder: Path, *ports: str, uvx: str = STAND_IN, **settings: str
) -> subprocess.CompletedProcess[str]:
    """The script, in a copy of the repository that holds nothing else."""
    (folder / "scripts").mkdir()
    (folder / "scripts" / SCRIPT.name).write_bytes(SCRIPT.read_bytes())
    (folder / "bin").mkdir()
    (folder / "bin" / "uvx").write_text(uvx, encoding="utf-8")
    (folder / "bin" / "uvx").chmod(0o755)
    return subprocess.run(
        ["sh", str(folder / "scripts" / SCRIPT.name), *ports],
        env={"HOME": str(folder), "PATH": f"{folder / 'bin'}{os.pathsep}/usr/bin:/bin", **settings},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def _calls(folder: Path) -> list[str]:
    """What each call of `uvx` was given, in order."""
    return (folder / "calls").read_text(encoding="utf-8").splitlines()


def test_phoenix_that_is_installed_starts_with_no_online_call(tmp_path: Path) -> None:
    _started(tmp_path)

    calls = _calls(tmp_path)
    assert calls[-1] == f"--offline {SERVE}"
    assert [call for call in calls if "--offline" not in call] == []


@pytest.mark.parametrize("missing", NOT_THERE)
def test_phoenix_that_is_not_installed_says_so_before_the_online_call(tmp_path: Path, missing: str) -> None:
    said = _started(tmp_path, uvx=_failing("", NOT_THERE[missing])).stdout.splitlines()

    assert said[:2] == [DOWNLOADS, f"args {SERVE}"]


@pytest.mark.parametrize("offline_call", ["python -V", "phoenix serve"], ids=["look", "start"])
def test_phoenix_whose_offline_start_fails_ends_with_that_failure(tmp_path: Path, offline_call: str) -> None:
    done = _started(tmp_path, uvx=_failing(offline_call, "error: the disk is full"))

    assert (done.returncode, done.stderr) == (7, "error: the disk is full\n")
    assert [call for call in _calls(tmp_path) if "--offline" not in call] == []


def test_phoenix_starts_on_this_machine_with_nothing_that_calls_out(tmp_path: Path) -> None:
    said = _started(tmp_path).stdout.splitlines()

    assert f"args --offline {SERVE}" in said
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
