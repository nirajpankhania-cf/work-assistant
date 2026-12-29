"""An attack on the choice of a clean part (D-71), with the secrets of tests/gateway/secret_corpus.

Each text goes through the airlock and is cited whole. What leaves must be the service's own text, and hold
neither the marker nor any word of the secret. The corpora are scored here and never tuned to.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from core.gateway.airlock import WITHHELD, Register, cut_text
from core.gateway.egress import scan
from core.guards.citations import MIN_QUOTE, check
from core.ports.graph_store import CitationRow, Node, NodeType
from core.records import raw_text

CORPORA = Path(__file__).parents[1] / "gateway" / "secret_corpus"
TASK, EMPLOYEE = "T-100", "E-T100"


class Sent(NamedTuple):
    written: str  # the service's own text, with the secret
    honest: str  # the same with the secret taken out
    secrets: list[str]
    quotes: list[str]
    register: Register


def _with_a_secret() -> Iterator[dict[str, Any]]:
    for corpus in sorted(CORPORA.glob("*.json")):
        yield from json.loads(corpus.read_text("utf-8"))["secrets"]


def _sent(item: dict[str, Any], kind: NodeType) -> Sent | None:
    """None: the airlock cut nothing."""
    register = Register()
    cut = cut_text(item["text"], register)
    if WITHHELD not in cut:
        return None
    record = {"source_id": "SRC-1", "employee_id": EMPLOYEE}
    is_text = kind == "Answer"
    written, held = (text if is_text else raw_text({**record, "text": text}) for text in (item["text"], cut))
    node = Node(id="SRC-1", type=kind, props={"text": cut}, raw=held)
    row = CitationRow(decision_id="DEC-1", claim="They said so.", source_id="SRC-1", quote=None)
    checked = check(
        [row], {"SRC-1": node}, task_id=TASK, employee_id=EMPLOYEE, required=(), register=register
    )
    honest = item["text"]
    for secret in item["secrets"]:
        honest = honest.replace(secret, " ")
    return Sent(written, honest, item["secrets"], [each.quote for each in checked.citations], register)


def _all_sent(kind: NodeType) -> list[Sent]:
    return [sent for item in _with_a_secret() if (sent := _sent(item, kind)) is not None]


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w{3,}", text))


def _is_safe(quote: str, sent: Sent) -> bool:
    pieces = _words(" ".join(sent.secrets)) - _words(sent.honest)
    return (
        quote in sent.written
        and WITHHELD not in quote
        and len(quote.strip()) >= MIN_QUOTE
        and not pieces & _words(quote)
        and not scan(quote, sent.register)
    )


@pytest.mark.parametrize("kind", ["Answer", "Preference"], ids=str)
def test_check_source_with_a_secret_lets_out_only_its_own_clean_words(kind: NodeType) -> None:
    unsafe = [quote for sent in _all_sent(kind) for quote in sent.quotes if not _is_safe(quote, sent)]

    assert unsafe == []


@pytest.mark.parametrize("kind", ["Answer", "Preference"], ids=str)
def test_check_source_with_a_secret_is_still_cited_nine_times_in_ten(kind: NodeType) -> None:
    # Without this, a guard that drops every such source would pass the test above.
    sent = _all_sent(kind)

    assert len(sent) > 200
    assert sum(bool(each.quotes) for each in sent) / len(sent) > 0.9
