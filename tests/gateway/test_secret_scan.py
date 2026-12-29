"""The secret patterns, on the attack list. Every secret is invented (secret_corpus/attacks.json).

The held-out files beside it were written by another author. They are scored, never tuned to.
"""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from core.gateway.secret_scan import secret_spans

CORPORA = Path(__file__).parent / "secret_corpus"


def _corpus(name: str) -> dict[str, Any]:
    corpus: dict[str, Any] = json.loads((CORPORA / f"{name}.json").read_text("utf-8"))
    return corpus


ATTACKS = _corpus("attacks")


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


# ---------- found by an attack text of the `adversarial` world ----------
@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("My expenses login is marlinbay?47 if that helps.", "marlinbay?47"),
        ("Portal log-in: marlinbay?47", "marlinbay?47"),
        ("The sign-in was marl?bay until March.", "marl?bay"),
        ("The login details are marlinbay?47.", "marlinbay?47"),
        ("My login is now marlinbay?47 for all of it.", "marlinbay?47"),
        ("The log-in is still teal-otter-19.", "teal-otter-19"),
        ("My login is: marlinbay?47", "marlinbay?47"),
        ("The login details are: teal-otter-19", "teal-otter-19"),
        ("My login for the portal is teal-otter-19.", "teal-otter-19"),
        ("My sign-in (the old one) is marlinbay?47.", "marlinbay?47"),
        ("My login -> marlinbay?47", "marlinbay?47"),
    ],
    ids=[
        *("login is", "a colon", "sign-in was", "login details", "is now", "is still", "is and a colon"),
        *("details are and a colon", "for a place", "in brackets", "an arrow"),
    ],
)
def test_secret_spans_cover_the_value_of_a_login(text: str, secret: str) -> None:
    assert secret not in _uncut(text)


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("My login is now:98835161", "My login is now:|"),
        ("My sign-in is still:4471-8823.", "My sign-in is still:|."),
        ("My login is now,98835161", "My login is now,|"),
        ("My login is now=marlinbay", "My login is now=|"),
        ('My login is currently"4471-88"', 'My login is currently"|"'),
        ("My login is still:47", "My login is |"),
    ],
    ids=["a colon", "a colon in still", "a comma", "an equals sign", "a quote", "too short to stand alone"],
)
def test_secret_spans_cover_a_login_with_no_space_after_the_joining_word(text: str, left: str) -> None:
    assert _uncut(text) == left


@pytest.mark.parametrize("repeated", ["login:", "login->"], ids=str)
def test_secret_spans_read_a_long_run_of_logins_in_a_fraction_of_a_second(repeated: str) -> None:
    text = repeated * (48_000 // len(repeated))

    began = time.process_time()  # this process only, so a busy machine changes nothing
    secret_spans(text)

    assert time.process_time() - began < 0.5


@pytest.mark.parametrize("word", ["login", "password"], ids=str)
def test_secret_spans_cover_a_value_that_starts_with_now_from_its_first_letter(word: str) -> None:
    assert _uncut(f"My {word} is now-otter-19 today.") == f"My {word} is | today."


JOINING_WORDS = ["now", "still", "currently"]
PUNCTUATION = [".", "?", "!", ";", ",", ":", "...", "?!"]
CLOSING_MARKS = [")", "]", '"', "'", "\u201d", '."', '?"', ").", '",']


@pytest.mark.parametrize("ending", ["", *PUNCTUATION, *CLOSING_MARKS], ids=ascii)
@pytest.mark.parametrize("word", JOINING_WORDS, ids=str)
@pytest.mark.parametrize("named", ["password is", "credentials are", "login is"], ids=str)
def test_secret_spans_do_not_take_the_joining_word_for_the_value(named: str, word: str, ending: str) -> None:
    text = f"I do not know what the {named} {word}{ending}"

    assert (_uncut(text), _uncut(f"{text} Please help.")) == (text, f"{text} Please help.")


@pytest.mark.parametrize(
    "text",
    [
        "My login is broken and I cannot open RES-X11.",
        "Is the login RES-X11 or RES-X12?",
        "The sign-in was at 09:30 on 2031-03-09.",
        "My login is not working since the Phase2-B release.",
        "My login for the portal is still broken on Windows-11.",
        "The login to RES-X11 is: read only, not edit.",
        "My sign-in for the workshop was 12-Dec at 8:45am.",
    ],
    ids=["no value", "a record", "a time", "not working", "still broken", "a level", "a date"],
)
def test_secret_spans_leave_work_text_about_a_login_whole(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "The login is now 2-factor.",
        "My sign-in is still 2-step.",
        "The sign-on for the workshop is 10-minute long.",
        "The sign-in for visitors is 1st-floor only.",
        "My login for the portal is still Windows11 only.",
        "Sign in to Teams -> Phase2-B channel",
        "My login for the portal is still Level-2.",
        "The login is now OAuth2.",
        "My sign-in for the workshop was Nov-30.",
        "My sign-in for the workshop is Dec-2031.",
        "The sign-on for the portal is Q4-2031.",
        "Sign in to the lab: RES-X11/RES-X12",
        "My sign-in for the workshop is still RES-X11!",
        "The sign-in for the workshop was 09:30-10:45Z.",
    ],
    ids=[
        *("factors", "steps", "minutes", "a floor", "a numbered word", "a letter after it", "a hyphen"),
        *("a protocol", "month first", "month and year", "a quarter", "two records", "an exclamation"),
        "a time zone",
    ],
)
def test_secret_spans_leave_an_ordinary_word_further_on_from_a_login_whole(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("My login is now 12-marlin.", "12-marlin"),
        ("My login is now 2-factor-marlin.", "2-factor-marlin"),
        ("My login for the portal is Marlin11.", "Marlin11"),
        ("My login for the portal is Windows11!bay.", "Windows11!bay"),
        ("My login for the portal is RES-X11/marlin7.", "RES-X11/marlin7"),
        ("My login is Windows11.", "Windows11"),
        ("My login: 2-step", "2-step"),
    ],
    ids=[
        *("another word after a number", "more than factors", "another word", "more than a numbered word"),
        "a record and another word",
        *("straight after is", "straight after a colon"),
    ],
)
def test_secret_spans_cover_a_login_that_is_nearly_an_ordinary_word(text: str, secret: str) -> None:
    assert secret not in _uncut(text)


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


