"""The way to a Phoenix on this machine, and to nowhere else (ARCHITECTURE.md §7.2, D-90)."""

import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

import requests
from opentelemetry.exporter.otlp.proto.http import Compression
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExportResult
from requests.adapters import HTTPAdapter

# The exporter logs each failure with its address. The command says it in one line instead.
logging.getLogger("opentelemetry.exporter").setLevel(logging.CRITICAL)

HTTP_PORT = 80
TIMEOUT_SECONDS = 10
HEADERS = {"content-type", "content-length", "user-agent"}
Sender = Callable[[Sequence[ReadableSpan]], bool]  # False: they were not taken


class NotThisMachine(Exception):
    """The address is not one of this machine."""


def this_machine(address: str) -> str:
    """The address by its number, so that no name is looked up. Raises NotThisMachine.

    It is put together again from its parts, so what was checked is what is used.
    """
    try:
        parts = urlsplit(address)
        port = HTTP_PORT if parts.port is None else parts.port
        host = ip_address("127.0.0.1" if parts.hostname == "localhost" else parts.hostname or "")
    except ValueError:
        raise NotThisMachine from None
    more = parts.username is not None or parts.path not in ("", "/") or parts.query or parts.fragment
    if parts.scheme != "http" or more or port == 0 or "%" in address or not host.is_loopback:
        raise NotThisMachine
    return f"http://[{host}]:{port}" if host.version == 6 else f"http://{host}:{port}"


class _NotTaken(Exception):
    """Phoenix gave no answer, or one that is not a yes."""


class _OneTry(HTTPAdapter):
    """Asks once. The exporter would try again for seconds, and it takes a redirect for a yes."""

    def send(self, request: requests.PreparedRequest, *given: Any, **options: Any) -> requests.Response:
        for name in [name for name in request.headers if name.lower() not in HEADERS]:
            del request.headers[name]  # the exporter adds those of OTEL_EXPORTER_OTLP_HEADERS, a key perhaps
        try:
            answer = super().send(request, *given, **options)
        except requests.RequestException:
            raise _NotTaken from None
        if not 200 <= answer.status_code < 300:
            answer.close()
            raise _NotTaken
        return answer


@contextmanager
def sending(address: str) -> Iterator[Sender]:
    """Sends spans to the Phoenix at that address. Raises NotThisMachine."""
    phoenix = this_machine(address)
    with requests.Session() as session:
        session.trust_env = False  # a proxy from the settings would be sent what is for this machine
        session.adapters.clear()
        session.mount(f"{phoenix}/", _OneTry())  # no other address can be reached
        exporter = OTLPSpanExporter(
            endpoint=f"{phoenix}/v1/traces",
            timeout=TIMEOUT_SECONDS,
            compression=Compression.NoCompression,
            session=session,
        )
        yield lambda spans: exporter.export(spans) is SpanExportResult.SUCCESS
