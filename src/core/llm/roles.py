"""Which deployment answers for a reader role. A role is a setting, never a name in code (§2.4)."""

import tomllib
from collections.abc import Mapping
from pathlib import Path

from core.ports.model import Role

_DEFAULTS: dict[Role, dict[str, str]] = tomllib.loads(
    Path(__file__).with_name("roles.toml").read_text(encoding="utf-8")
)  # type: ignore[assignment]


class RoleError(Exception):
    """A role setting that cannot be used. Names the setting, never its value."""


def deployments(settings: Mapping[str, str]) -> dict[Role, str]:
    """The reader roles, smallest first. `settings` is the environment, passed in by the composition root."""
    found: dict[Role, str] = {}
    for role, default in _DEFAULTS.items():
        name = settings.get(default["setting"], default["deployment"]).strip()
        if not name:
            raise RoleError(f"{default['setting']} is blank: set a deployment name or leave the line out")
        found[role] = name
    return found


def chain(role: Role, roles: Mapping[Role, str]) -> tuple[str, ...]:
    """The role's deployment, then each larger reader's. Empty for a role that has none."""
    if role not in roles:
        return ()
    readers = list(_DEFAULTS)
    after = readers[readers.index(role) :] if role in readers else [role]
    return tuple(dict.fromkeys(roles[each] for each in after if each in roles))