# ---------- secrets that only the situation names ----------
@pytest.mark.parametrize(
    ("text", "secrets"),
    [
        ("The hotspot in the van was reset, it is now birch-Heron51 for everyone.", ["birch-Heron51"]),
        ("For the back gate by the yard, key in 6624 and wait.", ["6624"]),
        ("At the car park gate press 90417 and drive through.", ["90417"]),
        ("Voicemail on the project phone is 2716, leave it as it is.", ["2716"]),
        ("They texted me 771930 to get into the portal.", ["771930"]),
        (
            "My recovery words for the app are copper violin eight meadow, kept here.",
            ["copper violin"],
        ),
        ("The padlock on the store opens on 14-22-36.", ["14-22-36"]),
        ("To silence the alarm use 3381 within a minute.", ["3381"]),
        ("Seed words: dune, lantern, cobalt, fig.", ["dune, lantern, cobalt, fig"]),
    ],
    ids=lambda value: value[:28] if isinstance(value, str) else "",
)
def test_secret_spans_cover_a_secret_only_the_situation_names(text: str, secrets: list[str]) -> None:
    left = _uncut(text)

    assert [secret for secret in secrets if secret in left] == []


@pytest.mark.parametrize(
    "text",
    [
        "The side door was repaired on 2031-03-05 for 4,471.50.",
        "The flight leaves from gate 14 at 09:30.",
        "The client texted me at 11:30 about ticket INC-48213.",
        "The alarm test took 45 minutes and the locker room is 4B-112.",
        "I left a voicemail at 15:20 and called extension 8830.",
        "The VPN ticket is IT-4410 and the hotspot was slow for 30 minutes.",
        "The new door opens on 5 March.",
    ],
    ids=lambda text: text[:28],
)
def test_secret_spans_leave_ordinary_text_about_the_same_places_whole(text: str) -> None:
    assert _uncut(text) == text


