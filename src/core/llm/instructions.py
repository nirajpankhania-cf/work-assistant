"""The instructions of every model call, one file for each call and version: `prompts/M1_v1.md` (§2.4)."""

from pathlib import Path

from core.ports.model import CallId

_FOLDER = Path(__file__).with_name("prompts")


def instructions(folder: Path = _FOLDER) -> dict[tuple[CallId, str], str]:
    return {}
