"""Which record's name holds the most of an employee's words (D-72). Pure.

This says how well words and a name match, and never what the words mean: "Tallow review" can be the project
of that name or a review for Tallow. A model reads that (M6), and its pick counts only when no other record
fits as well. A whole name is found before this, by each workflow.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from core.contracts import Id

SHORTEST_START = 4  # letters. Fewer can start too many words.


@dataclass(frozen=True, slots=True)
class Known:
    """A record as people call it."""

    record_id: Id
    names: tuple[str, ...]  # the one it has now, and every former one
    client: str = ""  # the client's name, for a project


def best_fit(words: str, records: Iterable[Known]) -> Id | None:
    """The one record with more of the words in one of its names than any other record has. None: a tie.

    A client's name counts for each project of that client, so it can break no tie between them. Alone it
    chooses none, not even the only one: the work may be a new job for that client.
    """
    ranked = sorted(records, key=lambda each: _held(words, each), reverse=True)
    if not ranked or (len(ranked) > 1 and _held(words, ranked[1]) == _held(words, ranked[0])):
        return None
    first = ranked[0]
    return first.record_id if _held(words, first) > _count(words, first.client) else None


def agreed(words: str, records: Sequence[Known], pick: Callable[[], int | None]) -> Id | None:
    """The record a model picked, when no other record holds as many of the words. `pick` gives its index.

    The model is asked only when one record is ahead, because no other pick could be taken.
    """
    ahead = best_fit(words, records)
    index = pick() if ahead else None
    return ahead if index is not None and records[index].record_id == ahead else None


def _held(words: str, record: Known) -> int:
    return max(_count(words, f"{name} {record.client}") for name in record.names)


def _count(words: str, name: str) -> int:
    return sum(_stands_in(word, _words(name)) for word in _words(words))


def _stands_in(word: str, name: frozenset[str]) -> bool:
    return word in name or (len(word) >= SHORTEST_START and any(whole.startswith(word) for whole in name))


def _words(text: str) -> frozenset[str]:
    """ "Laurel's" stays one word, so it does not count for the record "Laurel Drive". The word beside it
    can: for "Laurel's drive" the model must see that the drive is a person's own."""
    return frozenset(re.findall(r"[\w'\u2019]+", text.casefold()))
