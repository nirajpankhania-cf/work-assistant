"""How the employee's reason for a no is read (ARCHITECTURE.md §5.6). No comment is kept."""

from collections.abc import Callable, Iterator, Mapping

from core.contracts import Declined


class Declines(Mapping[str, Callable[[str], Declined]]):
    """The words are the employee's own, and say that they do not confirm the terms. Clause 8 of the
    policy then leaves a pending request as it is, whatever the words are, so they are not classified."""

    def __getitem__(self, comment: str) -> Callable[[str], Declined]:
        return lambda sealed_id: Declined(sealed_id=sealed_id, reading="withholds")

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0
