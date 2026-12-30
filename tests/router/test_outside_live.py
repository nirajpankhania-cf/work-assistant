"""M6 over the policies out of scope, with its real prompt and the real reader (D-74).

Needs `az login` and the endpoint setting. One call for each request of outside_requests.toml. The policies
are the served ones of the development world.
"""

import os
import time
import tomllib
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from core.agents.router import pick_policy
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import AzureFoundry, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.roles import deployments
from core.ports.model import ModelPort
from core.router.outside import outside_policies
from tests.contracts.support import WORLD

SETTING = "ASSISTANT_FOUNDRY_ENDPOINT"
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get(SETTING), reason=f"{SETTING} is not set"),
]
GROUPS = tomllib.loads(Path(__file__).with_name("outside_requests.toml").read_text(encoding="utf-8"))["group"]
CASES = [(request, group["names"]) for group in GROUPS for request in group["requests"]]
LISTED = outside_policies(WORLD["policies"], date.fromisoformat(WORLD["as_of"])).ruling


@pytest.fixture(scope="module")
def model() -> Iterator[ModelPort]:
    wire = HttpxTransport()
    provider = AzureFoundry(os.environ[SETTING], entra_sign_in(), wire, time.monotonic)
    yield Ladder(provider, deployments(os.environ), instructions(), time.monotonic, time.sleep)
    wire.close()


@pytest.mark.parametrize(("request_text", "names"), CASES, ids=[request for request, _ in CASES])
def test_real_pick_policy_names_the_labelled_policy_or_none(
    model: ModelPort, request_text: str, names: str
) -> None:
    pick = pick_policy(request_text, [(each.title, each.text) for each in LISTED], model)

    assert ("" if pick is None else LISTED[pick].policy_id) == names
