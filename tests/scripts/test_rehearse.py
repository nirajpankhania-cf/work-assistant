"""The parts of the rehearsal that decide something: the commands it takes, the settings, the verdict."""

import os
import socket
import sys
from pathlib import Path
from threading import Event

import pytest

from scripts.rehearse import (
    Stopped,
    begin,
    command_in,
    filled,
    kill_all,
    killed_at,
    live_settings,
    need_tools,
    new_shell,
    place_of,
    wrong_in,
)

README = """
Text.

<!-- rehearsed: run -->
```sh
uv run assistant run --out "runs/a day"
```

<!-- rehearsed: score -->
```sh
uv run python tools/evaluate.py --data data/dev \\
  --report report.json
```
"""


# ---------- the commands of the README ----------
def test_command_in_marked_block_is_given_as_arguments() -> None:
    assert command_in(README, "run") == ["uv", "run", "assistant", "run", "--out", "runs/a day"]


def test_command_in_block_with_a_continued_line_is_one_command() -> None:
    assert command_in(README, "score")[-4:] == ["--data", "data/dev", "--report", "report.json"]


def test_command_in_readme_without_the_block_says_which_is_missing() -> None:
    with pytest.raises(Stopped, match=r"README\.md has no block marked 'rehearsed: install'"):
        command_in(README, "install")


def test_place_of_an_option_the_command_lacks_says_which() -> None:
    with pytest.raises(Stopped, match=r"a command of README\.md has no --out"):
        place_of("--out", ["uv", "run"])


# ---------- the settings of the new machine ----------
def test_filled_puts_each_value_on_the_line_the_example_has_for_it() -> None:
    example = "# Required\nASSISTANT_SERVICE_URL=\nASSISTANT_FOUNDRY_ENDPOINT=\n"

    assert filled(example, {"ASSISTANT_SERVICE_URL": "http://a"}) == example.replace("URL=", "URL=http://a")


def test_filled_with_an_optional_setting_takes_its_line_out_of_the_comment() -> None:
    example = "# Optional\n# ASSISTANT_MODEL_READER_MID=\n"

    assert (
        filled(example, {"ASSISTANT_MODEL_READER_MID": "m"}) == "# Optional\nASSISTANT_MODEL_READER_MID=m\n"
    )


def test_filled_with_a_setting_the_example_lacks_says_which() -> None:
    with pytest.raises(Stopped, match=r"\.env\.example has no empty line for ASSISTANT_SERVICE_URL"):
        filled("# Required\n", {"ASSISTANT_SERVICE_URL": "http://a"})


def test_shell_of_a_new_machine_keeps_nothing_of_ours() -> None:
    ours = {
        "ASSISTANT_WRITES_ENABLED": "false",
        "VIRTUAL_ENV": "x",
        "PYTHONPATH": "x",
        "UV_PYTHON": "3.13",
        "UV_NO_SYNC": "1",
    }

    assert new_shell({**ours, "PATH": "/bin", "HOME": "/me"}) == {"PATH": "/bin", "HOME": "/me"}


def test_shell_of_a_new_machine_keeps_where_the_downloads_are() -> None:
    cache = {"UV_CACHE_DIR": "/cache", "UV_OFFLINE": "1", "UV_PYTHON_INSTALL_DIR": "/pythons"}

    assert new_shell(cache) == cache


# ---------- the settings of a live rehearsal ----------
LIVE = "ASSISTANT_SERVICE_URL=http://theirs\nASSISTANT_FOUNDRY_ENDPOINT=https://ours.invalid\n"


def test_live_settings_are_the_reader_lines_alone() -> None:
    kept = "# note\nASSISTANT_WRITES_ENABLED=false\nASSISTANT_STATE_DIR=/s\nASSISTANT_MODEL_READER_MID=m\n"

    assert live_settings(LIVE + kept) == {
        "ASSISTANT_FOUNDRY_ENDPOINT": "https://ours.invalid",
        "ASSISTANT_MODEL_READER_MID": "m",
    }


@pytest.mark.parametrize(
    "text", [None, "", "ASSISTANT_FOUNDRY_ENDPOINT=\n"], ids=["none", "empty", "unfilled"]
)
def test_live_settings_without_an_endpoint_say_what_to_do(text: str | None) -> None:
    with pytest.raises(Stopped, match=r"copy \.env\.example to \.env and fill in ASSISTANT_FOUNDRY_ENDPOINT"):
        live_settings(text)


# ---------- the tools ----------
def test_missing_uv_says_how_to_get_it() -> None:
    with pytest.raises(Stopped, match=r"uv is not installed\. README\.md, 'Install', says how to get it"):
        need_tools(lambda tool: None if tool == "uv" else f"/bin/{tool}")


# ---------- the verdict ----------
def test_wrong_in_a_whole_file_with_one_write_each_is_nothing() -> None:
    assert wrong_in(queue=["A", "B"], named=["B", "A"], written=["A"]) == []


@pytest.mark.parametrize(
    "named", [["A"], ["A", "B", "B"], ["A", "B", "C"]], ids=["short", "double", "strange"]
)
def test_wrong_in_a_file_without_one_object_per_request_is_said(named: list[str]) -> None:
    [said] = wrong_in(queue=["A", "B"], named=named, written=[])

    assert said == f"2 requests, but the file does not name each of them once ({len(named)} objects)"


def test_wrong_in_a_second_write_names_the_request() -> None:
    assert wrong_in(queue=["A"], named=["A"], written=["A", "A"]) == ["A was written 2 times"]


# ---------- the kill (slow: it starts processes) ----------
CHILD = "import socket, sys; s = socket.create_connection(('127.0.0.1', int(sys.argv[1]))); s.recv(1)"
PARENT = "import subprocess, sys; subprocess.run([sys.executable, '-c', *sys.argv[1:]])"


def _ended(child: socket.socket) -> bool:
    """The other end is gone. A process that is still there says nothing, and the wait runs out."""
    try:
        return child.recv(1) == b""
    except ConnectionResetError:
        return True
    except TimeoutError:
        return False


@pytest.mark.slow
def test_kill_all_ends_the_process_that_the_command_started() -> None:
    # `uv run` starts the assistant as its child. A kill of uv alone would leave the assistant at work.
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(20)
        process = begin(
            [sys.executable, "-c", PARENT, CHILD, str(server.getsockname()[1])], Path.cwd(), {**os.environ}
        )
        child, _ = server.accept()
        with child:
            child.settimeout(5)
            kill_all(process)

            assert _ended(child)


class _CtrlC(Event):
    def wait(self, timeout: float | None = None) -> bool:
        raise KeyboardInterrupt


@pytest.mark.slow
def test_killed_at_when_a_person_presses_ctrl_c_leaves_no_command_at_work() -> None:
    # The command has a session of its own, so the terminal's Ctrl-C does not reach it.
    process = begin([sys.executable, "-c", "import time; time.sleep(20)"], Path.cwd(), {**os.environ})

    with pytest.raises(KeyboardInterrupt):
        killed_at(_CtrlC(), process)

    assert process.poll() is not None
