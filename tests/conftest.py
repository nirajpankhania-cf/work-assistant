"""Every test is cut off from the network and from real settings, unless it is marked `live`. None shows a
notification."""

import os
import socket
from pathlib import Path
from typing import Any

import pytest

SETTING_PREFIXES = ("ASSISTANT_", "AZURE_", "ANTHROPIC_", "OPENAI_")
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
AF_UNIX = getattr(socket, "AF_UNIX", None)  # Windows has none, so there every connection is checked


def _require_loopback(host: object) -> None:
    if host not in LOOPBACK_HOSTS:
        raise RuntimeError(f"tests may not use the network ({host!r}); mark the test live")


@pytest.fixture(autouse=True)
def _isolation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    # Also for a live test: no test shows a real notification on the machine that runs it.
    monkeypatch.setattr("assistant.alert.OSASCRIPT", Path("/no/notification/in/a/test"))
    if request.node.get_closest_marker("live"):
        return
    for name in list(os.environ):
        if name.startswith(SETTING_PREFIXES):
            monkeypatch.delenv(name)

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def connect(sock: socket.socket, address: Any) -> None:
        if sock.family != AF_UNIX:
            _require_loopback(address[0])
        real_connect(sock, address)

    def connect_ex(sock: socket.socket, address: Any) -> int:
        if sock.family != AF_UNIX:
            _require_loopback(address[0])
        return real_connect_ex(sock, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        _require_loopback(host)
        return real_getaddrinfo(host, *args, **kwargs)

    # The mock service runs on this machine, so loopback stays open.
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
