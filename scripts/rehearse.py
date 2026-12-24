"""Rehearses the README on a machine that has never seen this project (PLAN.md section 9).

    uv run python scripts/rehearse.py           # the stand-in readings of tests/command
    uv run python scripts/rehearse.py --live    # the real readers. Needs .env and `az login`

It clones the current commit into a new folder, without the development data, and gives the commands that
README.md marks as rehearsed. The run is killed while a write is on its way, and the same command is given
again. The service is the assessors' mock, started here, and the last word is their checker's.
Exit 0: it passed. 1: something is wrong. 2: it could not be done.
"""

import argparse
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from threading import Event

ROOT = Path(__file__).resolve().parents[1]
NOT_IN_THE_HOLDOUT = ("data", "feedback", "dev", "policies")
URL = "ASSISTANT_SERVICE_URL"
ENDPOINT = "ASSISTANT_FOUNDRY_ENDPOINT"
READERS = (ENDPOINT, "ASSISTANT_MODEL_")
OURS = ("ASSISTANT_", "VIRTUAL_ENV", "PYTHON", "UV_")
KEPT = ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE")
WRITES_BEFORE_THE_KILL = 5
A_RUN = 3700  # seconds. The command ends by itself after 3600


class Stopped(Exception):
    """The rehearsal cannot go on. The message says what to do."""


def command_in(readme: str, name: str) -> list[str]:
    """A command of the README, so that the text a person follows is what runs."""
    block = re.search(rf"<!-- rehearsed: {name} -->\n```sh\n(.*?)\n```", readme, re.DOTALL)
    if block is None:
        raise Stopped(f"README.md has no block marked 'rehearsed: {name}'")
    return shlex.split(block[1].replace("\\\n", " "))


def place_of(option: str, command: Sequence[str]) -> int:
    """Where the value of this option stands."""
    if option not in command:
        raise Stopped(f"a command of README.md has no {option}")
    return command.index(option) + 1


def filled(example: str, values: Mapping[str, str]) -> str:
    """The example with these values filled in, as a person would do it."""
    for name, value in values.items():
        lines = example.splitlines()
        empty = [at for at, line in enumerate(lines) if line.removeprefix("# ") == f"{name}="]
        if not empty:
            raise Stopped(f".env.example has no empty line for {name}")
        lines[empty[0]] = f"{name}={value}"
        example = "\n".join(lines) + "\n"
    return example


def new_shell(environ: Mapping[str, str]) -> dict[str, str]:
    """This shell without our settings and without our Python, as a new machine has it."""
    return {name: value for name, value in environ.items() if name in KEPT or not name.startswith(OURS)}


def live_settings(env_file: str | None) -> dict[str, str]:
    """The lines of our own .env that the readers need. The rest would change what is rehearsed."""
    lines = [line.strip().partition("=") for line in (env_file or "").splitlines()]
    found = {name: value.strip() for name, _, value in lines if name.startswith(READERS) and value.strip()}
    if ENDPOINT not in found:
        raise Stopped(f"copy .env.example to .env and fill in {ENDPOINT}")
    return found


def need_tools(which: Callable[[str], str | None]) -> None:
    for tool in ("git", "uv"):
        if which(tool) is None:
            raise Stopped(f"{tool} is not installed. README.md, 'Install', says how to get it")


def wrong_in(*, queue: Sequence[str], named: Sequence[str], written: Sequence[str]) -> list[str]:
    """What a kill must not cost: a request without its one object, or a second write."""
    wrong = [f"{each} was written {n} times" for each, n in sorted(Counter(written).items()) if n > 1]
    if sorted(named) != sorted(queue):
        said = f"{len(queue)} requests, but the file does not name each of them once ({len(named)} objects)"
        wrong.append(said)
    return wrong


