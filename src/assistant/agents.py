"""What this assistant is made of: the plug-ins, the readers and the policy numbers (ARCHITECTURE.md §2.5).

The kernel may not import a plug-in, so the parts meet here. A new workflow is one more entry in PLUG_INS.
"""

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from time import monotonic, sleep
from typing import Any, Literal

from assistant.reviewed import reviewed_policies
from core.agents.router import Unframed, frame_request
from core.contracts import Outcome, RequestFrame, Shape, Workflow
from core.gateway.client import TaskGateway
from core.guards.preflight import Estimate
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import AzureFoundry, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.recording import Replay, ReplayError
from core.llm.roles import RoleError, deployments
from core.orchestration.handover import Evidence
from core.orchestration.registry import WorkflowSpec, load_specs
from core.ports.model import CallId, ModelCall, ModelPort, ModelReply
from core.ports.service import ServiceFailure
from core.records import Task
from core.router.policy import PolicyReading, read_policies
from core.run.queue import Received
from core.run.task import Agents, Settings, run_task
from core.run.worker import RunStopped
from core.telemetry.tracing import TracedModels, Tracing, note_fallback
from workflows.it.evidence import evidence as it_evidence
from workflows.it.history import history_reader
from workflows.it.spec import it_spec
from workflows.timesheet.evidence import evidence as timesheet_evidence
from workflows.timesheet.rules import InternalCodes
from workflows.timesheet.spec import timesheet_spec
from workflows.travel.evidence import evidence as travel_evidence
from workflows.travel.preferences import preference_reader
from workflows.travel.rules import estimate
from workflows.travel.spec import travel_spec

ENDPOINT = "ASSISTANT_FOUNDRY_ENDPOINT"
Wait = Callable[[int], None]


@dataclass(frozen=True, slots=True)
class PlugIn:
    spec: WorkflowSpec[Any, Any]
    evidence: Evidence
    estimate: Estimate | None = None  # the plug-in's own rule, which preflight runs again (D-40)


def _it(policies: PolicyReading, models: ModelPort, _wait: Wait) -> PlugIn:
    read = history_reader(models)
    return PlugIn(it_spec(policies.governing["it"], read), it_evidence(read, models))


def _timesheet(policies: PolicyReading, models: ModelPort, _wait: Wait) -> PlugIn:
    codes = InternalCodes(admin=policies.internal.admin, training=policies.internal.training)
    return PlugIn(timesheet_spec(policies.governing["timesheet"], codes), timesheet_evidence(models))


def _travel(policies: PolicyReading, models: ModelPort, wait: Wait) -> PlugIn:
    spec = travel_spec(policies.governing["travel"], wait)
    return PlugIn(spec, travel_evidence(preference_reader(models)), estimate)


# A node reports an error by the kind of failure it is given (§4.1 rule 3), so a reading that failed is one.
_UNREAD: Mapping[str, Literal["refused", "bad_shape"]] = {"refused": "refused", "bad_shape": "bad_shape"}
PLUG_INS: Mapping[Workflow, Callable[[PolicyReading, ModelPort, Wait], PlugIn]] = {
    "it": _it,
    "timesheet": _timesheet,
    "travel": _travel,
}


def policies_read(served: Mapping[str, str], on: date) -> PolicyReading:
    return read_policies(served, on, reviewed_policies())


def agents_for(models: ModelPort, on: date, policies: Mapping[str, str], wait: Wait) -> Agents:
    """`policies` are the served texts by ID. A workflow whose policy cannot be read gets no plug-in, so its
    requests end as `clarify`: the values in its place stand for nothing (D-62)."""
    read = policies_read(policies, on)
    made = {name: build(read, models, wait) for name, build in PLUG_INS.items() if name not in read.unread}

    def frame(task: Received) -> RequestFrame:
        framed = frame_request(Task.model_validate_json(json.dumps(task)), on, models)
        if isinstance(framed, Unframed):
            raise ServiceFailure(_UNREAD.get(framed.error.kind, "unavailable"))
        return framed.frame

    return Agents(
        frame=frame,
        specs=load_specs(each.spec for each in made.values()),
        policy=read.params,
        models=models,
        evidence={name: each.evidence for name, each in made.items()},
        estimate=next((each.estimate for each in made.values() if each.estimate), None),
        served_policies=policies,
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
            self.missed = self.missed or str(miss)  # the first, because M9 goes on without its reply
            raise RunStopped(self.missed) from None


def models_for(
    service_url: str,
    replay: Path | None,
    settings: Mapping[str, str],
    fell_back: Callable[[CallId, int], None] = lambda _call_id, _rung: None,
) -> ModelPort:
    """The readers, or a recording of them. `settings` is the environment. `fell_back` hears of each rung of
    the ladder that is used (§8.1); a recording has no ladder. Raises RunStopped."""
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
    return Ladder(provider, roles, instructions(), monotonic, sleep, fell_back)


@dataclass(frozen=True, slots=True)
class Setup:
    """All that a worker needs to build its own agents. It holds no connection, so it can be sent to one."""

    service_url: str
    state_folder: Path
    on: date
    policies: Mapping[str, str]
    writes_enabled: bool
    replay: Path | None


def start(setup: Setup) -> Callable[[Received, int], Outcome]:
    """Builds the agents once, in the worker's process, and works each request with them."""
    tracing = Tracing()
    fell_back = partial(note_fallback, tracing)
    models = Watched(models_for(setup.service_url, setup.replay, os.environ, fell_back))
    traced = TracedModels(models, tracing)
    agents = agents_for(traced, setup.on, setup.policies, wait=sleep)
    settings = Settings(
        service_url=setup.service_url,
        state_folder=setup.state_folder,
        on=setup.on,
        writes_enabled=setup.writes_enabled,
        now=lambda: datetime.now(UTC),
        wait=sleep,
        connect=partial(TaskGateway, models=traced),  # without the models, no text is read for secrets (M9)
        tracing=tracing,
    )

    def work(task: Received, attempt: int) -> Outcome:
        outcome = run_task(task, agents, replace(settings, run_attempt=attempt)).outcome
        if models.missed is not None:
            raise RunStopped(models.missed)
        return outcome

    return work
