"""Prototype of the real transport. It stays out of src/ until the rule on who may import httpx is decided.

httpx's timeout covers each wait for bytes and not the whole call, so the body is read against a clock.
"""

import logging
import time

import httpx

from core.llm.providers.azure_foundry import HttpAnswer, NoAnswer

# httpx logs each request's URL at INFO, and the URL is the endpoint.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class HttpxTransport:
    def __init__(self) -> None:
        self._http = httpx.Client(follow_redirects=False)

    def close(self) -> None:
        """Hang up. A connection is kept open between calls, so whoever built this closes it."""
        self._http.close()

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        kind = "server_error"
        deadline = time.monotonic() + timeout
        try:
            with self._http.stream("POST", url, headers=headers, content=body, timeout=timeout) as answer:
                read = bytearray()
                for piece in answer.iter_bytes():
                    read += piece
                    if time.monotonic() > deadline:
                        raise httpx.ReadTimeout("")
                return HttpAnswer(answer.status_code, dict(answer.headers), bytes(read))
        except httpx.TimeoutException:
            kind = "timeout"
        except (httpx.HTTPError, httpx.InvalidURL):
            pass
        # Raised outside the handlers, so no httpx error, with its URL, is chained on.
        raise NoAnswer("timeout" if kind == "timeout" else "server_error")
