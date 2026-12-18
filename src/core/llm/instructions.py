"""The instructions of every model call, one file for each call and version: `prompts/M1_v1.md` (§2.4)."""

from pathlib import Path
from typing import cast, get_args

from core.ports.model import CallId

_FOLDER = Path(__file__).with_name("prompts")


def instructions(folder: Path = _FOLDER) -> dict[tuple[CallId, str], str]:
    found: dict[tuple[CallId, str], str] = {}
    for path in sorted(folder.glob("*.md")):
        call_id, _, version = path.stem.partition("_")
        if call_id not in get_args(CallId) or not version:
            raise ValueError(f"{path.stem} names no model call and version")
        found[cast(CallId, call_id), version] = path.read_text(encoding="utf-8").strip()
    return found
