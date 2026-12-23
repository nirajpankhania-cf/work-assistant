"""The transport against a real socket on loopback."""

import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager

import pytest

from core.llm.providers.azure_foundry import HttpAnswer, NoAnswer
from core.llm.providers.http_transport import HttpxTransport

Serve = Callable[[socket.socket], None]
HEAD = b"HTTP/1.1 429 Too Many\r\nRetry-After: 7\r\nContent-Length: 4\r\n\r\n"


def _read_request(connection: socket.socket) -> None:
    """Headers and body arrive apart, and Windows resets a connection closed with bytes unread."""
    with connection.makefile("rb") as request:
        length = 0
        while (line := request.readline().lower()) not in (b"\r\n", b""):
            if line.startswith(b"content-length:"):
                length = int(line.split(b":")[1])
        request.read(length)


@contextmanager
def serving(answer: Serve) -> Iterator[str]:
    """One connection, answered by `answer` once its request has arrived."""
    with socket.create_server(("127.0.0.1", 0)) as server:

        def run() -> None:
            try:
                connection, _ = server.accept()
                with connection:
                    _read_request(connection)
                    answer(connection)
            except OSError:
                pass

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.getsockname()[1]}/canary-path"
    thread.join(timeout=5)


def _trickle(connection: socket.socket) -> None:
    connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 400\r\n\r\n")
    for _ in range(40):
        connection.sendall(b"x")
        time.sleep(0.05)


def _silent(connection: socket.socket) -> None:
    while connection.recv(65536):  # until the caller gives up and closes
        pass


def _post(url: str, timeout: float = 5.0) -> HttpAnswer:
    # Closed here, because a socket left open fails whichever later test is running when it is collected.
    with closing(HttpxTransport()) as transport:
        return transport(url, {"x-test": "1"}, b"{}", timeout)


def test_transport_returns_the_status_the_body_and_header_names_in_lower_case() -> None:
    with serving(lambda connection: connection.sendall(HEAD + b"busy")) as url:
        answer = _post(url)

    assert (answer.status, answer.body, answer.headers["retry-after"]) == (429, b"busy", "7")


@pytest.mark.parametrize("answer", [_silent, _trickle], ids=["no reply", "a byte at a time"])
def test_transport_gives_up_on_a_slow_reply_within_its_timeout(answer: Serve) -> None:
    with serving(answer) as url:
        started = time.monotonic()
        with pytest.raises(NoAnswer, match="timeout"):
            _post(url, timeout=0.3)
        took = time.monotonic() - started

    assert took < 0.8


def test_transport_on_a_dropped_connection_reports_no_service() -> None:
    with serving(lambda connection: None) as url, pytest.raises(NoAnswer, match="server_error"):
        _post(url)


def test_transport_with_nothing_listening_reports_no_service() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]

    with pytest.raises(NoAnswer, match="server_error"):
        _post(f"http://127.0.0.1:{port}/")


def test_transport_error_carries_no_url_and_nothing_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    with serving(lambda connection: None) as url, pytest.raises(NoAnswer) as lost:
        _post(url)

    assert (lost.value.__cause__, lost.value.__context__, "canary-path" in caplog.text) == (None, None, False)


def test_transport_keeps_its_connection_until_it_is_closed() -> None:
    hung_up = threading.Event()

    def answer_then_listen(connection: socket.socket) -> None:
        connection.sendall(HEAD + b"busy")
        while connection.recv(65536):
            pass
        hung_up.set()

    with serving(answer_then_listen) as url:
        transport = HttpxTransport()
        transport(url, {}, b"{}", 5.0)
        open_before = not hung_up.wait(0.1)
        transport.close()
        closed_after = hung_up.wait(2.0)

    assert (open_before, closed_after) == (True, True)
