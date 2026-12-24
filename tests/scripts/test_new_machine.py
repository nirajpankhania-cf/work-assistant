"""What a machine that has never seen this project shows, and that README.md says what to do about it.

A fresh clone of the current commit, in a path with a space. The commands are the README's own.
"""

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts.rehearse import URL, begin, command_in, filled, kill_all, new_machine, new_shell

pytestmark = pytest.mark.slow
ENDPOINT_SET = {"ASSISTANT_FOUNDRY_ENDPOINT": "https://nowhere.invalid"}
NOBODY_THERE = "http://127.0.0.1:9"


def _said(command: list[str], folder: Path, **settings: str) -> tuple[int, str]:
    done = subprocess.run(
        command,
        cwd=folder,
        env={**new_shell(os.environ), **settings},
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=100,
    )
    return done.returncode, done.stderr


@pytest.fixture(scope="module")
def clone(tmp_path_factory: pytest.TempPathFactory) -> Path:
    made = new_machine(tmp_path_factory.mktemp("machine"))
    code, said = _said(command_in(_readme(made), "install"), made)
    assert code == 0, said
    return made


def _readme(clone: Path) -> str:
    return (clone / "README.md").read_text(encoding="utf-8")


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port: int = server.getsockname()[1]
        return port


# ---------- the settings ----------
def _env_file(clone: Path, case: str) -> str | None:
    example = (clone / ".env.example").read_text(encoding="utf-8")
    return {
        "missing": None,
        "empty": "",
        "unfilled": example,
        "no endpoint": filled(example, {URL: NOBODY_THERE}),
        "no service": filled(example, {URL: NOBODY_THERE, **ENDPOINT_SET}),
    }[case]


@pytest.mark.parametrize(
    ("case", "says"),
    [
        ("missing", "No environment file found at"),
        ("empty", "give --service-url or set ASSISTANT_SERVICE_URL"),
        ("unfilled", "give --service-url or set ASSISTANT_SERVICE_URL"),
        ("no endpoint", "ASSISTANT_FOUNDRY_ENDPOINT is not set"),
        ("no service", "the service is not ready"),
    ],
    ids=str,
)
def test_run_with_settings_that_are_not_right_says_a_line_the_readme_explains(
    clone: Path, tmp_path: Path, case: str, says: str
) -> None:
    text = _env_file(clone, case)
    (clone / ".env").unlink(missing_ok=True)
    if text is not None:
        (clone / ".env").write_text(text, encoding="utf-8")

    code, said = _said([*command_in(_readme(clone), "run"), "--out", str(tmp_path / "out")], clone)

    assert (code, says in said, f"| `{says}` |" in _readme(clone)) == (2, True, True), said


# ---------- the install ----------
def test_install_with_the_network_off_and_a_warm_cache_works(clone: Path, tmp_path: Path) -> None:
    code, said = _said(
        command_in(_readme(clone), "install"),
        clone,
        UV_OFFLINE="1",
        UV_PROJECT_ENVIRONMENT=str(tmp_path / "again"),
    )

    assert (code, "work-assistant==" in said) == (0, True), said


@pytest.mark.parametrize(
    ("settings", "says"),
    [
        ({"UV_CACHE_DIR": "cold cache"}, ["requested data wasn't found in the cache"]),
        (
            {"UV_PYTHON": "3.11"},
            ["incompatible with the project's Python requirement", "No interpreter found"],
        ),  # is it there?
    ],
    ids=["cold cache", "another Python"],
)
def test_install_that_cannot_work_says_a_line_the_readme_explains(
    clone: Path, tmp_path: Path, settings: dict[str, str], says: list[str]
) -> None:
    code, said = _said(
        command_in(_readme(clone), "install"),
        clone,
        **settings,
        UV_OFFLINE="1",
        UV_PROJECT_ENVIRONMENT=str(tmp_path / "again"),
    )

    explained = all(f"`{each}`" in _readme(clone) for each in says)
    assert (code != 0, any(each in said for each in says), explained) == (True, True, True), said


# ---------- the mock ----------
@pytest.fixture
def served(clone: Path) -> Iterator[str]:
    """The README's own command, with the development data of this checkout and a free port."""
    port, data = _free_port(), Path(__file__).resolve().parents[2] / "data" / "dev"
    command = [*command_in(_readme(clone), "serve"), "--data", str(data), "--port", str(port)]
    process = begin(command, clone, new_shell(os.environ))
    yield f"http://127.0.0.1:{port}"
    kill_all(process)


def test_serve_command_of_the_readme_starts_the_mock(served: str) -> None:
    assert _health(served)["status"] == "ok"


def _health(url: str) -> dict[str, str]:
    for _ in range(100):  # until it listens
        try:
            with urllib.request.urlopen(f"{url}/health") as reply:
                answer: dict[str, str] = json.loads(reply.read())
                return answer
        except urllib.error.URLError:
            time.sleep(0.1)
    raise AssertionError("the mock did not start")
