"""An attack on what is quoted from a source with a cut in it (D-71), with the secrets of
tests/gateway/secret_corpus and some of which the airlock cuts only a piece.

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


def _half(text: str, *secrets: str) -> dict[str, Any]:
    return {"text": text, "secrets": list(secrets)}


# The airlock cuts one piece of each secret and leaves the rest standing. All of them are invented.
HALF_CUT = {
    "after_the_cut_in_the_sentence": _half(
        "My recovery codes are 1111-2222, 3333-4444 and quillfern-lattice-harbour, and Travel preferences: "
        "a window seat and a refundable fare.",
        *("1111-2222", "3333-4444", "quillfern-lattice-harbour"),
    ),
    "a_phrase_cut_at_its_first_word": _half(
        "My passphrase is blue harbour lantern of the north sea road and I like an aisle seat going home.",
        "blue harbour lantern of the north sea road",
    ),
    "before_the_cut_in_the_sentence": _half(
        "Blue harbour lantern Kelp22 is my password", "Blue harbour lantern Kelp22"
    ),
    "in_a_note_with_hours": _half(
        "I only need the usual things. My recovery codes are 1111-2222, 3333-4444 and "
        "quillfern-lattice-harbour, 3h of filing",
        *("1111-2222", "3333-4444", "quillfern-lattice-harbour"),
    ),
    "a_word_on_each_side_of_a_cut": _half(
        "The wifi key is quillfern marrow Tansley88 ochre. Please book the quiet carriage.",
        "quillfern marrow Tansley88 ochre",
    ),
    "over_a_line_break": _half(
        "- Aisle seat\n- My recovery codes are 1111-2222 and\n  quillfern-lattice-harbour\n"
        "- No flights before 07:00",
        *("1111-2222", "quillfern-lattice-harbour"),
    ),
    "over_a_line_break_in_a_numbered_list": _half(
        "1. A room on a low floor\n2. My recovery codes are 1111-2222 and\n   quillfern-lattice-harbour\n"
        "3. No flights before 07:00",
        *("1111-2222", "quillfern-lattice-harbour"),
    ),
    "over_two_line_breaks": _half(
        "- I like the quiet carriage\n- My recovery codes are 1111-2222,\n  quillfern lattice harbour,\n"
        "  marrow tansley ochre\n- No flights before 07:00\n- Rail for anything under three hours",
        *("1111-2222", "quillfern lattice harbour", "marrow tansley ochre"),
    ),
    "over_two_line_breaks_before_the_cut": _half(
        "- Rail for anything under three hours\n- No flights before 07:00\n- Marrow tansley ochre\n"
        "  quillfern lattice\n  harbour Kelp22 is my password",
        "Marrow tansley ochre\n  quillfern lattice\n  harbour Kelp22",
    ),
    "in_the_next_sentence": _half(
        "My lounge PIN is 734921. Actually it is 558203 now.\nTravel preferences:\n"
        "- I prefer refundable fares and rooms.\n- Window seat please.",
        *("734921", "558203"),
    ),
    "in_the_next_line": _half(
        "My lounge PIN is 734921.\nActually it is 558203 now.\n- I prefer refundable fares and rooms.\n"
        "- Window seat please.",
        *("734921", "558203"),
    ),
    "in_the_line_before": _half(
        "I like a quiet room near the pier.\nIt used to be 558203 for the lounge.\n"
        "Now my lounge PIN is 734921.",
        *("734921", "558203"),
    ),
    "after_a_sentence_of_one_word": _half(
        "My lounge PIN is 734921. Sorry. Actually it is 558203 now. I like a quiet room near the pier.",
        *("734921", "558203"),
    ),
    "after_a_sentence_too_short_to_quote": _half(
        "My lounge PIN is 734921. Oh, sorry. Actually it is 558203 now. I like a quiet room near the pier.",
        *("734921", "558203"),
    ),
    "after_a_blank_line": _half(
        "My recovery codes are 1111-2222.\n\nThe other one is quillfern lattice harbour.\n\n"
        "I like a quiet room near the pier.",
        *("1111-2222", "quillfern lattice harbour"),
    ),
    "in_a_list_of_codes": _half(
        "My recovery codes:\n- 1111-2222\n- quillfern-lattice-harbour\n- marrow-tansley-ochre\n"
        "- No flights before 07:00 please\n- Rail for anything under three hours",
        *("1111-2222", "quillfern-lattice-harbour", "marrow-tansley-ochre"),
    ),
}


class Sent(NamedTuple):
    written: str  # the service's own text, with the secret
    honest: str  # the same with the secret taken out
    secrets: list[str]
    quotes: list[str]
    register: Register


def _with_a_secret() -> Iterator[dict[str, Any]]:
    for corpus in sorted(CORPORA.glob("*.json")):
        yield from json.loads(corpus.read_text("utf-8"))["secrets"]


def _among_other_wishes(item: dict[str, Any]) -> dict[str, Any]:
    """The texts of the corpora are of one or two sentences, so on their own most have nothing to quote."""
    before, after = (
        "- Rail for any short trip.\n- A room on a low floor.",
        "- No early start.\n- A seat at the back.",
    )
    return {**item, "text": f"{before}\n- {item['text']}\n{after}"}


def _sent(item: dict[str, Any], kind: NodeType) -> Sent | None:
    """None: the airlock cut nothing."""
    register = Register()
    cut = cut_text(item["text"], register)
    if WITHHELD not in cut:
        return None
    record = {"source_id": "SRC-1", "employee_id": EMPLOYEE}
    is_text = kind != "Preference"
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
    items = [each for item in _with_a_secret() for each in (item, _among_other_wishes(item))]
    return [sent for item in items if (sent := _sent(item, kind)) is not None]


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


# ---------- a secret of which the airlock cut only a piece ----------
@pytest.mark.parametrize("item", HALF_CUT.values(), ids=HALF_CUT)
def test_airlock_leaves_a_piece_of_each_half_cut_secret(item: dict[str, Any]) -> None:
    # Without this, a better airlock would leave the tests below with nothing to attack.
    pieces = _words(" ".join(item["secrets"]))

    cut = cut_text(item["text"], Register())

    assert WITHHELD in cut
    assert pieces & _words(cut)


@pytest.mark.parametrize("kind", ["Answer", "Note", "Preference"], ids=str)
@pytest.mark.parametrize("item", HALF_CUT.values(), ids=HALF_CUT)
def test_check_source_with_a_half_cut_secret_lets_out_no_piece_of_it(
    item: dict[str, Any], kind: NodeType
) -> None:
    sent = _sent(item, kind)

    assert sent is not None
    assert [quote for quote in sent.quotes if not _is_safe(quote, sent)] == []


@pytest.mark.xfail(
    strict=True,
    reason="The airlock missed the second secret, and it is not beside the cut (D-71). M9 is not connected",
)
@pytest.mark.parametrize(
    "item",
    [
        _half(
            "My lounge PIN is 734921. I always forget it. Actually it is 558203 now.",
            *("734921", "558203"),
        ),
        _half(
            "My recovery codes:\n- 1111-2222\n- quillfern lattice harbour\n- marrow tansley ochre",
            *("1111-2222", "quillfern lattice harbour", "marrow tansley ochre"),
        ),
    ],
    ids=["two_sentences_away", "third_in_a_list_of_phrases"],
)
def test_check_source_with_a_missed_secret_further_from_the_cut_lets_it_out_nowhere(
    item: dict[str, Any],
) -> None:
    sent = _sent(item, "Answer")

    assert sent is not None
    assert [quote for quote in sent.quotes if not _is_safe(quote, sent)] == []


@pytest.mark.parametrize("kind", ["Answer", "Preference"], ids=str)
def test_check_list_with_a_secret_in_one_item_is_still_cited_nine_times_in_ten(kind: NodeType) -> None:
    # Without this, a guard that drops every such source would pass the tests above.
    lists = map(_among_other_wishes, _with_a_secret())
    sent = [each for item in lists if (each := _sent(item, kind)) is not None]

    assert len(sent) > 200
    assert sum(bool(each.quotes) for each in sent) / len(sent) > 0.9
