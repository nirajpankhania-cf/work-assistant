"""What the assistant is made of: the composition root."""

from datetime import date

from assistant.agents import agents_for
from tests.contracts.support import WORLD
from tests.run.standins import NoModel

ON = date.fromisoformat(WORLD["as_of"])


# ---------- the plug-ins ----------
def test_agents_for_registers_every_plug_in_with_its_evidence() -> None:
    agents = agents_for(NoModel(), ON, WORLD["policies"], wait=lambda _: None)

    assert set(agents.specs) == set(agents.evidence) == {"it", "travel"}
