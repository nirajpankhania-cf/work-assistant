"""The `assistant` command as a person starts it: its own process, from the installed script."""

import subprocess
import sys
from pathlib import Path

COMMAND = Path(sys.executable).with_name("assistant")


def test_assistant_command_from_another_folder_offers_run(tmp_path: Path) -> None:
    # Some machines already have another program with this name, so the project's own must be installed.
    shown = subprocess.run([COMMAND, "--help"], cwd=tmp_path, capture_output=True, text=True, check=False)

    assert "run" in shown.stdout
