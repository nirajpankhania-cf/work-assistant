"""Development data and a running mock for the contract tests. Tests may read these folders; src/ may not."""

import hashlib
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import evaluate  # type: ignore[import-not-found]  # noqa: E402  # the assessors' checker, used as supplied
import runtime  # type: ignore[import-not-found]  # noqa: E402  # the assessors' mock, used as supplied

Json = dict[str, Any]
WORLD: Json = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
LABELS: dict[str, Json] = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))
CHECKER = evaluate
# What Popen.kill() leaves behind. On Windows 1 is also a crash, so check the child is alive before the kill.
KILLED_EXIT = 1 if os.name == "nt" else -9


def service_raw(record: Json) -> str:
    """The exact string the checker accepts as a quote from a structured record."""
    text: str = runtime.source_text(record)
    return text


def independent_hash(material: Json) -> str:
    """The service's documented hash, written out again so the test does not borrow the service's code."""
    text = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


class Mock:
    def __init__(self, url: str) -> None:
        self.url = url

    def call(self, method: str, path: str, task_id: str, body: Json | None = None) -> tuple[int, Json]:
        data = None if body is None else json.dumps(body).encode()
        headers = {"X-Task-Id": task_id, "X-Client": "contract-test"}
        request = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())


@contextmanager
def running_mock(state: Path) -> Iterator[Mock]:
    server = runtime.create_server(ROOT / "data/dev", state, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Mock(f"http://127.0.0.1:{server.server_address[1]}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
