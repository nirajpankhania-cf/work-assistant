"""How the employee's reason for a no is read (ARCHITECTURE.md §5.6). No comment is kept."""

from collections.abc import Callable, Iterator, Mapping

from core.contracts import Declined, DraftField

# The service's own fixed comments on a draft that is wrong, and the field each is about.
_WRONG: Mapping[str, DraftField] = {
    "I already have a request for this trip.": "request_id",
    "This is a new trip, not a change.": "request_id",
    "That is not the option I would pick.": "option_id",
    "That total does not look right.": "estimate_usd",
    "That is the wrong charge code.": "charge_code",
    "Check whether this needs an exception.": "exception",
}


class Declines(Mapping[str, Callable[[str], Declined]]):
    """Any other words are the employee's own, and say that they do not confirm the terms. Clause 8 of the
    policy then leaves a pending request as it is, whatever the words are, so they are not classified."""

    def __getitem__(self, comment: str) -> Callable[[str], Declined]:
        if field := _WRONG.get(comment):
            return lambda sealed_id: Declined(sealed_id=sealed_id, reading="field_wrong", fields=(field,))
        return lambda sealed_id: Declined(sealed_id=sealed_id, reading="withholds")

    def __iter__(self) -> Iterator[str]:
        return iter(_WRONG)

    def __len__(self) -> int:
        return len(_WRONG)
