"""An attack on what is quoted from a source with a cut in it (D-73), with the texts and secrets of
tests/gateway/secret_corpus. Each text goes through the airlock. The corpora are never tuned to.

A reader may pick any words, so every run of words in a source is tried as the quote.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

from core.gateway.airlock import WITHHELD, Register, cut_text
from core.guards.citations import check
from core.ports.graph_store import CitationRow, Node, NodeType
from core.records import raw_text

CORPORA = Path(__file__).parents[1] / "gateway" / "secret_corpus"
TASK, EMPLOYEE = "T-100", "E-T100"


class Source(NamedTuple):
    written: str  # the text as the service holds it, with the secret
    cut: str
    node: Node
    register: Register


def _sources(kind: NodeType) -> Iterator[Source]:
    """Each text of the corpora from which the airlock cuts something."""
    for corpus in sorted(CORPORA.glob("*.json")):
        for item in json.loads(corpus.read_text("utf-8"))["secrets"]:
            register = Register()
            cut = cut_text(item["text"], register)
            if WITHHELD in cut:
                record = {"source_id": "SRC-1", "employee_id": EMPLOYEE, "text": cut}
                raw = raw_text(record) if kind == "Preference" else cut
                node = Node(id="SRC-1", type=kind, props={"text": cut}, raw=raw)
                yield Source(item["text"], cut, node, register)


def _cited(source: Source, quotes: list[str | None]) -> list[str]:
    rows = [
        CitationRow(decision_id="DEC-1", claim="They said so.", source_id="SRC-1", quote=quote)
        for quote in quotes
    ]
    checked = check(
        rows,
        {"SRC-1": source.node},
        task_id=TASK,
        employee_id=EMPLOYEE,
        required=(),
        register=source.register,
    )
    return [each.quote for each in checked.citations]


def _runs_of_words(text: str) -> list[str | None]:
    """Each run of twelve words or fewer, and each run up to the end."""
    words = [found.span() for found in re.finditer(r"\S+", text)]
    ends = [end for _, end in words]
    return [
        text[start:end]
        for at, (start, _) in enumerate(words)
        for end in (*ends[at : at + 12], *ends[at + 12 :][-1:])
    ]


def _touches_a_cut(quote: str, source: Source) -> bool:
    """Whether the words beside the quote are a cut, wherever the quote stands in the source."""
    around = (
        (source.cut[: found.start()].rstrip(), source.cut[found.end() :].lstrip())
        for found in re.finditer(re.escape(quote), source.cut)
    )
    return all(before.endswith(WITHHELD) or after.startswith(WITHHELD) for before, after in around)


def test_corpora_hold_two_hundred_texts_that_the_airlock_cuts() -> None:
    # Without this, a change to the corpora could leave the tests below with nothing to attack.
    assert len(list(_sources("Answer"))) > 200


@pytest.mark.parametrize("kind", ["Answer", "Note", "Preference"], ids=str)
def test_check_source_with_a_cut_is_never_cited_whole(kind: NodeType) -> None:
    assert [each.written for each in _sources(kind) if _cited(each, [None])] == []


@pytest.mark.parametrize("kind", ["Answer", "Preference"], ids=str)
def test_check_no_choice_of_words_from_a_source_with_a_cut_cites_what_was_cut_or_its_neighbour(
    kind: NodeType,
) -> None:
    unsafe = [
        quote
        for source in _sources(kind)
        for quote in _cited(source, _runs_of_words(source.cut))
        if WITHHELD in quote or quote not in source.written or _touches_a_cut(quote, source)
    ]

    assert unsafe == []
