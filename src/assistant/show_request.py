"""`assistant show`: a finished run as one page, on which a person watches one request at a time."""

from pathlib import Path

from core.journal import JournalUnread, only_reading
from core.report.kept import kept_about
from core.report.show_page import page
from core.run.worker import RunStopped

PAGE = "show.html"


def show(out: Path, state_folder: Path, graph_file: Path) -> str:
    """Writes the page to `out` and returns the line to show. Raises RunStopped."""
    try:
        with only_reading(state_folder) as journal:
            found = [
                kept_about(state_folder, graph_file, journal, task_id, starts)
                for task_id, starts in journal.started_tasks().items()
            ]
    except JournalUnread:
        raise RunStopped("there is no journal of a run to read there") from None
    (out / PAGE).write_text(page(found), encoding="utf-8")
    return f"{len(found)} requests. The page is {out / PAGE}"
