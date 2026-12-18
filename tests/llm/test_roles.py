"""Role to deployment. Names here are invented, except where the committed defaults are read."""

import pytest

from core.llm.roles import RoleError, chain, deployments
from core.ports.model import Role

ROLES: dict[Role, str] = {"reader.small": "s", "reader.mid": "m", "reader.large": "L"}


def test_deployments_with_no_setting_gives_each_reader_role_its_own_default() -> None:
    found = deployments({})

    assert (sorted(found), len(set(found.values()))) == (["reader.large", "reader.mid", "reader.small"], 3)


def test_deployments_setting_replaces_only_its_own_role() -> None:
    changed = deployments({"ASSISTANT_MODEL_READER_MID": "tide-mid"})

    assert changed == {**deployments({}), "reader.mid": "tide-mid"}


def test_deployments_with_a_blank_setting_is_refused_by_its_name() -> None:
    with pytest.raises(RoleError, match="ASSISTANT_MODEL_READER_LARGE is blank"):
        deployments({"ASSISTANT_MODEL_READER_LARGE": " "})


@pytest.mark.parametrize(
    ("role", "expected"),
    [("reader.small", ["s", "m", "L"]), ("reader.mid", ["m", "L"]), ("reader.large", ["L"])],
    ids=["small", "mid", "large"],
)
def test_chain_is_the_role_and_every_larger_reader_after_it(role: Role, expected: list[str]) -> None:
    assert chain(role, ROLES) == tuple(expected)


def test_chain_names_a_deployment_once_when_two_roles_share_it() -> None:
    shared: dict[Role, str] = {**ROLES, "reader.mid": "s"}

    assert chain("reader.small", shared) == ("s", "L")


def test_chain_of_a_role_with_no_deployment_is_empty() -> None:
    assert chain("writer", ROLES) == ()
