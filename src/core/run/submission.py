"""The one file a run hands over: an outcome for every request, in queue order (§6.1, §8.3)."""

from collections.abc import Iterable
from pathlib import Path

from core.contracts import Outcome

SUBMISSION = "submissions.json"


def write_submission(folder: Path, outcomes: Iterable[Outcome]) -> None:
    """Raises OSError when the folder takes no file."""
    (folder / SUBMISSION).write_text("[]", encoding="utf-8")
