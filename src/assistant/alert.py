"""The one way an alert reaches the operator (ARCHITECTURE.md §8.3, D-91): a file and a Mac notification.

The command adds the exit code. Each way is tried whatever became of the other, and says so when it failed.
"""

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

ALERT = 3  # the exit code. 0, 1, 2 and 130 have a meaning already, and argparse gives 2
OSASCRIPT = Path("/usr/bin/osascript")  # on every Mac
# The title and the text are arguments of the script and no part of it, so nothing in them can be run.
_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")

# Shows a title and a text. Gives the reason when it could not.
Notify = Callable[[str, str], str | None]


class Alert(NamedTuple):
    """Fixed words, times and counts. Never an ID, a request's words or the text of an exception."""

    name: str  # in the name of its file, so that two kinds of alert never share one
    title: str
    text: str


def raise_alert(alert: Alert, out: Path, state_folder: Path, notify: Notify) -> tuple[str, ...]:
    """Tries the file and the notification, and returns a line about each."""
    kept = _write(alert, _file(alert.name, out), state_folder)
    problem = notify(alert.title, alert.text)
    return kept, f"alert notification: {f'FAILED, {problem}' if problem else 'sent'}"


def all_clear(name: str, out: Path) -> tuple[str, ...]:
    """Takes the file away, so that a file there always means an alert that still stands."""
    file = _file(name, out)
    try:
        file.unlink()
    except (FileNotFoundError, NotADirectoryError):
        return ()
    except OSError:
        return (f"warning: this alert is over, but its file cannot be removed: {file}",)
    return ("the earlier alert is over, so its file is removed",)


def stands(name: str, out: Path) -> bool:
    return os.path.exists(_file(name, out))


def _write(alert: Alert, file: Path, state_folder: Path) -> str:
    try:
        # A new file there would make the next run take its journal for a lost one, and send nothing (§5.5).
        if file.resolve().is_relative_to(state_folder.resolve()):
            return "alert file: FAILED, it would be in the state folder"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"ALERT: {alert.title}\n{alert.text}\n", encoding="utf-8")
    except Exception:  # its text may hold anything
        return "alert file: FAILED, it cannot be written"
    return f"alert file: {file}"


def _file(name: str, out: Path) -> Path:
    """Beside the run folder, which may not exist. Inside it, it could be taken for the state of a run."""
    folder = Path(os.path.abspath(out))
    return folder.parent / f"{folder.name}.{name}.alert.txt"


def notify(program: Path, title: str, text: str, *, seconds: float = 10) -> str | None:
    """Shows a Mac notification with `program`, which is OSASCRIPT outside the tests. None: it is sent."""
    script = [part for line in _SCRIPT for part in ("-e", line)]
    try:
        subprocess.run(
            [str(program), *script, "--", title, text],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=seconds,
            check=True,
        )
    except FileNotFoundError:
        return "this is not a Mac, or it has no osascript"
    except (OSError, subprocess.SubprocessError):
        return "osascript did not show it"
    return None
