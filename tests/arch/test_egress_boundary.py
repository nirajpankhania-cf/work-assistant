"""Nothing under `src/` sends or keeps text past the egress scan (§5.4).

The scan's callers take the register as an argument they can do without, for their own tests. So this scan of
the source is what stops a caller in `src/` that forgets it.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
SCANNERS = {"check_and_seal", "Liaison", "Reporter", "check"}


def _calls(source: str) -> Iterator[ast.Call]:
    return (node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call))


def _without_a_register(source: str) -> list[str]:
    return [
        call.func.id
        for call in _calls(source)
        if isinstance(call.func, ast.Name)
        and call.func.id in SCANNERS
        and "register" not in {keyword.arg for keyword in call.keywords}
    ]


def _files() -> dict[str, str]:
    return {path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8") for path in SRC.rglob("*.py")}


def test_every_caller_in_src_hands_the_scan_its_register() -> None:
    assert {file: found for file, text in _files().items() if (found := _without_a_register(text))} == {}


@pytest.mark.parametrize("call", ["Reporter(a, b, c)", "check_and_seal(a, b, c, d, e, f)", "check(a, b)"])
def test_a_caller_that_forgets_the_register_is_seen(call: str) -> None:
    assert len(_without_a_register(call)) == 1


# ---------- every way out ----------
SENDS = {
    *("ask", "confirm", "post", "_post", "send", "export", "record_outcome", "record_sealed_draft"),
    *("raise_alert", "notify"),
}
# Every call in src/ that sends or keeps text. Before you add one, decide what scans it.
WAYS_OUT = {
    # Scanned: the question by the Liaison, the draft and its extras by preflight before the seal.
    "core/agents/liaison.py": {"self._channel.ask", "self._channel.confirm"},
    "core/guards/preflight.py": {"journal.record_sealed_draft"},
    # `self._channel` is the Liaison's own: it passes on the scanned question, whose wording it keeps, and
    # the sealed draft.
    "core/run/task.py": {
        "liaison.ask",
        "self._channel.ask",
        "self._channel.confirm",
        "self._liaison(state).confirm",
    },
    # Sends the sealed draft that preflight scanned, rechecked by its hash.
    "core/write_boundary.py": {"self._writer.post"},
    # Scanned by the Reporter: the message, each citation and the facts.
    "core/report/outcome.py": {"self._journal.record_outcome"},
    # Kept: fixed words about a request that was stopped. No model or record gave any of them.
    "core/run/runner.py": {"journal.for_drafts().record_outcome"},
    # Between a run and its own worker, on this machine: the request, and the outcome the Reporter scanned.
    "core/run/worker.py": {"pipe.send"},
    # The wire below the Liaison and the write boundary.
    "core/gateway/client.py": {"_post", "http.send", "self._post"},
    # The readers. They are sent the employee's own words after the airlock, and no private event or
    # third-party text. Their replies are checked against the source.
    "core/agents/evidence.py": {"models.ask"},
    "core/agents/router.py": {"models.ask"},
    "workflows/it/history.py": {"models.ask"},
    "workflows/travel/preferences.py": {"models.ask"},
    # M9 is sent one text at a time, after the patterns have cut it. Code checks each quote against that text.
    "core/gateway/secret_reader.py": {"self._models.ask"},
    "assistant/agents.py": {"self._models.ask"},  # hands the readers' calls on as they are
    "core/llm/fallback.py": {"self._provider.send"},
    "core/llm/providers/azure_foundry.py": {"self._post"},
    "core/llm/recording.py": {"self._live.ask"},
    # Passes on the call of a reader above, or refuses it when the task is out of time.
    "core/run/deadline.py": {"self._models.ask"},
    # Passes on the call of a reader above. Its span holds IDs and token counts, scanned as it is written.
    "core/telemetry/tracing.py": {"self._models.ask"},
    # The spans of a finished run, to a Phoenix on this machine and nowhere else (D-90). They hold what the
    # trace file holds, which was scanned as it was written, and pass the allowlist again.
    "core/telemetry/phoenix.py": {"session.post"},
    "assistant/trace_replay.py": {"send"},
    # An alert, to a file beside the run folder and to the screen of this Mac (D-91): fixed words, times and
    # counts, so there is nothing to scan. tests/assistant/ holds each caller of `raise_alert` to that.
    "assistant/alert.py": {"notify"},
    "assistant/watchdog.py": {"raise_alert"},
}


def _ways_out(source: str) -> set[str]:
    names = {ast.unparse(call.func) for call in _calls(source)}
    return {name for name in names if name.split(".")[-1] in SENDS}


def test_no_way_out_of_src_is_missing_from_the_list() -> None:
    assert {file: found for file, text in _files().items() if (found := _ways_out(text))} == WAYS_OUT


@pytest.mark.parametrize("way", ["exporter.export", "self._exporter.export", "export"])
def test_a_planted_call_of_an_exporter_is_seen(way: str) -> None:
    assert _ways_out(f"def close(spans):\n    return {way}(spans)") == {way}


# What sends in `requests`, `urllib` and `socket`, and the sessions and adapters that can.
WIRE = {
    *("request", "get", "post", "put", "patch", "delete", "head", "options"),
    *("Session", "session", "HTTPAdapter", "get_adapter"),
    *("urlopen", "urlretrieve", "socket", "create_connection", "HTTPConnection", "HTTPSConnection"),
}


def _on_the_wire(source: str) -> list[str]:
    """Each place that names one of them, as often as it does. A name that is handed on counts like a call."""
    named = (node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Attribute | ast.Name))
    return sorted(name for node in named if (name := ast.unparse(node)).split(".")[-1] in WIRE)


# WAYS_OUT holds each way once and does not know every verb, so a second post there would go unseen. Only this
# file imports `requests` (test_replay_boundary.py).
def test_the_way_to_phoenix_sends_in_one_place() -> None:
    names = _on_the_wire(_files()["core/telemetry/phoenix.py"])

    assert [name for name in names if name != "session"] == ["requests.Session", "session.post"]


@pytest.mark.parametrize(
    "way",
    ["requests.request", "session.put", "session.post", "partial(session.patch)", "requests.Session().get"],
)
def test_a_planted_second_way_to_send_is_seen(way: str) -> None:
    sends_already = _files()["core/telemetry/phoenix.py"]

    assert len(_on_the_wire(f"{sends_already}\n{way}(url, body)")) > len(_on_the_wire(sends_already))


def test_only_the_command_prints_and_nothing_logs_text() -> None:
    # The command prints task IDs, actions, counts and fixed words. tests/command/ holds it to that.
    # http_transport.py only turns two loggers down.
    loggers = {"print", "logging.info", "logging.error", "logging.warning", "logging.exception"}
    named = {
        file: {ast.unparse(call.func) for call in _calls(text)} & loggers for file, text in _files().items()
    }

    assert {file: found for file, found in named.items() if found} == {"assistant/cli.py": {"print"}}
