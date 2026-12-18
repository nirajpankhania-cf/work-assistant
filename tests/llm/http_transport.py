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

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        raise NotImplementedError
