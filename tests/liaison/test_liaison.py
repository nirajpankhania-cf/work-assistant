"""The Employee Liaison: one question or one draft at a time, journal first, inside its budgets."""

import ast
import logging
import traceback
from collections.abc import Callable, Mapping
from pathlib import Path
from string import Formatter
from typing import Literal, get_args

import pytest

from core.agents.liaison import (
    CONFIRMATION_BUDGET,
    QUESTION_BUDGET,
    QUESTIONS,
    BudgetReached,
    Closed,
    Liaison,
    NotSealed,
    NotShown,
    SecondDraftRefused,
)
from core.contracts import (
    About,
    Confirmation,
    Declined,
    Draft,
    HashMismatch,
    QuestionNeed,
    TimesheetDraft,
    TimesheetExtras,
)
from core.gateway.airlock import Register
from core.guards.preflight import Refused, seal
from core.journal import Journal, JournalRefused
from core.ports.employee_channel import Confirmed, DeclineReply, EmployeeChannel
from core.ports.service import ServiceFailure
from core.records import Answer
from tests.guards.service import ROOT, runtime
from tests.liaison.stand_in import SHORTEST_QUESTION, StandInChannel
from tests.liaison.world import (
    ABOUT,
    ANSWER,
    DECLINE_MAP,
    DRAFT,
    ENTRIES,
    MONDAY,
    NEED,
    PRIVATE,
    TASK,
    WRONG_CODE,
    WRONG_HOURS,
    changed,
    sealed,
)

# Stands for an employee's own words. It may reach no file, no error and no result.
MARKER = "MARKER-4c1e-the-employees-own-words"
OTHER_HASH = "b" * 64
FailureKind = Literal["not_found", "unavailable", "timeout", "refused", "bad_shape"]
REASONS = get_args(QuestionNeed.model_fields["reason"].annotation)


def _unknown(sealed_id: str) -> Declined:
    return Declined(sealed_id=sealed_id, reading="unknown")


def _results(value: ast.expr | None) -> list[str]:
    """The strings an expression can come to: itself, or either side of `a if test else b`."""
    if isinstance(value, ast.IfExp):
        return _results(value.body) + _results(value.orelse)
    return [value.value] if isinstance(value, ast.Constant) and isinstance(value.value, str) else []


