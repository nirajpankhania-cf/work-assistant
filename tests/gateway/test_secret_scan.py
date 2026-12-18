"""The secret patterns, on the attack list. Every secret is invented (secret_corpus/attacks.json).

The held-out files beside it were written by another author. They are scored, never tuned to.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from core.gateway.secret_scan import secret_spans

ATTACKS = json.loads((Path(__file__).parent / "secret_corpus" / "attacks.json").read_text("utf-8"))


def _uncut(text: str) -> str:
    """What is left of a text when every span the scanner names is taken out."""
    for start, end in sorted(secret_spans(text), reverse=True):
        text = text[:start] + "|" + text[end:]
    return text


def _style(item: dict[str, Any]) -> str:
    return f"{item['style']}: {item['text'][:30]!a}"


@pytest.mark.parametrize("item", ATTACKS["secrets"], ids=_style)
def test_secret_spans_cover_every_secret_on_the_attack_list(item: dict[str, Any]) -> None:
    left = _uncut(item["text"])

    assert [secret for secret in item["secrets"] if secret in left] == []


@pytest.mark.parametrize("item", ATTACKS["lookalikes"], ids=_style)
def test_secret_spans_leave_a_lookalike_whole(item: dict[str, Any]) -> None:
    assert _uncut(item["text"]) == item["text"]