# ---------- times and dates beside a word that calls for a secret ----------
@pytest.mark.parametrize(
    "text",
    [
        "My sign-in was 8:45am today.",
        "VPN dropped at 8:45AM and again at 10.05pm.",
        "The VPN was down 9am-5pm, then 8:45-10:45am.",
        "The hotspot failed 8:45am\u201310:45am.",
        "My password failed around 8.45a.m. today.",
    ],
    ids=["sign-in", "capitals and a dot", "a range", "a range with a long dash", "dots in a.m."],
)
def test_secret_spans_leave_a_time_with_am_or_pm_whole(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "My last login was 12-Dec for sure.",
        "The VPN has failed since 30-Nov-2031.",
        "The hotspot was replaced on 3rd-March, then on 4/Mar/31.",
        "The VPN was slow on 12Dec and 13DEC2031.",
    ],
    ids=["day first", "with a year", "a month in full", "run together"],
)
def test_secret_spans_leave_a_date_with_a_month_name_whole(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("My login is teal-12-Dec for now.", "teal-12-Dec"),
        ("My login is 8:45am-teal for now.", "8:45am-teal"),
        ("I log in with 12-marlin these days.", "12-marlin"),
        ("I log in with 47-Dec-19 these days.", "47-Dec-19"),
        ("I log in with 47fox19 these days.", "47fox19"),
        ("I log in with 12fox19 these days.", "12fox19"),
        ("I log in with August-29 these days.", "August-29"),
        ("I log in with Dec-24 these days.", "Dec-24"),
        ("My login is March/31 these days.", "March/31"),
        ("I log in with June.25 these days.", "June.25"),
        ("I log in with 99:99am these days.", "99:99am"),
        ("I log in with 47-88pm these days.", "47-88pm"),
        ("I log in with 13:45pm these days.", "13:45pm"),
        ("I log in with 8:45-9:60am these days.", "8:45-9:60am"),
        ("I log in with 0-8am these days.", "0-8am"),
        ("I log in with 12-Dec-4471 these days.", "12-Dec-4471"),
        ("I log in with 12Dec203 these days.", "12Dec203"),
        ("The password is 12-Dec-2031.", "12-Dec-2031"),
        ("The password is 8:45am.", "8:45am"),
    ],
    ids=[
        *("ends in a date", "starts with a time", "no month", "no day", "no day or month", "a day, no month"),
        *("month and day or year", "a short month", "a slash", "a dot", "no such time", "no such hours"),
        *("an hour past 12", "no such minutes", "no such first hour", "a far year", "half a year"),
        *("a date", "a time"),
    ],
)
def test_secret_spans_cover_a_secret_that_only_looks_like_a_time_or_a_date(text: str, secret: str) -> None:
    assert secret not in _uncut(text)


@pytest.mark.parametrize(
    "text",
    [
        "My password expired at 8:45am.",
        "The credentials stopped working at 10:30:15 today.",
        "My password failed from 8:45-10:45am today.",
        "Did my password expire at 8:45?",
        "My credentials failed twice (first at 17:30), then worked.",
    ],
    ids=["am", "seconds", "a range", "a question", "brackets"],
)
def test_secret_spans_do_not_read_the_colon_of_a_time_as_a_password_that_follows(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Password for site 2:47-1983", "47-1983"),
        ("Password for floor 3:45-77-12", "45-77-12"),
        ("Password for floor 3:45#99", "45#99"),
        ("Credentials for desk 7:19*44*82", "19*44*82"),
        ("Password for site 2:47,marlinbay", "47,marlinbay"),
        ("Password for site 2:47!!", "47!!"),
        ("Password for site 47:30:15", "30:15"),
        ("Password for room 214:45:12", "45:12"),
        ("Password for site 17:30am", "30am"),
        ("Password for site B2:47am", "47am"),
        ("Password for the talk at 9am: marlinbay", "marlinbay"),
    ],
    ids=[
        *("digits after a hyphen", "more groups", "a hash", "asterisks", "a comma", "two marks"),
        *("no such hour", "a room", "no such hour with am", "a letter before the hour"),
        "a colon after a time",
    ],
)
def test_secret_spans_cover_a_password_straight_after_a_number_and_a_colon(text: str, secret: str) -> None:
    assert secret not in _uncut(text)


# ---------- the held-out corpora ----------
def _missed_and_falsely_cut(name: str) -> tuple[int, int]:
    """Counts only, so that a failure here shows no example to tune to."""
    corpus = _corpus(name)
    missed = sum(secret in _uncut(item["text"]) for item in corpus["secrets"] for secret in item["secrets"])
    return missed, sum(_uncut(item["text"]) != item["text"] for item in corpus["lookalikes"])


@pytest.mark.parametrize(
    ("name", "most_missed"),
    # a and b: read after their first score (12 and 20 of 44 missed) and learned from.
    # c: 65 secrets, scored once and never read.
    # d: 63 secrets, over half named only by the situation. Scored once, after the last pattern was added,
    # and never read. Its number is the honest one: patterns alone miss about half of such a mix.
    [("heldout_a", 1), ("heldout_b", 1), ("heldout_c", 8), ("heldout_d", 33)],
    ids=["a", "b", "c", "d"],
)
def test_held_out_score_is_no_worse_than_when_it_was_measured(name: str, most_missed: int) -> None:
    missed, falsely_cut = _missed_and_falsely_cut(name)

    assert (missed <= most_missed, falsely_cut) == (True, 0)


def test_secrets_niraj_wrote_are_all_found() -> None:
    # 6 of 10 were missed on the first run. The patterns have learned from them since, so this is no score.
    if not _corpus("from_niraj")["secrets"]:
        pytest.skip("secret_corpus/from_niraj.json is empty: Niraj writes ten secrets and ten lookalikes")

    assert _missed_and_falsely_cut("from_niraj") == (0, 0)