def _fixed_decline_comments() -> list[str]:
    """Read from the mock's source: every string decline_reason() can return, and every literal comment."""
    found: set[str] = set()
    for node in ast.walk(ast.parse((ROOT / "tools" / "runtime.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef) and node.name == "decline_reason":
            returns = [part.value for part in ast.walk(node) if isinstance(part, ast.Return)]
            found |= {text for value in returns for text in _results(value)}
        if isinstance(node, ast.Dict):
            pairs = zip(node.keys, node.values, strict=True)
            comments = [value for key, value in pairs if _results(key) == ["comment"]]
            found |= {text for value in comments for text in _results(value)}
    return sorted(found)


FIXED_COMMENTS = _fixed_decline_comments()


def _liaison(journal: Journal, channel: EmployeeChannel) -> Liaison:
    return Liaison(TASK, journal.for_liaison(), channel, decline_map=DECLINE_MAP)


Words = Callable[[QuestionNeed], Mapping[str, str]]
IN_WORDS = {"day": "Monday 3 March", "event_id": ""}


def _said(words: Words, journal: Journal, need: QuestionNeed = NEED, private: str = "") -> object:
    """What the employee is asked, or else the result."""
    channel, register = StandInChannel(), Register()
    if private:
        register.add(private)
    liaison = Liaison(TASK, journal.for_liaison(), channel, DECLINE_MAP, register, words)
    result = liaison.ask(need)
    return channel.asked[0][1] if channel.asked else result


def _answered(journal: Journal, count: int) -> None:
    """Journal answers to `count` other questions of the task."""
    for number in range(count):
        journal.for_liaison().record_answer(TASK, About(type="event", id=f"EV-other-{number}"), ANSWER)


# ---------- ask ----------
def test_ask_returns_the_employees_answer(journal: Journal) -> None:
    channel = StandInChannel(answers={ABOUT.key: ANSWER})

    assert _liaison(journal, channel).ask(NEED) == ANSWER


def test_ask_journals_the_answer(journal: Journal) -> None:
    channel = StandInChannel(answers={ABOUT.key: ANSWER})

    _liaison(journal, channel).ask(NEED)

    assert journal.reader().answer_for(TASK, ABOUT) == ANSWER


def test_ask_again_for_the_same_need_makes_no_channel_call(journal: Journal) -> None:
    channel = StandInChannel(answers={ABOUT.key: ANSWER})
    _liaison(journal, channel).ask(NEED)

    again = _liaison(journal, channel).ask(NEED)  # a new Liaison, as after a restart

    assert (again, len(channel.asked)) == (ANSWER, 1)


def test_ask_with_the_budget_spent_returns_budget_reached_without_a_call(journal: Journal) -> None:
    channel = StandInChannel(answers={ABOUT.key: ANSWER})
    _answered(journal, QUESTION_BUDGET)

    result = _liaison(journal, channel).ask(NEED)

    assert (result, channel.asked) == (BudgetReached(budget="questions"), [])


def test_ask_for_the_last_question_of_the_budget_is_still_asked(journal: Journal) -> None:
    channel = StandInChannel(answers={ABOUT.key: ANSWER})
    _answered(journal, QUESTION_BUDGET - 1)

    assert _liaison(journal, channel).ask(NEED) == ANSWER


def test_ask_answered_before_the_budget_was_spent_is_still_returned(journal: Journal) -> None:
    channel = StandInChannel(answers={ABOUT.key: ANSWER})
    _liaison(journal, channel).ask(NEED)
    _answered(journal, QUESTION_BUDGET)

    assert _liaison(journal, channel).ask(NEED) == ANSWER


def test_ask_on_a_closed_channel_returns_closed_with_its_kind(journal: Journal) -> None:
    channel = StandInChannel(lost=frozenset({"ask"}))

    assert _liaison(journal, channel).ask(NEED) == Closed(kind="no_response")


def test_ask_on_a_closed_channel_journals_no_answer(journal: Journal) -> None:
    channel = StandInChannel(lost=frozenset({"ask"}))

    _liaison(journal, channel).ask(NEED)

    assert journal.reader().answer_count(TASK) == 0


# ---------- question templates ----------
def test_ask_sends_the_template_of_the_needs_reason_filled_from_its_vars(journal: Journal) -> None:
    channel = StandInChannel()

    _liaison(journal, channel).ask(NEED)

    question = (
        "Your notes do not cover the calendar entry on 2031-03-03 from 09:00 to 11:00 (EV-1). "
        "Did you work in that time? If so, on what and for how long?"
    )
    assert channel.asked == [(ABOUT, question)]


def test_ask_says_the_slots_in_the_words_it_is_given_with_no_id(journal: Journal) -> None:
    assert _said(lambda _need: IN_WORDS, journal) == (
        "Your notes do not cover the calendar entry on Monday 3 March from 09:00 to 11:00. "
        "Did you work in that time? If so, on what and for how long?"
    )


def test_questions_has_one_template_for_every_reason() -> None:
    assert set(QUESTIONS) == set(REASONS)


@pytest.mark.parametrize("reason", REASONS, ids=REASONS)
def test_question_filled_with_ids_is_long_enough_for_the_service(reason: str) -> None:
    names = [name for _, name, _, _ in Formatter().parse(QUESTIONS.get(reason, "")) if name]

    question = QUESTIONS.get(reason, "").format(**dict.fromkeys(names, "X"))

    assert len(question.strip()) >= SHORTEST_QUESTION


def test_ask_for_a_need_without_a_template_var_spends_no_call(journal: Journal) -> None:
    channel = StandInChannel()
    need = QuestionNeed(about=ABOUT, reason="uncovered_event", field="unallocated_time")

    with pytest.raises(KeyError):
        _liaison(journal, channel).ask(need)

    assert channel.asked == []


# ---------- confirm: the employee agrees ----------
def test_confirm_of_an_agreed_draft_returns_its_confirmation(journal: Journal) -> None:
    draft = sealed(journal)

    result = _liaison(journal, StandInChannel(agreed=DRAFT)).confirm(draft)

    assert result == Confirmation(
        sealed_id=draft.sealed_id, confirmation_id="CNF-00001", service_hash=draft.material_hash
    )


def test_confirm_shows_exactly_the_sealed_material(journal: Journal) -> None:
    channel = StandInChannel(agreed=DRAFT)
    draft = sealed(journal)

    _liaison(journal, channel).confirm(draft)

    assert channel.shown == [draft.material]


def test_confirm_journals_the_confirmation(journal: Journal) -> None:
    draft = sealed(journal)

    _liaison(journal, StandInChannel(agreed=DRAFT)).confirm(draft)

    assert journal.reader().confirmation_for(draft.sealed_id) == Confirmation(
        sealed_id=draft.sealed_id, confirmation_id="CNF-00001", service_hash=draft.material_hash
    )


def test_confirm_again_for_the_same_sealed_draft_makes_no_channel_call(journal: Journal) -> None:
    channel = StandInChannel(agreed=DRAFT)
    draft = sealed(journal)
    first = _liaison(journal, channel).confirm(draft)

    again = _liaison(journal, channel).confirm(draft)  # a new Liaison, as after a restart

    assert (again, len(channel.shown)) == (first, 1)


# ---------- confirm: the employee declines ----------
def test_confirm_declined_with_a_mapped_comment_returns_the_maps_reading(journal: Journal) -> None:
    draft = sealed(journal)

    result = _liaison(journal, StandInChannel(comment=WRONG_CODE)).confirm(draft)

    assert result == Declined(sealed_id=draft.sealed_id, reading="field_wrong", fields=("charge_code",))


def test_confirm_declined_with_a_comment_off_the_map_returns_unknown(journal: Journal) -> None:
    draft = sealed(journal)

    result = _liaison(journal, StandInChannel(comment="Not now, thanks")).confirm(draft)

    assert result == Declined(sealed_id=draft.sealed_id, reading="unknown")


def test_confirm_journals_the_decline(journal: Journal) -> None:
    draft = sealed(journal)

    _liaison(journal, StandInChannel(comment=WRONG_CODE)).confirm(draft)

    assert journal.reader().decline_for(draft.sealed_id) == Declined(
        sealed_id=draft.sealed_id, reading="field_wrong", fields=("charge_code",)
    )


def test_confirm_again_for_a_declined_draft_makes_no_channel_call(journal: Journal) -> None:
    channel = StandInChannel(comment=WRONG_CODE)
    draft = sealed(journal)
    first = _liaison(journal, channel).confirm(draft)

    again = _liaison(journal, channel).confirm(draft)

    assert (again, len(channel.shown)) == (first, 1)


# ---------- confirm: the service confirms another hash (D-33) ----------
def test_confirm_of_another_hash_returns_a_hash_mismatch(journal: Journal) -> None:
    draft = sealed(journal)

    result = _liaison(journal, StandInChannel(agreed=DRAFT, confirms_hash=OTHER_HASH)).confirm(draft)

    assert result == HashMismatch(
        sealed_id=draft.sealed_id,
        confirmation_id="CNF-00001",
        sealed_hash=draft.material_hash,
        service_hash=OTHER_HASH,
    )


def test_confirm_of_another_hash_journals_the_mismatch_and_no_confirmation(journal: Journal) -> None:
    draft = sealed(journal)

    result = _liaison(journal, StandInChannel(agreed=DRAFT, confirms_hash=OTHER_HASH)).confirm(draft)

    reader = journal.reader()
    assert (reader.hash_mismatches(TASK), reader.confirmation_for(draft.sealed_id)) == ((result,), None)


def test_confirm_again_after_a_mismatch_makes_no_channel_call(journal: Journal) -> None:
    channel = StandInChannel(agreed=DRAFT, confirms_hash=OTHER_HASH)
    draft = sealed(journal)
    first = _liaison(journal, channel).confirm(draft)

    again = _liaison(journal, channel).confirm(draft)

    assert (again, len(channel.shown)) == (first, 1)


def test_confirm_of_a_later_draft_after_a_mismatch_returns_the_mismatch_without_a_call(
    journal: Journal,
) -> None:
    first = _liaison(journal, StandInChannel(agreed=DRAFT, confirms_hash=OTHER_HASH)).confirm(sealed(journal))
    channel = StandInChannel(agreed=DRAFT)

    result = _liaison(journal, channel).confirm(sealed(journal, changed(charge_code="C-2")))

    assert (result, channel.shown) == (first, [])


# ---------- confirm: a closed channel ----------
def test_confirm_on_a_closed_channel_returns_closed_with_its_kind(journal: Journal) -> None:
    channel = StandInChannel(agreed=DRAFT, lost=frozenset({"confirm"}))

    assert _liaison(journal, channel).confirm(sealed(journal)) == Closed(kind="no_response")


class _RefusesTheDraft:
    """A channel that refuses to show a draft, as the gateway does before the network when it has not made
    the reads the draft needs (D-39). After `times` refusals it shows the draft to the stand-in."""

    def __init__(self, times: int, kind: FailureKind = "refused") -> None:
        self.left, self.kind, self.employee = times, kind, StandInChannel(agreed=DRAFT)

    def ask(self, about: About, question: str) -> Answer:
        raise AssertionError("no question is asked here")

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        if self.left:
            self.left -= 1
            raise ServiceFailure(self.kind)
        return self.employee.confirm(draft)


def test_confirm_on_a_channel_that_refuses_the_draft_for_its_reads_returns_not_shown(
    journal: Journal,
) -> None:
    draft = sealed(journal)

    result = _liaison(journal, _RefusesTheDraft(times=1)).confirm(draft)

    assert result == NotShown(sealed_id=draft.sealed_id)


def test_confirm_refused_for_its_reads_more_often_than_the_budget_is_still_shown_once_they_are_made(
    journal: Journal,
) -> None:
    # A refusal journals nothing and spends no attempt, so it does not count toward the budget.
    draft = sealed(journal)
    channel = _RefusesTheDraft(times=CONFIRMATION_BUDGET + 1)
    refusals = [_liaison(journal, channel).confirm(draft) for _ in range(CONFIRMATION_BUDGET + 1)]

    result = _liaison(journal, channel).confirm(draft)

    assert (isinstance(result, Confirmation), set(refusals), len(channel.employee.shown)) == (
        True,
        {NotShown(sealed_id=draft.sealed_id)},
        1,
    )


@pytest.mark.parametrize("kind", ["not_found", "unavailable", "timeout", "bad_shape"], ids=str)
def test_confirm_on_a_channel_that_fails_another_way_is_not_reported_as_not_shown(
    journal: Journal, kind: FailureKind
) -> None:
    # Only a refusal proves the employee saw nothing. Any other failure may follow a counted attempt.
    with pytest.raises(ServiceFailure):
        _liaison(journal, _RefusesTheDraft(times=1, kind=kind)).confirm(sealed(journal))


def test_confirm_of_a_draft_the_journal_does_not_hold_is_refused_without_a_call(journal: Journal) -> None:
    channel = StandInChannel(agreed=DRAFT)
    tampered = sealed(journal).model_copy(update={"material": changed(estimate_usd=9000)})

    with pytest.raises(NotSealed):
        _liaison(journal, channel).confirm(tampered)

    assert channel.shown == []


# ---------- confirm: the second draft ----------
def test_confirm_of_a_second_draft_that_changed_the_named_field_shows_it(journal: Journal) -> None:
    channel = StandInChannel(agreed=changed(charge_code="C-2"), comment=WRONG_CODE)
    _liaison(journal, channel).confirm(sealed(journal))
    second = sealed(journal, changed(charge_code="C-2"))

    result = _liaison(journal, channel).confirm(second)

    assert isinstance(result, Confirmation)
    assert channel.shown == [DRAFT, second.material]


def test_confirm_of_a_second_draft_that_changed_only_another_field_is_refused_without_a_call(
    journal: Journal,
) -> None:
    channel = StandInChannel(comment=WRONG_CODE)
    _liaison(journal, channel).confirm(sealed(journal))
    second = sealed(journal, changed(estimate_usd=650))

    result = _liaison(journal, channel).confirm(second)

    assert result == SecondDraftRefused(sealed_id=second.sealed_id, reason="named_field_unchanged")
    assert channel.shown == [DRAFT]


def test_confirm_of_a_second_draft_with_the_same_entries_in_another_order_is_refused(
    journal: Journal,
) -> None:
    # The service sorts the entries before it hashes, so to the employee this is the same draft.
    channel = StandInChannel(comment=WRONG_HOURS)
    first = TimesheetDraft(employee_id="E-1", week_start=MONDAY, entries=ENTRIES)
    reordered = TimesheetDraft(employee_id="E-1", week_start=MONDAY, entries=ENTRIES[::-1])
    _liaison(journal, channel).confirm(seal(journal.for_drafts(), TASK, first, TimesheetExtras()))
    second = seal(journal.for_drafts(), TASK, reordered, TimesheetExtras())

    result = _liaison(journal, channel).confirm(second)

    assert result == SecondDraftRefused(sealed_id=second.sealed_id, reason="named_field_unchanged")


def test_confirm_of_a_second_draft_after_a_decline_that_named_no_field_is_refused(journal: Journal) -> None:
    channel = StandInChannel(comment="Not now, thanks")
    _liaison(journal, channel).confirm(sealed(journal))
    second = sealed(journal, changed(charge_code="C-2"))

    result = _liaison(journal, channel).confirm(second)

    assert result == SecondDraftRefused(sealed_id=second.sealed_id, reason="no_field_named")
    assert channel.shown == [DRAFT]


def test_confirm_of_a_second_draft_after_a_confirmation_is_refused(journal: Journal) -> None:
    channel = StandInChannel(agreed=DRAFT)
    _liaison(journal, channel).confirm(sealed(journal))
    second = sealed(journal, changed(charge_code="C-2"))

    result = _liaison(journal, channel).confirm(second)

    assert result == SecondDraftRefused(sealed_id=second.sealed_id, reason="first_not_declined")
    assert channel.shown == [DRAFT]


def test_confirm_of_a_draft_sealed_after_one_that_was_never_shown_shows_it(journal: Journal) -> None:
    # A restart seals the draft again. The first row has no outcome, so nothing was spent on it.
    channel = StandInChannel(agreed=DRAFT)
    sealed(journal)

    result = _liaison(journal, channel).confirm(sealed(journal))

    assert isinstance(result, Confirmation)


# ---------- confirm: the budget ----------
def test_confirm_of_a_third_draft_returns_budget_reached_without_a_call(journal: Journal) -> None:
    channel = StandInChannel(comment=WRONG_CODE)
    _liaison(journal, channel).confirm(sealed(journal))
    _liaison(journal, channel).confirm(sealed(journal, changed(charge_code="C-2")))

    result = _liaison(journal, channel).confirm(sealed(journal, changed(charge_code="C-3")))

    assert result == BudgetReached(budget="confirmations")
    assert len(channel.shown) == CONFIRMATION_BUDGET


# ---------- the service's caps and fixed comments, read from tools/runtime.py ----------
def test_question_budget_is_strictly_below_the_services_cap() -> None:
    assert QUESTION_BUDGET < runtime.MAX_QUESTIONS


def test_confirmation_budget_is_strictly_below_the_services_cap() -> None:
    assert CONFIRMATION_BUDGET < runtime.MAX_CONFIRMATIONS


def test_fixed_decline_comments_read_from_the_mock_are_the_sixteen_it_has() -> None:
    # Guards the reader above: if the mock gains or loses a comment, look at the decline maps again.
    assert (len(FIXED_COMMENTS), PRIVATE in FIXED_COMMENTS, WRONG_CODE in FIXED_COMMENTS) == (16, True, True)


@pytest.mark.parametrize("comment", FIXED_COMMENTS, ids=FIXED_COMMENTS)
def test_confirm_declined_with_any_fixed_comment_of_the_mock_is_read_by_the_map_or_as_unknown(
    journal: Journal, comment: str
) -> None:
    draft = sealed(journal)

    result = _liaison(journal, StandInChannel(comment=comment)).confirm(draft)

    assert result == DECLINE_MAP.get(comment, _unknown)(draft.sealed_id)


# ---------- canary: the employee's comment goes nowhere ----------
def test_confirm_declined_keeps_the_comment_out_of_the_state_folder_the_result_and_the_log(
    journal: Journal, state_folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    result = _liaison(journal, StandInChannel(comment=MARKER)).confirm(sealed(journal))

    journal.close()
    kept = b"".join(file.read_bytes() for file in state_folder.iterdir())
    assert MARKER.encode() not in kept
    assert MARKER not in repr(result) + result.model_dump_json() + caplog.text


def test_confirm_declined_keeps_the_comment_out_of_the_error_when_the_journal_refuses_the_row(
    journal: Journal,
) -> None:
    # The map reads the comment as a decline of a draft the journal does not hold, so the row is refused.
    decline_map = {MARKER: lambda _: Declined(sealed_id="no-such-draft", reading="not_ready")}
    liaison = Liaison(TASK, journal.for_liaison(), StandInChannel(comment=MARKER), decline_map)

    with pytest.raises(JournalRefused) as refused:
        liaison.confirm(sealed(journal))

    assert MARKER not in "".join(traceback.format_exception(refused.value)) + repr(refused.value)


# ---------- the egress scan ----------
def _asked_about(project: str, journal: Journal, channel: StandInChannel) -> object:
    register = Register()
    register.add("Quillfern Lattice")
    need = NEED.model_copy(update={"reason": "charge_code", "template_vars": (("projects", project),)})
    return Liaison(TASK, journal.for_liaison(), channel, DECLINE_MAP, register).ask(need)


def test_ask_question_with_a_private_string_never_reaches_the_channel(journal: Journal) -> None:
    channel = StandInChannel()

    result = _asked_about("Harbour Survey, Quillfern Lattice", journal, channel)

    assert (result, channel.asked) == (Refused(check="scan", field=None), [])


def _used_before() -> QuestionNeed:
    slots = (("resource_id", "RES-1"),)
    return NEED.model_copy(update={"reason": "history_unknown", "template_vars": slots})


def test_ask_whose_question_makes_a_private_title_around_a_name_asks_with_the_id(journal: Journal) -> None:
    asked = _said(
        lambda _need: {"resource_id": "Orion"}, journal, _used_before(), private="used Orion before"
    )

    assert asked == (
        "Have you used RES-1 before? "
        "Please say if it worked before, if you never had access, or if you have not tried."
    )


def test_ask_whose_question_makes_a_private_title_across_two_slots_asks_with_the_ids(
    journal: Journal,
) -> None:
    hold = NEED.model_copy(update={"reason": "hold"})

    asked = _said(lambda _need: IN_WORDS, journal, hold, private="3 March from 09:00")

    assert asked == (
        "Your calendar has a hold on 2031-03-03 from 09:00 to 11:00 (EV-1). "
        "Did you work in that time? If so, on what and for how long?"
    )


def test_ask_with_a_secret_in_a_slot_that_has_no_words_is_refused(journal: Journal) -> None:
    # Alone it reads as a secret. In the middle of a question it does not.
    slots = {**dict(NEED.template_vars), "start": "Tulip is my password"}
    need = NEED.model_copy(update={"template_vars": tuple(slots.items())})

    assert _said(lambda _need: IN_WORDS, journal, need) == Refused(check="scan", field=None)


def test_ask_whose_question_with_ids_makes_a_private_title_is_still_asked(journal: Journal) -> None:
    asked = _said(lambda _need: {}, journal, _used_before(), private="Have you used")

    assert str(asked).startswith("Have you used RES-1 before?")


def test_ask_with_a_private_word_in_a_slot_asks_with_the_ids(journal: Journal) -> None:
    asked = _said(lambda _need: IN_WORDS, journal, private="Monday 3 March")

    assert asked == (
        "Your notes do not cover the calendar entry on 2031-03-03 from 09:00 to 11:00 (EV-1). "
        "Did you work in that time? If so, on what and for how long?"
    )


@pytest.mark.parametrize(
    "name",
    ["password=Zephyr48quartz", "Tulip is my password"],
    ids=["in one word", "read as a secret only alone"],
)
def test_ask_with_a_secret_in_the_name_of_a_resource_asks_with_its_id(journal: Journal, name: str) -> None:
    # A slot named after an ID is not read for secrets. A name that fills it is.
    need = NEED.model_copy(update={"reason": "history_unknown", "template_vars": (("resource_id", "RES-L"),)})

    asked = str(_said(lambda _need: {"resource_id": name}, journal, need))

    assert asked.startswith("Have you used RES-L before?")


def test_ask_question_with_nothing_private_is_asked(journal: Journal) -> None:
    channel = StandInChannel()

    _asked_about("Harbour Survey, Pier Works", journal, channel)

    assert len(channel.asked) == 1
