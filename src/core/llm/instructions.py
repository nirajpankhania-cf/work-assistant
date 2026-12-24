"""The instructions of every model call, by call and version (§2.4).

One file each, such as `prompts/M1_v1.md`. The Evidence agent's are in `prompts/evidence.py`.
"""

from pathlib import Path
from typing import cast, get_args

from core.llm.prompts.evidence import EVIDENCE_PROMPTS
from core.ports.model import CallId

_FOLDER = Path(__file__).with_name("prompts")


def instructions(folder: Path | None = None) -> dict[tuple[CallId, str], str]:
    """All of them. `folder`: the files of that folder alone."""
    found = {} if folder else dict(EVIDENCE_PROMPTS)
    for path in sorted((folder or _FOLDER).glob("*.md")):
        call_id, _, version = path.stem.partition("_")
        if call_id not in get_args(CallId) or not version:
            raise ValueError(f"{path.stem} names no model call and version")
        found[cast(CallId, call_id), version] = path.read_text(encoding="utf-8").strip()
    return found
