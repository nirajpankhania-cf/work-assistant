"""What the kernel hands a specialist that no named query can find (D-54).

A specialist can read a node by its ID and run the named queries. Neither lists what a search found, so each
is left under an ID the specialist can work out.
"""

from collections.abc import Callable

from core.contracts import RequestFrame
from core.graph.build import GraphBuilder
from core.ports.graph_store import TaskGraph
from core.ports.service import ServiceReader

# Reads one workflow's evidence into the graph. The reader is the Evidence agent's, so its allowlist holds.
Evidence = Callable[[ServiceReader, GraphBuilder, TaskGraph, RequestFrame], None]
