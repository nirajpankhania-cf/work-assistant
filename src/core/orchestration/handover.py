"""What the kernel hands a specialist that no named query can find (D-54).

A specialist can read a node by its ID and run the named queries. Neither lists what a search found, so each
is left under an ID the specialist can work out.
"""

from collections.abc import Callable

from core.contracts import About, Id, RequestFrame
from core.graph.build import GraphBuilder
from core.ports.graph_store import TaskGraph
from core.ports.service import ServiceReader

# Reads one workflow's evidence into the graph. The reader is the Evidence agent's, so its allowlist holds.
Evidence = Callable[[ServiceReader, GraphBuilder, TaskGraph, RequestFrame], None]


def answer_pointer(about: About) -> Id:
    """The node that names the answer to a question about this. The service picks an answer's own ID."""
    return f"{about.key}:answer"
