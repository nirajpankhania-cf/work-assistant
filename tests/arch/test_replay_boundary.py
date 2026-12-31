"""Only the way to Phoenix imports `requests`: a second library that reaches the network (§7.2, D-90)."""

from pathlib import Path

import pytest

from tests.arch.test_model_boundary import SRC, _importers

PHOENIX = Path("core/telemetry/phoenix.py")


def test_only_the_way_to_phoenix_imports_requests() -> None:
    assert _importers("requests", SRC) == [PHOENIX]


@pytest.mark.parametrize("source", ["import requests", "from requests.adapters import HTTPAdapter"])
def test_planted_import_of_requests_is_found(tmp_path: Path, source: str) -> None:
    (tmp_path / "planted.py").write_text(source, encoding="utf-8")

    assert _importers("requests", tmp_path) == [Path("planted.py")]
