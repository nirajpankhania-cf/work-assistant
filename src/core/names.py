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


def best_fit(words: str, records: Iterable[Known]) -> Id | None:
    """The one record with more of the words in one of its names than any other record has. None: a tie."""
    held = sorted(((_held(words, each), each.record_id) for each in records), reverse=True)
    if not held or held[0][0] == 0 or (len(held) > 1 and held[1][0] == held[0][0]):
        return None
    return held[0][1]


def agreed(words: str, records: Sequence[Known], pick: Callable[[], int | None]) -> Id | None:
    """The record a model picked, when no other record holds as many of the words. `pick` gives its index.

    The model is asked only when one record is ahead, because no other pick could be taken.
    """
    ahead = best_fit(words, records)
    index = pick() if ahead else None
    return ahead if index is not None and records[index].record_id == ahead else None


def _held(words: str, record: Known) -> int:
    said = _words(words)
    return max(sum(_stands_in(word, _words(name)) for word in said) for name in record.names)


def _stands_in(word: str, name: frozenset[str]) -> bool:
    return word in name or (len(word) >= SHORTEST_START and any(whole.startswith(word) for whole in name))


def _words(text: str) -> frozenset[str]:
    """ "Laurel's" stays one word, so that a person's own thing is not taken for the record "Laurel ..."."""
    return frozenset(re.findall(r"[\w'\u2019]+", text.casefold()))
