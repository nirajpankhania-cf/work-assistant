import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LABELS: dict[str, dict[str, Any]] = json.loads(
    (ROOT / "feedback" / "dev_labels.json").read_text(encoding="utf-8")
)
WORLD: dict[str, Any] = json.loads((ROOT / "data" / "dev" / "dataset.json").read_text(encoding="utf-8"))


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"service_{name}", ROOT / "tools" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = _tool("runtime")
