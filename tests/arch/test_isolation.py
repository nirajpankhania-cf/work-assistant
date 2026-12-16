"""The default test run reaches no network and no real setting."""

import os
import socket
from collections.abc import Iterator

import pytest

# 192.0.2.1 is reserved for documentation, so it never answers even if the guard is missing.
OUTSIDE_ADDRESS = ("192.0.2.1", 443)


@pytest.fixture(scope="module", autouse=True)
def _planted_settings() -> Iterator[None]:
    # Module scope runs before the function-scoped guard, as a developer's shell would.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ASSISTANT_FOUNDRY_ENDPOINT", "https://planted.invalid")
        patch.setenv("AZURE_CLIENT_SECRET", "planted")
        patch.setenv("ANTHROPIC_API_KEY", "planted")
        yield


def test_outside_connection_in_default_test_is_blocked() -> None:
    with socket.socket() as sock:
        sock.settimeout(0.2)

        with pytest.raises(RuntimeError, match="may not use the network"):
            sock.connect(OUTSIDE_ADDRESS)


def test_outside_name_lookup_in_default_test_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="may not use the network"):
        socket.getaddrinfo("planted.invalid", 443)


def test_loopback_connection_in_default_test_is_allowed() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server, socket.socket() as client:
        client.connect(server.getsockname())

        assert client.getpeername() == server.getsockname()


@pytest.mark.parametrize(
    "name", ["ASSISTANT_FOUNDRY_ENDPOINT", "AZURE_CLIENT_SECRET", "ANTHROPIC_API_KEY"], ids=str
)
def test_real_setting_in_default_test_is_removed(name: str) -> None:
    # Read first, then assert: asserting on os.environ makes pytest print the environment, keys included.
    value = os.environ.get(name)

    assert value is None
