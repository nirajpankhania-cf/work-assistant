"""One case of a generated world: what the mock serves, what the checker expects, and how the run is hurt."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from evals.worlds.names import Names

Json = dict[str, Any]


@dataclass(frozen=True)
class Kill:
    """Kills the command while a POST to this route is held. Then the same command is given again."""

    route: str  # a pattern for the whole path
    arrives: bool  # whether the call reached the service before the kill


@dataclass(frozen=True)
class Case:
    name: str
    world: Json
    labels: Json
    tasks: tuple[str, ...]  # the requests of the world that this case runs
    names: Names = field(default_factory=lambda: Names({}))  # from the development names to this world's
    private: tuple[str, ...] = ()  # canaries. None may stand in anything the assistant wrote
    foreign: tuple[str, ...] = ()  # old names. The same
    kills: tuple[Kill, ...] = ()
    unsettled: Mapping[str, str] = field(default_factory=dict)  # a request, and what a person must decide
    planted: tuple[tuple[str, str, str], ...] = ()  # a text, a request, and the service data it stands in
    twin: str = ""  # the case whose facts, drafts, questions and writes must be the same
