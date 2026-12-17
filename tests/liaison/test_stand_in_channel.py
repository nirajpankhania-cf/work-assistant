"""The stand-in channel passes the contract of every EmployeeChannel, with the mock's own caps."""

import pytest

from tests.guards.service import runtime
from tests.liaison.channel_contract import ChannelCase, EmployeeChannelContract
from tests.liaison.stand_in import StandInChannel
from tests.liaison.world import ABOUT, ANSWER, DRAFT, changed


class TestStandInChannel(EmployeeChannelContract):
    @pytest.fixture
    def case(self) -> ChannelCase:
        return ChannelCase(
            channel=StandInChannel(answers={ABOUT.key: ANSWER}, agreed=DRAFT),
            about=ABOUT,
            agreed=DRAFT,
            not_agreed=changed(option_id="O-2"),
            question_cap=runtime.MAX_QUESTIONS,
            confirmation_cap=runtime.MAX_CONFIRMATIONS,
        )
