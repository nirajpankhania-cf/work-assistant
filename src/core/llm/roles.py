"""Which deployment answers for a reader role. A role is a setting, never a name in code (§2.4)."""

from collections.abc import Mapping

from core.ports.model import Role


class RoleError(Exception):
    """A role setting that cannot be used. Names the setting, never its value."""


def deployments(settings: Mapping[str, str]) -> dict[Role, str]:
    raise NotImplementedError


def chain(role: Role, roles: Mapping[Role, str]) -> tuple[str, ...]:
    raise NotImplementedError
