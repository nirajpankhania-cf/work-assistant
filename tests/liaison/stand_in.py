"""A stand-in for the employee, written from question() and confirm() in tools/runtime.py.

It counts as the service counts: every call it accepts spends the cap, also one that is then refused or whose
reply is lost. It keeps what it was asked and shown, so a test can read it.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Protocol

from core.contracts import About, Draft, Sha256
from core.guards.material import material, material_hash
from core.ports.employee_channel import ChannelClosed, Confirmed, DeclineReply
from core.records import Answer
from tests.guards.service import runtime

Call = Literal["ask", "confirm"]
SHORTEST_QUESTION = 10  # the service answers 400 below this, and does not count the call
GENERIC = Answer(answer_id="ANS-GEN", text="I am not sure what you mean")
DECLINE_COMMENT = "That is not what I asked for."


class Tally(Protocol):
    def add(self, call: Call) -> int:
        """Count one call and return how many of its kind there are now."""


class MemoryTally:
    def __init__(self) -> None:
        self.calls: list[Call] = []

    def add(self, call: Call) -> int:
        self.calls.append(call)
        return self.calls.count(call)


class FileTally:
    """The service's counters outlive our process, so the kill test keeps them in a file."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def calls(self) -> list[str]:
        return self._path.read_text(encoding="utf-8").split() if self._path.exists() else []

    def add(self, call: Call) -> int:
        with self._path.open("a", encoding="utf-8") as file:
            file.write(f"{call}\n")
        return self.calls.count(call)


def _hash(draft: Draft) -> str:
    return material_hash(material(draft.model_dump(mode="json")))


class StandInChannel:
    def __init__(
        self,
        *,
        answers: Mapping[str, Answer] | None = None,
        agreed: Draft | None = None,
        comment: str = DECLINE_COMMENT,
        confirms_hash: Sha256 | None = None,
        lost: frozenset[Call] = frozenset(),
        tally: Tally | None = None,
    ) -> None:
        self._answers = answers or {}
        self._agreed = agreed
        self.comment = comment
        self._confirms_hash = confirms_hash  # a service that hashes something else than it was shown
        self._lost = lost  # calls the service counts and never answers
        self.tally = tally or MemoryTally()
        self.asked: list[tuple[About, str]] = []
        self.shown: list[Draft] = []

    def ask(self, about: About, question: str) -> Answer:
        assert len(question.strip()) >= SHORTEST_QUESTION, "the service refuses this question as too short"
        self.asked.append((about, question))
        if self.tally.add("ask") > runtime.MAX_QUESTIONS:
            raise ChannelClosed("cap_reached")
        if "ask" in self._lost:
            raise ChannelClosed("no_response")
        return self._answers.get(about.key, GENERIC)

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        self.shown.append(draft)
        count = self.tally.add("confirm")
        if count > runtime.MAX_CONFIRMATIONS:
            raise ChannelClosed("cap_reached")
        if "confirm" in self._lost:
            raise ChannelClosed("no_response")
        if self._agreed is None or _hash(draft) != _hash(self._agreed):
            return DeclineReply(comment=self.comment)
        return Confirmed(confirmation_id=f"CNF-{count:05d}", service_hash=self._confirms_hash or _hash(draft))
