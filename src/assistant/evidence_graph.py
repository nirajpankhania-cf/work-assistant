"""`assistant graph`: the evidence behind one request of a finished run, as a picture (D-70)."""

from pathlib import Path

from core.graph.drawing import drawing
from core.graph.export import UnknownTask, mermaid, picture
from core.graph.sqlite_store import saved_graph
from core.run.worker import RunStopped


def draw(out: Path, graph_file: Path, task_id: str) -> str:
    """Writes the drawing and the Mermaid text to `out` and returns the line to show. Raises RunStopped."""
    try:
        found = picture(task_id, *saved_graph(graph_file, task_id))
    except UnknownTask:
        raise RunStopped("there is no saved graph of that request there") from None
    page = out / f"graph-{task_id}.html"
    page.write_text(drawing(found), encoding="utf-8")
    page.with_suffix(".mmd").write_text(mermaid(found), encoding="utf-8")
    return f"{len(found.boxes)} boxes and {len(found.links)} links. The picture is {page}"
