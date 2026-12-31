"""The way to a Phoenix on this machine, and to nowhere else (ARCHITECTURE.md §7.2, D-90)."""

from collections.abc import Iterator

import pytest
from opentelemetry.sdk import environment_variables
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanContext, TraceFlags

from core.telemetry.phoenix import NotThisMachine, sending, this_machine
from tests.telemetry.collector import Collector, listening

SPAN = ReadableSpan("frame", SpanContext(1, 2, False, TraceFlags(1)), start_time=1, end_time=2)


# Every setting of OpenTelemetry that has to do with sending. A name that a later version adds is tried too.
SETTINGS = sorted(
    name
    for name in vars(environment_variables).values()
    if isinstance(name, str) and name.startswith(("OTEL_EXPORTER_OTLP_", "OTEL_PYTHON_"))
)
HOSTILE = {  # by the end of the name. The others are given a word that means nothing
    "HEADERS": "user-agent=planted,content-type=planted,content-length=1,authorization=planted,x-a=a%0Ab",
    "ENDPOINT": "http://127.0.0.1:9/planted",
    "TIMEOUT": "0.000001",
    "COMPRESSION": "gzip",
    "METRICS_ENABLED": "true",
}


def _sent(address: str) -> bool:
    with sending(address) as send:
        return send([SPAN])


@pytest.fixture
def phoenix() -> Iterator[Collector]:
    with listening() as server:
        yield server


# ---------- the address ----------
@pytest.mark.parametrize(
    ("given", "used"),
    [
        ("http://127.0.0.1:6006", "http://127.0.0.1:6006"),
        ("http://localhost:6006/", "http://127.0.0.1:6006"),  # a name is looked up, and a lookup can lie
        ("HTTP://LOCALHOST:6006", "http://127.0.0.1:6006"),
        ("http://[::1]:6006", "http://[::1]:6006"),
        ("http://127.0.0.5", "http://127.0.0.5:80"),
    ],
)
def test_this_machine_gives_the_address_by_its_number(given: str, used: str) -> None:
    assert this_machine(given) == used


@pytest.mark.parametrize(
    "given",
    [
        "http://example.com:6006",
        "http://10.0.0.1:6006",
        "http://0.0.0.0:6006",
        "http://[2001:db8::1]:6006",
        "http://127.0.0.1@example.com",
        "http://127.0.0.1:6006@example.com",
        "http://user@127.0.0.1:6006",
        "http://127.0.0.1.example.com",
        "http://localhost.example.com",
        "http://localhost.:6006",
        "http://phoenix:6006",
        "http://127.1:6006",
        "http://2130706433:6006",
        "http://example.com#@127.0.0.1",
        "http://example.com\\@127.0.0.1",
        "https://127.0.0.1:6006",
        "ftp://127.0.0.1:6006",
        "file:///tmp/x",
        "127.0.0.1:6006",
        "http://127.0.0.1:99999",
        "http://127.0.0.1:port",
        "http://127.0.0.1:0",
        "http://[::1",
        "http://[::1%example.com]:6006",
        "http://127.0.0.1:6006/v1/traces",
        "http://127.0.0.1:6006?to=example.com",
        "http://",
        "",
    ],
)
def test_this_machine_refuses_every_other_address(given: str) -> None:
    with pytest.raises(NotThisMachine):
        this_machine(given)


# ---------- what is sent ----------
def test_sending_hands_the_spans_to_phoenix(phoenix: Collector) -> None:
    taken = _sent(phoenix.url)

    assert (taken, phoenix.paths, phoenix.names()) == (True, ["/v1/traces"], ["frame"])


def test_sending_ignores_a_proxy(phoenix: Collector, monkeypatch: pytest.MonkeyPatch) -> None:
    with listening() as proxy:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy.url)

        _sent(phoenix.url)

    assert (proxy.paths, phoenix.paths) == ([], ["/v1/traces"])


def test_sending_refuses_a_redirect(phoenix: Collector) -> None:
    with listening(307, Location=f"{phoenix.url}/v1/traces") as moved:
        taken = _sent(moved.url)

    assert (taken, len(moved.paths), phoenix.paths) == (False, 1, [])


def test_sending_refuses_a_redirect_to_what_is_no_address() -> None:
    with listening(307, Location="http://[") as moved:
        taken = _sent(moved.url)

    assert (taken, len(moved.paths)) == (False, 1)


@pytest.mark.parametrize("name", ["OTEL_EXPORTER_OTLP_HEADERS", "OTEL_EXPORTER_OTLP_TRACES_HEADERS"])
def test_sending_lets_out_no_header_value_from_the_settings(
    name: str, phoenix: Collector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, "user-agent=planted,content-type=planted,content-length=1,authorization=planted")

    taken = _sent(phoenix.url)

    assert (taken, [value for value in phoenix.headers[0].values() if value in ("planted", "1")]) == (
        True,
        [],
    )


@pytest.mark.parametrize("name", SETTINGS)
def test_sending_is_the_same_whatever_opentelemetry_is_set_to(
    name: str, phoenix: Collector, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _sent(phoenix.url)
    monkeypatch.setenv(name, next((HOSTILE[end] for end in HOSTILE if name.endswith(end)), "planted"))

    after = _sent(phoenix.url)

    assert (before, after, len(phoenix.paths)) == (True, True, 2)
    assert (phoenix.paths[0], phoenix.headers[0], phoenix.bodies[0]) == (
        phoenix.paths[1],
        phoenix.headers[1],
        phoenix.bodies[1],
    )


@pytest.mark.parametrize("status", [404, 429, 500, 503])
def test_sending_asks_once_when_phoenix_refuses(status: int) -> None:
    with listening(status) as busy:
        taken = _sent(busy.url)

    assert (taken, len(busy.paths)) == (False, 1)


def test_sending_waits_no_longer_than_its_patience() -> None:
    with listening(after=0.5) as slow, sending(slow.url, patience=0.05) as send:
        taken = send([SPAN])

    assert taken is False


def test_sending_says_no_in_silence_when_nobody_listens(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    taken = _sent("http://127.0.0.1:9")

    assert (taken, capfd.readouterr().err, caplog.messages) == (False, "", [])
