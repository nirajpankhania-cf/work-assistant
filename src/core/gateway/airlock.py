"""The airlock (ARCHITECTURE.md §5.4)."""

from typing import Any


class Register:
    pass


def admit(route: str, body: dict[str, Any], register: Register, own_address: str | None) -> dict[str, Any]:
    return body
