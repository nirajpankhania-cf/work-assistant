"""What this assistant is made of: the plug-ins, the readers and the policy numbers (ARCHITECTURE.md §2.5).

The kernel may not import a plug-in, so the parts meet here. A new workflow is one more entry in PLUG_INS.
"""

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from time import monotonic, sleep
from typing import Any, Literal

from core.agents.router import Unframed, frame_request
from core.contracts import Id, Outcome, PolicyParams, RequestFrame, Shape, Workflow
from core.guards.preflight import Estimate
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import AzureFoundry, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.recording import Replay, ReplayError
from core.llm.roles import RoleError, deployments
from core.orchestration.handover import Evidence
from core.orchestration.registry import WorkflowSpec, load_specs
from core.ports.model import ModelCall, ModelPort, ModelReply
from core.ports.service import ServiceFailure
from core.records import Task
from core.router.governing import governing
from core.run.queue import Received
from core.run.task import Agents, Settings, run_task
from core.run.worker import RunStopped
from workflows.it.evidence import evidence as it_evidence
from workflows.it.history import history_reader
from workflows.it.spec import it_spec
from workflows.travel.evidence import evidence as travel_evidence
from workflows.travel.preferences import preference_reader
from workflows.travel.rules import estimate
from workflows.travel.spec import travel_spec

ENDPOINT = "ASSISTANT_FOUNDRY_ENDPOINT"
Wait = Callable[[int], None]
# The policy numbers as they were on 2026-12-14 (D-08). A run uses these until M8 reads the served ones.
BUILT_IN = PolicyParams(
    limit_usd_by_tier=((1, 900), (2, 650), (3, 650)),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=120,
    departure_buffer_minutes=90,
    service_desk_queue="Service Desk - Access Issues",
)


@dataclass(frozen=True, slots=True)
class PlugIn:
    spec: WorkflowSpec[Any, Any]
    evidence: Evidence
    estimate: Estimate | None = None  # the plug-in's own rule, which preflight runs again (D-40)


def _it(policies: tuple[Id, ...], models: ModelPort, _wait: Wait) -> PlugIn:
    read = history_reader(models)
    return PlugIn(it_spec(policies, read), it_evidence(read))


def _travel(policies: tuple[Id, ...], models: ModelPort, wait: Wait) -> PlugIn:
    return PlugIn(travel_spec(policies, wait), travel_evidence(preference_reader(models)), estimate)


# A node reports an error by the kind of failure it is given (§4.1 rule 3), so a reading that failed is one.
_UNREAD: Mapping[str, Literal["refused", "bad_shape"]] = {"refused": "refused", "bad_shape": "bad_shape"}
PLUG_INS: Mapping[Workflow, Callable[[tuple[Id, ...], ModelPort, Wait], PlugIn]] = {
    "it": _it,
    "travel": _travel,
}


def agents_for(models: ModelPort, on: date, policies: Mapping[str, str], wait: Wait) -> Agents:
    """`policies` are the served texts by ID. The specialists cite the ones that govern their workflow."""
    governs = governing(policies, on)
    made = {name: build(governs[name], models, wait) for name, build in PLUG_INS.items()}

    def frame(task: Received) -> RequestFrame:
        framed = frame_request(Task.model_validate_json(json.dumps(task)), on, models)
        if isinstance(framed, Unframed):
            raise ServiceFailure(_UNREAD.get(framed.error.kind, "unavailable"))
        return framed.frame

    return Agents(
        frame=frame,
        specs=load_specs(each.spec for each in made.values()),
        policy=BUILT_IN,
        models=models,
        evidence={name: each.evidence for name, each in made.items()},
        estimate=next((each.estimate for each in made.values() if each.estimate), None),
    )


class Watched:
    """Notes a call that a recording does not hold. The task graph turns every exception into a `clarify`, so
    the miss would otherwise look like an outcome. A recording that does not fit stops the run (D-44)."""

    def __init__(self, models: ModelPort) -> None:
        self._models = models
        self.missed: str | None = None

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        try:
            return self._models.ask(call, output)
        except ReplayError as miss:
            self.missed = str(miss)
            raise RunStopped(self.missed) from None


def models_for(service_url: str, replay: Path | None, settings: Mapping[str, str]) -> ModelPort:
    """The readers, or a recording of them. `settings` is the environment. Raises RunStopped."""
    try:
        roles = deployments(settings)
    except RoleError as wrong:  # names the setting, never its value
        raise RunStopped(str(wrong)) from None
    if replay is not None:
        try:
            return Replay(replay, service_url, roles, instructions())
        except ReplayError as refused:
            raise RunStopped(str(refused)) from None
    endpoint = settings.get(ENDPOINT, "").strip()
    if not endpoint:
        raise RunStopped(f"{ENDPOINT} is not set")
    provider = AzureFoundry(endpoint, entra_sign_in(), HttpxTransport(), monotonic)
    return Ladder(provider, roles, instructions(), monotonic, sleep)


@dataclass(frozen=True, slots=True)
class Setup:
    """All that a worker needs to build its own agents. It holds no connection, so it can be sent to one."""

    service_url: str
    state_folder: Path
    on: date
    policies: Mapping[str, str]
    writes_enabled: bool
    replay: Path | None


def start(setup: Setup) -> Callable[[Received], Outcome]:
    """Builds the agents once, in the worker's process, and works each request with them."""
    models = Watched(models_for(setup.service_url, setup.replay, os.environ))
    agents = agents_for(models, setup.on, setup.policies, wait=sleep)
    settings = Settings(
        service_url=setup.service_url,
        state_folder=setup.state_folder,
        on=setup.on,
        writes_enabled=setup.writes_enabled,
        now=lambda: datetime.now(UTC),
        wait=sleep,
    )

    def work(task: Received) -> Outcome:
        outcome = run_task(task, agents, settings).outcome
        if models.missed is not None:
            raise RunStopped(models.missed)
        return outcome

    return work
