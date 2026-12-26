"""`assistant view`: each request of a finished run on one screen, from the files it left (D-71)."""

from pathlib import Path

from core.journal import JournalUnread
from core.report.story import stories_of
from core.report.viewer import viewer
from core.run.worker import RunStopped

VIEWER = "viewer.html"


def view(out: Path, state_folder: Path) -> str:
    """Writes the page to `out` and returns the line to show. Raises RunStopped."""
    try:
        stories = stories_of(state_folder)
    except JournalUnread:
        raise RunStopped("there is no journal of a run to read there") from None
    (out / VIEWER).write_text(viewer(stories), encoding="utf-8")
    return f"{len(stories)} requests. The page is {out / VIEWER}"
