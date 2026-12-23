"""A relay between the assistant and the mock, which holds one chosen call.

A held call is passed on, and its reply then drips one byte at a time without an end. The HTTP library's own
time limit counts from the last byte, so it never ends such a call. `pass_on=False` holds it before the mock.
"""

import http.client
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.joined.mock import Mock

Holds = Callable[[str, str], bool]  # the method and the path of a call: is this the one to hold?


class Relay(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, mock: Mock, holds: Holds, pass_on: bool, fails: int) -> None:
        self.host, self.holds, self.pass_on = mock.url.removeprefix("http://"), holds, pass_on
        self.fails = fails  # so many of the chosen calls get a 503, and none is held
        self.held = threading.Event()  # set when the chosen call is being held. Only the first one is.
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def handle_error(self, request: object, client_address: object) -> None:
        """A killed command leaves its calls half read. That is the test, and not news."""


# Set again for each connection.
_OWN = {"host", "connection", "content-length", "accept-encoding", "transfer-encoding"}


class _Handler(BaseHTTPRequestHandler):
    server: Relay

    def log_message(self, *_: object) -> None:
        pass

    def _relay(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        chosen = self.server.holds(self.command, self.path)
        if chosen and self.server.fails:
            self.server.fails -= 1
            self.server.held.set()
            return self.send_error(503)
        hold = chosen and not self.server.held.is_set()
        if hold and not self.server.pass_on:
            return self._drip()
        onward = http.client.HTTPConnection(self.server.host)
        kept = {name: value for name, value in self.headers.items() if name.lower() not in _OWN}
        onward.request(self.command, self.path, body or None, kept)
        reply = onward.getresponse()
        said = reply.read()
        onward.close()
        if hold:
            return self._drip()
        self.send_response(reply.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def _drip(self) -> None:
        self.server.held.set()
        try:
            self.wfile.write(b"HTTP/1.0 200 OK\r\nX-Slow: ")
            while True:
                self.wfile.write(b"a")
                time.sleep(0.2)
        except OSError:  # the caller has gone
            self.close_connection = True

    do_GET = do_POST = _relay


@contextmanager
def relaying(mock: Mock, holds: Holds, *, pass_on: bool = True, fails: int = 0) -> Iterator[Relay]:
    relay = Relay(mock, holds, pass_on, fails)
    thread = threading.Thread(target=relay.serve_forever, daemon=True)
    thread.start()
    try:
        yield relay
    finally:
        relay.shutdown()
        relay.server_close()
        thread.join()
