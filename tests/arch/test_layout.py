"""The package has the module layout of ARCHITECTURE.md §9.2."""

import importlib
from importlib.resources import files

import pytest

MODULES = [
    "wa.core.contracts",
    "wa.core.journal",
    "wa.core.write_boundary",
    *(f"wa.core.ports.{m}" for m in ("graph_store", "model", "employee_channel", "telemetry")),
    *(f"wa.core.gateway.{m}" for m in ("client", "airlock", "egress")),
    *(f"wa.core.graph.{m}" for m in ("sqlite_store", "build", "export")),
    *(f"wa.core.llm.{m}" for m in ("roles", "schemas", "fallback", "prompts", "providers.azure_foundry")),
    *(f"wa.core.agents.{m}" for m in ("router", "evidence", "liaison", "submitter", "messenger")),
    "wa.core.router.decide",
    *(f"wa.core.guards.{m}" for m in ("material", "preflight", "citations")),
    *(f"wa.core.orchestration.{m}" for m in ("graph", "state", "registry")),
    *(f"wa.core.messaging.{m}" for m in ("brief", "checks", "style")),
    *(f"wa.core.report.{m}" for m in ("outcome", "ops")),
    *(f"wa.core.telemetry.{m}" for m in ("spans", "scrub", "exporters")),
    *(f"wa.core.run.{m}" for m in ("runner", "watchdog", "cli")),
    *(
        f"wa.workflows.{workflow}.{m}"
        for workflow in ("timesheet", "travel", "it")
        for m in ("spec", "agent", "rules", "templates")
    ),
    *(f"evals.{m}" for m in ("run", "taxonomy", "worlds.build")),
]
SQL_FILES = ["schema.sql", "views.sql", "queries.sql"]


@pytest.mark.parametrize("name", MODULES, ids=str)
def test_module_in_design_layout_is_importable(name: str) -> None:
    assert importlib.import_module(name).__name__ == name


@pytest.mark.parametrize("name", SQL_FILES, ids=str)
def test_graph_sql_file_is_shipped_with_package(name: str) -> None:
    assert files("wa.core.graph").joinpath(name).is_file()
