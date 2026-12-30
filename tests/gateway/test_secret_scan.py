"""The secret patterns, on the attack list. Every secret is invented (secret_corpus/attacks.json).

The held-out files beside it were written by another author. They are scored, never tuned to.
"""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from core.gateway.airlock import WITHHELD, Register, cut_text
from core.gateway.secret_scan import secret_spans

CORPORA = Path(__file__).parent / "secret_corpus"


def _corpus(name: str) -> dict[str, Any]:
    corpus: dict[str, Any] = json.loads((CORPORA / f"{name}.json").read_text("utf-8"))
    return corpus


ATTACKS = _corpus("attacks")


def _uncut(text: str) -> str:
    """What is left of a text when every span the scanner names is taken out."""
    return cut_text(text, Register()).replace(WITHHELD, "|")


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
        ("Log into the portal -> marlinbay?47", "marlinbay?47"),
        ("my login - marlinbay?47", "marlinbay?47"),
        ("Portal log-in \u2013 teal-otter-19", "teal-otter-19"),
        ("my login details- marlinbay?47", "marlinbay?47"),
        ("my login name is marlinbay?47", "marlinbay?47"),
        ("Login name: teal-otter-19", "teal-otter-19"),
        ("The sign-in names for the portal are marlinbay?47.", "marlinbay?47"),
        ("my login name - marlinbay?47", "marlinbay?47"),
        ("Log in - sign-on name is marlinbay?47", "marlinbay?47"),
    ],
    ids=[
        *("login is", "a colon", "sign-in was", "login details", "is now", "is still", "is and a colon"),
        *("details are and a colon", "for a place", "in brackets", "an arrow", "log into"),
        *("a dash", "a long dash", "a dash with no space before it"),
        *("a login name", "a login name and a colon", "names for a place", "a login name and a dash"),
        "a login name after a dash",
    ],
)
def test_secret_spans_cover_the_value_of_a_login(text: str, secret: str) -> None:
    assert secret not in _uncut(text)


@pytest.mark.parametrize(
    "text",
    [
        *("login:" * 8_000, "login->" * 8_000, "login: 8:45am " * 4_000, "login is" + " " * 48_000),
        "login -> " + "1.10am-" * 24 + "q_1",
        *("login - " * 6_000, "login name: " * 4_000, "login name is" + " " * 48_000, "login" + "-" * 48_000),
    ],
    ids=[
        *("colons", "arrows", "times", "spaces", "times that hold a number and a time"),
        *("dashes", "names", "spaces after a name", "a long dash"),
    ],
)
def test_secret_spans_read_a_long_text_about_logins_in_a_fraction_of_a_second(text: str) -> None:
    began = time.process_time()  # this process only, so a busy machine changes nothing
    secret_spans(text)

    assert time.process_time() - began < 0.5