def begin(command: Sequence[str], folder: Path, shell: Mapping[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(command, cwd=folder, env=shell, start_new_session=True)


def kill_all(process: subprocess.Popen[bytes]) -> None:
    """Ends the command and everything it started, as a machine that stops does. `uv run` has a child."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait(30)


def killed_at(moment: Event, process: subprocess.Popen[bytes]) -> bool:
    """Waits for the moment and kills the command. False: it ended before, or the moment never came."""
    end = time.monotonic() + A_RUN
    try:
        while not moment.wait(0.2) and process.poll() is None and time.monotonic() < end:
            pass
    finally:
        if process.poll() is None:
            kill_all(process)
    return moment.is_set()


def give(command: Sequence[str], folder: Path, shell: Mapping[str, str]) -> int:
    print(f"$ {shlex.join(command)}", flush=True)
    process = begin(command, folder, shell)
    try:
        return process.wait(A_RUN)
    finally:
        if process.poll() is None:
            kill_all(process)


def new_machine(folder: Path) -> Path:
    """The current commit in a path with a space, without what the holdout does not have."""
    clone = folder / "a new machine" / "work assistant"
    commit = _git(ROOT, "rev-parse", "HEAD")
    if _git(ROOT, "status", "--porcelain", "--untracked-files=no"):
        print("warning: changes that are not committed are not rehearsed")
    _git(ROOT, "clone", "--quiet", "--no-checkout", str(ROOT), str(clone))
    _git(clone, "checkout", "--quiet", "--detach", commit)
    for name in NOT_IN_THE_HOLDOUT:
        if (clone / name).exists():
            shutil.rmtree(clone / name)
    print(f"rehearsing {commit[:7]}")
    return clone


def _git(folder: Path, *asked: str) -> str:
    done = subprocess.run(["git", *asked], cwd=folder, capture_output=True, text=True, check=False)
    if done.returncode:
        raise Stopped(f"git {asked[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def rehearse(folder: Path, *, live: bool) -> list[str]:
    """What went wrong, in words. Nothing: the rehearsal passed."""
    # The mock, its relay and the stand-ins are the tests' own. They read the development data here.
    from core.gateway.client import read_queue
    from tests.command.readings import record
    from tests.command.relay import relaying
    from tests.joined.mock import serving

    settings = live_settings(_text(ROOT / ".env")) if live else {}
    clone, shell = new_machine(folder), new_shell(os.environ)
    readme = (clone / "README.md").read_text(encoding="utf-8")
    install, run, score = (command_in(readme, name) for name in ("install", "run", "score"))
    out = clone / run[place_of("--out", run)]
    if not live:
        run += ["--replay", str(record(folder))]

    started = time.monotonic()
    if code := give(install, clone, shell):
        return [f"the install ended with {code}"]
    print(f"installed in {time.monotonic() - started:.0f} s")

    with serving(folder / "mock.sqlite") as mock:

        def is_the_sixth_write(method: str, path: str) -> bool:
            is_write = path.startswith(("/v1/timesheets", "/v1/travel/requests", "/v1/it/tickets"))
            return method == "POST" and is_write and len(mock.writes()) == WRITES_BEFORE_THE_KILL

        with relaying(mock, is_the_sixth_write) as relay:  # its reply never ends, so the kill comes in time
            example = (clone / ".env.example").read_text(encoding="utf-8")
            env_file = clone / ".env"
            env_file.write_text(filled(example, {**settings, URL: relay.url}), encoding="utf-8")
            try:
                started = time.monotonic()
                print(f"$ {shlex.join(run)}", flush=True)
                process = begin(run, clone, shell)
                if not killed_at(relay.held, process):
                    return [f"the run ended with {process.returncode} before it could be killed"]
                print(f"killed after {time.monotonic() - started:.0f} s, with a write on its way")
                started = time.monotonic()
                code = give(run, clone, shell)
                print(f"resumed for {time.monotonic() - started:.0f} s")
            finally:
                env_file.unlink()  # it may hold the endpoint
        submission = out / "submissions.json"
        if code or not submission.is_file():
            return [f"the second run ended with {code}"]
        rows = json.loads(submission.read_text(encoding="utf-8"))
        wrong = wrong_in(
            queue=[task["task_id"] for task in read_queue(mock.url)["tasks"]],
            named=[row["task_id"] for row in rows],
            written=[row["task_id"] for row in mock.writes()],
        )
        print(f"{len(rows)} objects, {len(mock.writes())} writes")
    ours = {"--submission": submission, "--state": folder / "mock.sqlite", "--report": folder / "report.json"}
    for name, path in ours.items():
        score[place_of(name, score)] = str(path)
    if code := give(score, ROOT, shell):
        wrong.append(f"the assessors' checker ended with {code}")
    return wrong


def _text(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def main() -> int:
    options = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    options.add_argument("--live", action="store_true", help="use the real readers")
    options.add_argument("--keep", action="store_true", help="keep the folder, to look at what happened")
    given = options.parse_args()
    try:
        need_tools(shutil.which)
        with tempfile.TemporaryDirectory(delete=not given.keep, ignore_cleanup_errors=True) as made:
            wrong = rehearse(Path(made), live=given.live)
            if given.keep:
                print(f"kept in {made}")
    except Stopped as stopped:
        print(f"rehearse: {stopped}", file=sys.stderr)
        return 2
    for each in wrong:
        print(f"WRONG: {each}")
    print("the rehearsal failed" if wrong else "the rehearsal passed")
    return int(bool(wrong))


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if isinstance(sys.stdout, io.TextIOWrapper):  # so that our lines and the commands' come in order
        sys.stdout.reconfigure(line_buffering=True)
    sys.exit(main())
