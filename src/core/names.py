"""Which record's name holds the most of an employee's words (D-74). Pure.

This says how well words and a name match, and never what the words mean: "Tallow review" can be the project
of that name or a review for Tallow. A model reads that (M6), and its pick counts only when no other record
fits as well. A whole name is found before this, by each workflow.
"""

import re
from collections.abc import Iterable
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


def holds_all(words: str, record: Known) -> bool:
    """Every word stands in one name of the record, whole or as the start of a word ("repo")."""
    return 0 < len(_words(words)) == _held(words, record)


def _held(words: str, record: Known) -> int:
    said = _words(words)
    return max(sum(_stands_in(word, _words(name)) for word in said) for name in record.names)


def _stands_in(word: str, name: frozenset[str]) -> bool:
    return word in name or (len(word) >= SHORTEST_START and any(whole.startswith(word) for whole in name))


def _words(text: str) -> frozenset[str]:
    """ "Laurel's" stays one word, so that a person's own thing is not taken for the record "Laurel ..."."""
    return frozenset(re.findall(r"[\w'\u2019]+", text.casefold()))
