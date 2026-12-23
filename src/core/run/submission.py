"""The one file a run hands over: an outcome for every request, in queue order (§6.1, §8.3)."""

import json
import os
from collections.abc import Iterable
from pathlib import Path

from core.contracts import Outcome

SUBMISSION = "submissions.json"


def write_submission(folder: Path, outcomes: Iterable[Outcome]) -> None:
    """Raises OSError when the folder takes no file."""
    rows = [outcome.model_dump(mode="json") for outcome in outcomes]
    folder.mkdir(parents=True, exist_ok=True)
    new = folder / f"{SUBMISSION}.new"
    try:
        with new.open("w", encoding="utf-8") as file:
            json.dump(rows, file, ensure_ascii=False, indent=1)
            file.flush()
            os.fsync(file.fileno())  # on disk before the rename, so a power cut cannot leave an empty file
        new.replace(folder / SUBMISSION)
    finally:
        new.unlink(missing_ok=True)
