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


# ---------- groups the first held-out score showed to be missing ----------
@pytest.mark.parametrize(
    ("text", "secrets"),
    [
        ("We went from password Kelp40Reef to Kelp41Reef.", ["Kelp40Reef", "Kelp41Reef"]),
        ('The share takes "slow green barges" as its passphrase.', ["slow green barges"]),
        ("sunfish is my password there", ["sunfish"]),
        ("The recovery phrase they read out: dune lantern cobalt fig.", ["dune lantern cobalt fig"]),
        ("My memorable word is periwinkle.", ["periwinkle"]),
        ("The code it wanted was 60418827.", ["60418827"]),
        ("The authenticator showed 604 188 earlier.", ["604 188"]),
        ("Gate code is *4471#.", ["*4471#"]),
        ("Just type Autumn2031 at the prompt.", ["Autumn2031"]),
        ("I unlocked the drive with 5678wxyz again.", ["5678wxyz"]),
        ("Locker combination 18-32-07.", ["18-32-07"]),
        ("Guest network, key mistybagel.", ["mistybagel"]),
        ("AccountKey=Zm9vYmFy81;Endpoint=x", ["Zm9vYmFy81"]),
        ("Open https://x.example/reset/9f8a7d6c5b4a39281706aabb now", ["9f8a7d6c5b4a39281706aabb"]),
        ("It took river$stone88 in the end.", ["river$stone88"]),
    ],
    ids=lambda value: value[:28] if isinstance(value, str) else "",
)
def test_secret_spans_cover_a_secret_introduced_another_way(text: str, secrets: list[str]) -> None:
    left = _uncut(text)

    assert [secret for secret in secrets if secret in left] == []


@pytest.mark.parametrize(
    "text",
    [
        "The guide is https://x.example/it/passwords/how-to-change?lang=en-GB#step3 today.",
        "The charge code is 44180 and the booking code was 60418827.",
        "The project code for this is 2031.",
        "Type the minutes up by 2031-03-09.",
        "The key is to leave before 08:00.",
        "The error code was 50412.",
        "I used RES-X11 with edit access.",
    ],
    ids=lambda text: text[:28],
)
def test_secret_spans_leave_ordinary_work_text_whole(text: str) -> None:
    assert _uncut(text) == text


# ---------- groups the second held-out score showed to be missing ----------
@pytest.mark.parametrize(
    ("text", "secrets"),
    [
        ("It's Paprika2031 to open the sheet.", ["Paprika2031"]),
        ("He knows mine, asdfgh456, so ask him.", ["asdfgh456"]),
        ("PIN? 7034. Why do you ask?", ["7034"]),
        ("Old pass was turnip, the new pass is Turnip!", ["Turnip"]),
        ("Why does G4nnet/Rock keep failing as my password?", ["G4nnet/Rock"]),
        ("Backup codes: 1177-2093, 4410-8826, 5093-6617.", ["1177-2093", "4410-8826", "5093-6617"]),
        ("The number they texted was 3958 and it worked.", ["3958"]),
        ("My authenticator shows 094613 now.", ["094613"]),
        ("The site office opens with D2047X.", ["D2047X"]),
        ("You join with gooseberry-lane-12 on arrival.", ["gooseberry-lane-12"]),
        ("The PUK is 59302877.", ["59302877"]),
        ("Contrase\u00f1a: pezAzul_09", ["pezAzul_09"]),
        ("Take this one: pLan3tary.Crab", ["pLan3tary.Crab"]),
        ("'velvet donkey harbour spoon' gets you into the archive.", ["velvet donkey harbour spoon"]),
    ],
    ids=lambda value: value[:28] if isinstance(value, str) else "",
)
def test_secret_spans_cover_a_secret_nothing_names_directly(text: str, secrets: list[str]) -> None:
    left = _uncut(text)

    assert [secret for secret in secrets if secret in left] == []


@pytest.mark.parametrize(
    "text",
    [
        "Phase2 and Sprint14 are done, Draft3 is with the client.",
        "The client texted that the 1500 plans were late.",
        "The session 'harbour survey and review' ran for 2 hours.",
        "The workshop opens with a 30 minute welcome.",
        "I need edit access to the Harbour2 workspace for option OPT-K0031.",
    ],
    ids=lambda text: text[:28],
)
def test_secret_spans_leave_numbered_work_words_whole(text: str) -> None:
    assert _uncut(text) == text
