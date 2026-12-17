"""Run by test_kill.py in a process of its own, so that the test can kill it with SIGKILL.

usage: kill_child.py <state folder> <tally file> <ask|confirm>

Makes the one call through the Liaison. The channel counts the call in the tally file, as the service would,
then says "ready" on stdout and waits to be killed: after the call, before the Liaison journals the reply.
"""

import sys
import time
from pathlib import Path

from core.agents.liaison import Liaison
from core.contracts import About, Draft
from core.journal import open_journal
from core.ports.employee_channel import Confirmed, DeclineReply
from core.records import Answer
from tests.liaison.stand_in import FileTally, StandInChannel
from tests.liaison.world import ABOUT, ANSWER, NEED, TASK, WRONG_CODE, sealed

LONGER_THAN_ANY_TEST = 60


def _hold(call: str) -> None:
    print(f"ready: the service counted the {call}, the journal has no row yet", flush=True)
    time.sleep(LONGER_THAN_ANY_TEST)


class HeldAfterTheCall(StandInChannel):
    def ask(self, about: About, question: str) -> Answer:
        super().ask(about, question)
        _hold("question")
        raise AssertionError("not reached")

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        super().confirm(draft)
        _hold("confirmation")
        raise AssertionError("not reached")


if __name__ == "__main__":
    journal = open_journal(Path(sys.argv[1]))
    channel = HeldAfterTheCall(
        answers={ABOUT.key: ANSWER}, comment=WRONG_CODE, tally=FileTally(Path(sys.argv[2]))
    )
    liaison = Liaison(TASK, journal.for_liaison(), channel, decline_map={})
    if sys.argv[3] == "ask":
        liaison.ask(NEED)
    else:
        liaison.confirm(sealed(journal))
