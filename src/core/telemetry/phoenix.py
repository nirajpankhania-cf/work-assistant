"""The way to a Phoenix on this machine, and to nowhere else (ARCHITECTURE.md §7.2, D-90)."""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from ipaddress import ip_address
from urllib.parse import urlsplit

import requests
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import ReadableSpan

HTTP_PORT = 80
TIMEOUT_SECONDS = 10
HEADERS = {"Content-Type": "application/x-protobuf", "User-Agent": "work-assistant"}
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


@contextmanager
def sending(address: str, patience: float = TIMEOUT_SECONDS) -> Iterator[Sender]:
    """Sends spans to the Phoenix at that address. `patience`: seconds to wait for it. Raises NotThisMachine.

    The exporter of OpenTelemetry is not used, because its settings add headers and name files to read.
    """
    phoenix = this_machine(address)

    def send(spans: Sequence[ReadableSpan]) -> bool:
        body = encode_spans(spans).SerializeToString()
        try:
            answer = session.post(
                f"{phoenix}/v1/traces", body, headers=HEADERS, timeout=patience, allow_redirects=False
            )
        except (requests.RequestException, ValueError):  # ValueError: a redirect to what is no address
            return False
        return 200 <= answer.status_code < 300

    with requests.Session() as session:
        session.trust_env = False  # a proxy from the settings would be sent what is for this machine
        yield send