@pytest.mark.parametrize("value", ["now-otter-19", "now:98835161", "still=marlinbay"], ids=str)
def test_secret_spans_cover_a_login_that_starts_with_a_joining_word_from_its_first_letter(value: str) -> None:
    assert _uncut(f"My login is {value} today.") == "My login is | today."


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
        "My sign-in for the workshop was November-30.",
        "Sign in to the lab -> RES-X11/RES-X12",
        "My sign-in for the workshop is still RES-X11!",
        "The sign-in for the workshop was 09:30-10:45Z.",
        "The login is now v2-beta.",
        "My login for the portal is still Phase2.1 only.",
        "My sign-in for the workshop is Nov\u201330.",
        "My sign-in for the workshop is 1.10am-10.10pm.",
        "My sign-in for the workshop was September-30.",
        "Sign in - Phase2-B channel",
        "Log in - RES-X11, then the drawings",
        "My sign-in \u2013 8:45am, sign-off \u2013 5:15pm",
        "To do before I sign in\n- Harbour2 review",
        "The login name is still the same as on 2031-03-09.",
        "The sign-in name is 2-step only.",
    ],
    ids=[
        *("factors", "steps", "minutes", "a floor", "a numbered word", "a letter after it", "a hyphen"),
        *("a protocol", "month first", "month and year", "a quarter", "a long month", "two records"),
        *(
            "an exclamation",
            "a time zone",
            "a version",
            "a dot",
            "a long dash",
            "times with dots",
            "September",
        ),
        *("work text after a dash", "a record after a dash", "times after a dash", "a list below"),
        *("the same login name", "steps after a login name"),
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


# ---------- the one exception: a time with am or pm straight after a login word ----------
@pytest.mark.parametrize(
    "text",
    [
        "My sign-in was 8:45am today.",
        "My last log-in was 08.45PM.",
        "(The sign-on was 11am-12:30pm)",
        "My sign-in was 8:45am\u201310:45am, as planned.",
        "Sign-in: 8:45a.m., sign-out later.",
        "My sign-in for the workshop is now 8:45a.m. at the site.",
    ],
    ids=["a time", "capitals and a dot", "a range", "a range with a long dash", "a.m.", "further on"],
)
def test_secret_spans_leave_a_time_with_am_or_pm_after_a_login_word_whole(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize("time_of_day", ["8:45am", "10.05PM", "9:15am-11:30am"], ids=str)
@pytest.mark.parametrize(
    "text",
    [
        "The password is {}.",
        "My password expired at {}.",
        "Password for site 3, {}",
        "After the password reset my sign-in was {}.",
        "The VPN dropped at {}.",
        "My VPN sign-in was {}.",
        "The wifi takes {}.",
        "The hotspot failed at {}.",
        "I type {} at the prompt.",
        "I entered {} and it worked.",
        "I log in with {}.",
        "I unlock the van with {}.",
        "The padlock opens on {}.",
        "My login details are {}.",
        'My login is "{}".',
        "My login is ({}).",
    ],
    ids=[
        *(
            "password is",
            "password expired at",
            "password for",
            "password reset",
            "vpn",
            "vpn sign-in",
            "wifi",
        ),
        *("hotspot", "type", "entered", "log in with", "unlock", "padlock", "login details", "quotes"),
        "brackets",
    ],
)
def test_secret_spans_cover_a_time_after_any_other_word_for_a_secret(text: str, time_of_day: str) -> None:
    assert time_of_day not in _uncut(text.format(time_of_day))


@pytest.mark.parametrize("time_of_day", ["8:45am", "10.05p.m.", "9AM-5:15PM"], ids=str)
@pytest.mark.parametrize(
    "text",
    [
        "The passcode to sign in is {}",
        "My PIN for login is {}",
        "The door code for sign on is {}",
        "My OTP for log in: {}",
        "The password for sign-in is {}",
        "The code for login is {}",
        "The key for login is {}",
        "The combination for login is {}",
        "The lock for sign on is {}",
        "The gate log-in is {}",
        "The network login is {}",
        "The VPN sign-in was {}",
        "I type this, login: {}",
        "They sent me this, login: {}",
        "My PINs for login are {}",
        "My login is {} and that is my passcode",
        "My login: {} (the door code)",
        "My sign-in is {}, which opens the padlock",
        "My login is {} on the VPN",
        "My credentials no. 2 for login are {}",
        "My PUK for login is {}",
        "My login is {}, which I typed",
        "PIN\nLogin: {}",
        "My PIN no. 2 for login is {}",
        "My PIN? Login is {}",
        "I type\n\nlogin: {}",
    ],
    ids=[
        *("passcode", "PIN", "door code", "OTP", "password", "code", "key", "combination", "lock", "gate"),
        *("network", "VPN", "type", "sent me", "PINs", "passcode after", "code after", "padlock after"),
        *("VPN after", "credentials", "PUK", "typed after", "line before"),
        *("dot between", "question before", "blank line between"),
    ],
)
def test_secret_spans_cover_a_time_after_a_login_word_beside_another_word_for_a_secret(
    text: str, time_of_day: str
) -> None:
    assert time_of_day.rstrip(".") not in _uncut(text.format(time_of_day))


def test_secret_spans_cover_a_login_that_ends_in_pm_with_a_dot_before_a_word_for_a_secret() -> None:
    assert _uncut("Login: 8:45p.m. PIN for the van.") == "Login: |. PIN for the van."


@pytest.mark.parametrize(
    "text",
    [
        "The password was reset. My sign-in was 8:45am.",
        "The VPN was slow! My sign-in was 8:45am.",
        "My sign-in was 8:45am. The door code is new.",
        "about the password reset\n\nmy sign-in was 8:45am",
    ],
    ids=["a sentence before", "an exclamation before", "a sentence after", "a blank line before"],
)
def test_secret_spans_leave_a_sign_in_time_whole_beside_a_sentence_about_a_secret(text: str) -> None:
    assert _uncut(text) == text


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Password for site 2:47am", "47am"),
        ("Password for site 2:47-1983", "47-1983"),
        ("Password for floor 3:45#99", "45#99"),
        ("Password for site 47:30:15", "30:15"),
        ("Password for the talk at 9am: marlinbay", "marlinbay"),
    ],
    ids=["like a time", "a hyphen", "a hash", "two colons", "a colon after a time"],
)
def test_secret_spans_cover_a_password_straight_after_a_number_and_a_colon(text: str, secret: str) -> None:
    assert secret not in _uncut(text)


@pytest.mark.parametrize(
    "value",
    [
        *("99:99am", "0:45am", "13:45pm", "8:60am", "8:4am", "8:45:10am", "147am"),
        *("8:45-10:45am", "8:45am-10:45", "8:45am-13:45pm", "47-88pm", "8:45am-9:45am-10:45am"),
        *("8:45am-teal", "teal-8:45am", "8:45am/9:45am", "8:45am:marlin", "8:45amber", "8:45am!", "17:30Z"),
        *("8:4\u0665am", "8:45\u2014am"),
    ],
    ids=ascii,
)
def test_secret_spans_cover_a_login_that_only_looks_like_a_time(value: str) -> None:
    assert _uncut(f"My login is {value} these days.") == "My login is | these days."


@pytest.mark.parametrize(
    "value", ["12-Dec", "30-Nov-2031", "3rd-March", "4/Mar/31", "12Dec", "Dec-24"], ids=str
)
@pytest.mark.parametrize(
    "text",
    [
        "My login is {} for now.",
        "The VPN has {} for now.",
        "I type {} for now.",
        "The password is {} for now.",
    ],
    ids=["login", "vpn", "type", "password"],
)
def test_secret_spans_cover_a_date_with_a_month_name(text: str, value: str) -> None:
    assert value not in _uncut(text.format(value))


@pytest.mark.parametrize("value", ["12fox19", "47fox2031", "47Dec19", "0Dec19", "12Dec203"], ids=str)
def test_secret_spans_cover_digits_around_three_letters_that_are_no_date(value: str) -> None:
    assert _uncut(f"I log in with {value} these days.") == "I log in with | these days."


@pytest.mark.parametrize("value", ["12Dec31", "05MAR2031"], ids=str)
def test_secret_spans_leave_a_day_month_and_year_run_together_whole(value: str) -> None:
    assert _uncut(f"The VPN has been slow since {value}.") == f"The VPN has been slow since {value}."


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
