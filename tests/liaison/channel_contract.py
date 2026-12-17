"""What any EmployeeChannel must do. The stand-in passes these, and the real channel must pass them too.

To run them against another channel, subclass EmployeeChannelContract in a test file and give it a `case`
fixture that returns a fresh ChannelCase for one task: a subject the employee can be asked about, a draft the
employee agrees to, a draft the employee declines, and the service's two caps.
"""

from collections.abc import Callable
from dataclasses import dataclass

import pytest

from core.contracts import About, Draft
from core.guards.material import material, material_hash
from core.ports.employee_channel import ChannelClosed, Confirmed, DeclineReply, EmployeeChannel
from core.records import Answer

QUESTION = "Did you work during this calendar entry?"


@dataclass(frozen=True)
class ChannelCase:
    channel: EmployeeChannel
    about: About
    agreed: Draft
    not_agreed: Draft
    question_cap: int
    confirmation_cap: int


def _spend(times: int, call: Callable[[], object]) -> None:
    for _ in range(times):
        call()


class EmployeeChannelContract:
    @pytest.fixture
    def case(self) -> ChannelCase:
        raise NotImplementedError("give the contract a channel for one fresh task")

    # ---------- ask ----------
    def test_ask_returns_an_answer(self, case: ChannelCase) -> None:
        assert isinstance(case.channel.ask(case.about, QUESTION), Answer)

    def test_ask_again_about_the_same_record_returns_the_same_answer(self, case: ChannelCase) -> None:
        first = case.channel.ask(case.about, QUESTION)

        assert case.channel.ask(case.about, QUESTION) == first

    def test_ask_at_the_cap_still_answers(self, case: ChannelCase) -> None:
        _spend(case.question_cap - 1, lambda: case.channel.ask(case.about, QUESTION))

        assert isinstance(case.channel.ask(case.about, QUESTION), Answer)

    def test_ask_past_the_cap_is_closed_as_cap_reached(self, case: ChannelCase) -> None:
        _spend(case.question_cap, lambda: case.channel.ask(case.about, QUESTION))

        with pytest.raises(ChannelClosed) as closed:
            case.channel.ask(case.about, QUESTION)

        assert closed.value.kind == "cap_reached"

    # ---------- confirm ----------
    def test_confirm_of_the_agreed_draft_returns_the_hash_of_its_material(self, case: ChannelCase) -> None:
        reply = case.channel.confirm(case.agreed)

        assert isinstance(reply, Confirmed)
        assert reply.service_hash == material_hash(material(case.agreed.model_dump(mode="json")))

    def test_confirm_twice_gives_two_confirmation_ids(self, case: ChannelCase) -> None:
        first = case.channel.confirm(case.agreed)
        second = case.channel.confirm(case.agreed)

        assert isinstance(first, Confirmed)
        assert isinstance(second, Confirmed)
        assert first.confirmation_id != second.confirmation_id

    def test_confirm_of_another_draft_returns_the_employees_comment(self, case: ChannelCase) -> None:
        assert isinstance(case.channel.confirm(case.not_agreed), DeclineReply)

    def test_confirm_past_the_cap_is_closed_even_for_the_agreed_draft(self, case: ChannelCase) -> None:
        # Declines spend the cap too.
        _spend(case.confirmation_cap, lambda: case.channel.confirm(case.not_agreed))

        with pytest.raises(ChannelClosed) as closed:
            case.channel.confirm(case.agreed)

        assert closed.value.kind == "cap_reached"
