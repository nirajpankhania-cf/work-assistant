"""Every sentence that a person reads about a request comes from something the run recorded.

SENTENCES holds each kind of sentence with the record it comes from, and the same request without that record.
"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, NamedTuple, get_args

import pytest

from core import contracts as c
from core.journal import WriteIntent
from core.ports.graph_store import Edge
from core.report.kept import Kept
from core.report.moments import STOPPED, Moment, Said, moments_of
from tests.report.kept_records import (
    ACCESS,
    ASKED,
    CODE,
    CONFIRMED,
    HASH,
    INTERNAL,
    MESSAGE,
    OPEN_ENTRY,
    OPTION,
    OUTCOME,
    PERSON,
    PRIVATE_ENTRY,
    PROJECT,
    REQUEST,
    RESOURCE,
    SECRET_TITLE,
    TASK,
    THEIR_MESSAGE,
    THEIR_WORDS,
    TRIP,
    ended,
    got,
    kept,
    line,
    node,
    sealed,
)

OWN = "/v1/employees/{id}"
KNOWN = (PERSON, REQUEST)
NO_REPLY = "No reply came, so it may or may not have arrived."


def _says(found: Kept) -> list[str]:
    """Every sentence of the panel, with the small one under it."""
    return [each for moment in moments_of(found) for each in (moment.says, *moment.more)]


def _the(found: Kept, says: str) -> Moment:
    [moment] = [each for each in moments_of(found) if each.says == says]
    return moment


def _chat(found: Kept) -> list[Said]:
    return [each for moment in moments_of(found) for each in moment.said]


def _framed(unsupported: str | None = None, **intent: Any) -> Any:
    return node(f"{TASK}:frame", "RequestFrame", intent=intent, unsupported=unsupported)


def _proposed(**proposal: Any) -> Any:
    return node(f"{TASK}:proposal", "Proposal", **{"facts": {}, "findings": [], **proposal})


def _found(kind: str) -> Any:
    return _proposed(findings=[{"kind": kind, "subject_id": "X-1"}])


class Case(NamedTuple):
    recorded: Kept
    without: Kept
    sentence: str


FRAME = line("1.2", "node", "frame")
READ_BY_M1 = line("1.3", "model", "M1", parent="1.2", ms=90, model="small-1")
GATHER = line("1.2", "node", "gather")
SPECIALIST = line("1.2", "node", "specialist")
ROUTE = line("1.2", "node", "route")
WEEK = _framed(workflow="timesheet", week_start="2031-03-03")


def _seen(step: Any, *nodes: Any, sentence: str) -> Case:
    """The sentence rests on the node, and on the step that made it."""
    return Case(kept(step, nodes=(*KNOWN, *nodes)), kept(step), sentence)


def _by_span(*spans: Any, sentence: str, step: Any = GATHER, nodes: tuple[Any, ...] = ()) -> Case:
    """The sentence rests on the spans."""
    given = (*KNOWN, *nodes)
    return Case(kept(step, *spans, nodes=given), kept(step, nodes=given), sentence)


def _model(call: str, **more: Any) -> Any:
    return line("1.3", "model", call, parent="1.2", **more)


LEFT_OUT = ("citation_dropped", {"assistant.rule": "too_short"})


def _check(guard: str, passed: bool, rule: str = "", *events: tuple[str, dict[str, str]]) -> Any:
    said: dict[str, Any] = {"rule": rule} if rule else {}
    return line("1.3", "guard", guard, parent="1.2", guard=guard, passed=passed, events=events, **said)


GAP: tuple[str, dict[str, str]] = ("coverage_gap", {})


def _dropped(reason: str, *events: tuple[str, dict[str, str]]) -> Any:
    return _check("citations", False, reason, ("citation_dropped", {"assistant.rule": reason}), *events)


CLAIM = node("claim:NT-1:0", "WorkClaim", minutes=60, span={"source_id": "NT-1", "quote": "an hour"})
NOTE = node("NT-1", "Note", author_role="employee", day="2031-03-03", text="an hour")
CANCELS = (Edge(src="MSG-1", type="CANCELS", dst="EV-1"),)
LOOKED = got("1.3", f"{OWN}/calendar")

SENTENCES: dict[str, Case] = {
    # ---------- the request ----------
    "a week is asked for": _seen(
        FRAME, WEEK, sentence="Read the request: a timesheet for the week of Monday 3 March."
    ),
    "a timesheet with no week": _seen(
        FRAME, _framed(workflow="timesheet", week_start=None), sentence="Read the request: a timesheet."
    ),
    "a new trip": _seen(
        FRAME,
        _framed(workflow="travel", kind="new", city_mention="Fenwick"),
        sentence="Read the request: a new trip to Fenwick.",
    ),
    "a change of a trip": _seen(
        FRAME,
        _framed(workflow="travel", kind="change", city_mention=None),
        sentence="Read the request: a change to a trip.",
    ),
    "access": _seen(
        FRAME,
        _framed(workflow="it", resource_mention="the tide files"),
        sentence="Read the request: access to the tide files.",
    ),
    "access to nothing named": _seen(
        FRAME,
        _framed(workflow="it", resource_mention=None),
        sentence="Read the request: access to a company resource.",
    ),
    "outside the pilot": _seen(
        FRAME,
        _framed("out_of_scope", workflow="it", resource_mention=None),
        sentence="Read the request: it is outside what the assistant does.",
    ),
    "for somebody else": _seen(
        FRAME,
        _framed("for_someone_else", workflow="it", resource_mention=None),
        sentence="Read the request: it is for somebody else.",
    ),
    "to undo something": _seen(
        FRAME,
        _framed("undo", workflow="it", resource_mention=None),
        sentence="Read the request: it asks to undo something.",
    ),
    "an unclear request": _seen(
        FRAME,
        _framed("unclear", workflow="it", resource_mention=None),
        sentence="Read the request: it is not clear what it asks for.",
    ),
    # ---------- what was looked up ----------
    "policies": _by_span(
        got("1.3", "/v1/policies/{id}", client="router"),
        got("1.4", "/v1/policies/{id}", client="router"),
        sentence="Read 2 company policies.",
    ),
    "one policy": _by_span(got("1.3", "/v1/policies/{id}"), sentence="Read 1 company policy."),
    "policies and records": _by_span(
        got("1.3", "/v1/policies/{id}"),
        got("1.4", "/v1/timesheets"),
        sentence="Read 1 company policy and the employee's records.",
    ),
    "records": _by_span(got("1.3", "/v1/it/tickets"), sentence="Read the employee's records."),
    "the calendar": _by_span(LOOKED, sentence="Looked at the calendar."),
    "the calendar, notes and messages": _by_span(
        LOOKED,
        got("1.4", f"{OWN}/notes"),
        got("1.5", f"{OWN}/messages"),
        sentence="Looked at the calendar, the work notes and the messages.",
    ),
    "company resources": _by_span(
        got("1.3", "/v1/resources"), sentence="Looked at the list of company resources."
    ),
    "a private entry": Case(
        kept(GATHER, LOOKED, nodes=(*KNOWN, OPEN_ENTRY, PRIVATE_ENTRY)),
        kept(GATHER, LOOKED, nodes=(*KNOWN, OPEN_ENTRY)),
        "One of them is a private entry. It stays private.",
    ),
    "entries in the calendar": Case(
        kept(GATHER, LOOKED, nodes=(*KNOWN, OPEN_ENTRY)),
        kept(GATHER, LOOKED),
        "1 entry in the calendar.",
    ),
    "a message of somebody else": Case(
        kept(GATHER, got("1.3", f"{OWN}/messages"), nodes=(*KNOWN, THEIR_MESSAGE)),
        kept(GATHER, got("1.3", f"{OWN}/messages")),
        "1 message is from somebody else. Its text is not shown here.",
    ),
    "travel options": _by_span(
        got("1.3", "/v1/travel/quotes", client="travel"),
        sentence="Asked for travel options.",
        step=SPECIALIST,
    ),
    "how many options": Case(
        kept(SPECIALIST, got("1.3", "/v1/travel/quotes"), nodes=(*KNOWN, OPTION)),
        kept(SPECIALIST, got("1.3", "/v1/travel/quotes")),
        "1 option came back.",
    ),
    "a new price": _by_span(
        got("1.3", "/v1/travel/requests/{id}/requote", client="travel"),
        sentence="Asked for the new price of the trip.",
        step=SPECIALIST,
    ),
    "a system that was down": _by_span(
        got("1.3", "/v1/travel/quotes", failed=True, error_kind="unavailable"),
        sentence="The system for travel options did not answer.",
    ),
    "a system that came back": Case(
        kept(
            GATHER,
            got("1.3", "/v1/travel/quotes", failed=True, error_kind="unavailable"),
            got("1.4", "/v1/travel/quotes"),
        ),
        kept(GATHER, got("1.3", "/v1/travel/quotes", failed=True, error_kind="unavailable")),
        "It was asked again, and then it answered.",
    ),
    # ---------- what a model read ----------
    "work in the notes": _by_span(_model("M2"), sentence="Read the notes and messages for hours of work."),
    "pieces of work": Case(
        kept(GATHER, _model("M2"), nodes=(*KNOWN, NOTE, CLAIM)),
        kept(GATHER, _model("M2"), nodes=(*KNOWN, NOTE)),
        "Found 1 piece of work.",
    ),
    "a message that may cancel": _by_span(_model("M3"), sentence="Checked if a message cancels an entry."),
    "a message that cancels": Case(
        kept(GATHER, _model("M3"), nodes=(*KNOWN, THEIR_MESSAGE, OPEN_ENTRY), edges=CANCELS),
        kept(GATHER, _model("M3"), nodes=(*KNOWN, THEIR_MESSAGE, OPEN_ENTRY)),
        "It cancels the entry on Tuesday 4 March, 10:00 to 11:30.",
    ),
    "an answer": _by_span(_model("M4"), sentence="Read the employee's answer."),
    "two answers": _by_span(
        _model("M4"), line("1.4", "model", "M4", parent="1.2"), sentence="Read the employee's 2 answers."
    ),
    "preferences": _by_span(_model("M5"), sentence="Read the travel preferences."),
    "a name": _by_span(_model("M6"), sentence="Matched the words to a company list."),
    "texts read for secrets": _by_span(_model("M9"), sentence="Looked for secrets in the employee's texts."),
    "a second reading": _by_span(_model("M11"), sentence="Read it a second time, to be sure of the hours."),
    "a history of access": _by_span(
        _model("M14"), sentence="Read in the messages if the access ever worked."
    ),
    "a call with no words of its own": _by_span(_model("M99"), sentence="An AI model read something."),
    "a model that gave nothing": _by_span(
        _model("M2", failed=True, error_kind="bad_shape"),
        sentence="An AI model gave no answer that could be used.",
    ),
    "a model that was late": _by_span(
        _model("M2", failed=True, error_kind="timeout"), sentence="An AI model did not answer in time."
    ),
    # ---------- what was worked out ----------
    "a week": _seen(
        SPECIALIST,
        _proposed(
            facts={
                "entries": [
                    {"day": "2031-03-03", "code": "ALP-1", "minutes": 330},
                    {"day": "2031-03-04", "code": "ALP-1", "minutes": 480},
                ],
                "open_items": [],
            }
        ),
        sentence="Added up 13 h 30 min of work over 2 days.",
    ),
    "an entry that is still open": Case(
        kept(
            SPECIALIST, nodes=(*KNOWN, OPEN_ENTRY, _proposed(facts={"entries": [], "open_items": ["EV-1"]}))
        ),
        kept(SPECIALIST, nodes=(*KNOWN, OPEN_ENTRY, _proposed(facts={"entries": [], "open_items": []}))),
        "Still open: the entry on Tuesday 4 March, 10:00 to 11:30.",
    ),
    "a trip": _seen(
        SPECIALIST,
        _proposed(
            facts={
                "option_id": "OPT-1",
                "depart_date": "2031-03-04",
                "return_date": "2031-03-05",
                "estimate_usd": 610,
                "exception_required": False,
            }
        ),
        sentence="Chose a trip: leave on Tuesday 4 March, return on Wednesday 5 March, USD 610.",
    ),
    "an exception": Case(
        kept(SPECIALIST, nodes=(*KNOWN, _proposed(facts={"option_id": "OPT-1", "exception_required": True}))),
        kept(
            SPECIALIST, nodes=(*KNOWN, _proposed(facts={"option_id": "OPT-1", "exception_required": False}))
        ),
        "It needs an exception.",
    ),
    "access to ask for": _seen(
        SPECIALIST,
        RESOURCE,
        _proposed(facts={"ticket_type": "access_request", "access_level": "read", "resource_id": "RES-1"}),
        sentence="Settled what to ask for: read access to Tide Archive.",
    ),
    "a problem to report": _seen(
        SPECIALIST,
        RESOURCE,
        _proposed(facts={"ticket_type": "incident", "access_level": "edit", "resource_id": "RES-1"}),
        sentence="Settled what to report: a problem with the edit access to Tide Archive.",
    ),
    "access that is held": _seen(
        SPECIALIST, _found("holds_access"), sentence="The employee already has this access."
    ),
    "an open ticket": _seen(SPECIALIST, _found("open_ticket"), sentence="There is already an open ticket."),
    "a request for the trip": _seen(
        SPECIALIST, _found("pending_trip_request"), sentence="There is already a request for this trip."
    ),
    "a timesheet for the week": _seen(
        SPECIALIST, _found("existing_timesheet"), sentence="There is already a timesheet for this week."
    ),
    "no project": _seen(
        SPECIALIST, _found("code_unresolved"), sentence="Could not settle which project to charge."
    ),
    "no resource": _seen(
        SPECIALIST, _found("resource_unresolved"), sentence="Could not settle which access to ask for."
    ),
    "no event": _seen(
        SPECIALIST, _found("no_business_event"), sentence="Found no business event for this trip."
    ),
    "no option": _seen(
        SPECIALIST, _found("no_suitable_option"), sentence="Found no travel option that fits."
    ),
    "a change of plan": Case(
        kept(
            line(
                "1.2",
                "node",
                "route",
                route_before="submit",
                route_after="update_existing",
                events=[("route_changed", {})],
            )
        ),
        kept(ROUTE),
        "Changed the plan from sending a request to adding to the open ticket.",
    ),
    # ---------- the checks ----------
    **{
        f"{guard} passed": _by_span(_check(guard, passed=True), sentence=sentence)
        for guard, sentence in {
            "preflight": "Checked the draft before showing it: passed.",
            "confirmation": "Checked that the yes is for this exact draft: passed.",
            "write_boundary": "Checked that only the confirmed draft was sent: passed.",
            "citations": "Checked that each quote is in its source: passed.",
        }.items()
    },
    **{
        f"{guard} stopped at {rule}": _by_span(_check(guard, passed=False, rule=rule), sentence=sentence)
        for guard, rule, sentence in (
            ("preflight", "schema", "The draft was stopped at the check of its form."),
            ("preflight", "code_exists", "The draft was stopped at the check of its charge code."),
            ("preflight", "option_quoted", "The draft was stopped at the check of its travel option."),
            ("preflight", "estimate", "The check of the cost in the draft did not pass."),
            ("preflight", "scan", "The draft was stopped at the check for private text."),
            ("confirmation", "hash_mismatch", "Checked the yes: it was for another draft."),
            ("confirmation", "no_response", "No answer came to the draft."),
            ("confirmation", "cap_reached", "No more drafts can be shown for this request."),
            ("confirmation", "budget", "No more drafts can be shown for this request."),
            ("confirmation", "not_shown", "The draft was not shown to the employee."),
            ("confirmation", "first_not_declined", "The new draft was not shown."),
            ("confirmation", "no_field_named", "The new draft was not shown."),
            ("confirmation", "named_field_unchanged", "The new draft was not shown."),
            (
                "write_boundary",
                "uncertain",
                "There is no proof that the company system saved the draft. It does not try again.",
            ),
            ("write_boundary", "no_sealed_draft", "Nothing was sent: there was no locked draft."),
            ("write_boundary", "hash_mismatch", "Nothing was sent: the yes was for another draft."),
            (
                "write_boundary",
                "not_confirmed",
                "Nothing was sent: the employee did not say yes to the draft.",
            ),
            (
                "write_boundary",
                "sealed_row_unreadable",
                "Nothing was sent: the saved draft could not be read.",
            ),
            (
                "write_boundary",
                "listing_unavailable",
                "Nothing was sent: the records in the company system could not be read.",
            ),
            (
                "write_boundary",
                "quotes_unavailable",
                "Nothing was sent: the travel options could not be read again.",
            ),
            (
                "write_boundary",
                "hash_does_not_match",
                "Nothing was sent: it was not the same as the draft that was confirmed.",
            ),
            (
                "write_boundary",
                "material_refused",
                "Nothing was sent: the draft did not have the right form.",
            ),
            ("write_boundary", "already_present", "Nothing was sent: the change is there already."),
            (
                "write_boundary",
                "option_not_quoted",
                "Nothing was sent: the travel option is not on offer any more.",
            ),
            ("write_boundary", "no_writes", "Nothing was sent: sending is not allowed for this run."),
            (
                "write_boundary",
                "intent_refused",
                "Nothing was sent: the plan to send could not be saved first.",
            ),
            ("write_boundary", "write_refused", "The draft was refused, so nothing was saved."),
            ("write_boundary", "writes_disabled", "Nothing was sent: sending is turned off for this run."),
            ("citations", "not_run", "The check of the quotes did not run."),
        )
    },
    **{
        f"{guard} with a new rule": _by_span(
            _check(guard, passed=False, rule="a_new_rule"), sentence=sentence
        )
        for guard, sentence in {
            "preflight": "The check of the draft did not pass.",
            "confirmation": "The check of the yes did not pass.",
            "write_boundary": "The check of what is sent did not pass.",
            "citations": "The check of the quotes did not pass.",
            "a_new_guard": "A safety check did not pass.",
        }.items()
    },
    "the words of a new rule": Case(
        kept(GATHER, _check("preflight", passed=False, rule="a_new_rule")),
        kept(GATHER, _check("preflight", passed=False)),
        "Recorded reason: a new rule.",
    ),
    "a quote that was left out": Case(
        kept(
            GATHER,
            _check("citations", False, "too_short", LEFT_OUT),
        ),
        kept(GATHER, _check("citations", passed=True)),
        "Left out a quote. Recorded reason: too short.",
    ),
    "quotes that were left out": Case(
        kept(
            GATHER,
            _check("citations", False, "too_short", LEFT_OUT),
        ),
        kept(GATHER, _check("citations", False, "not_run")),
        "Checked the quotes and did not use all of them.",
    ),
    **{
        f"a quote left out as {reason}": Case(
            kept(GATHER, _dropped(reason)),
            kept(GATHER, _check("citations", passed=True)),
            sentence,
        )
        for reason, sentence in {
            "unreachable": "Left out a quote: its source is not one of the records of this request.",
            "never_quoted": "Left out a quote that may not be repeated, such as the words of somebody else.",
            "not_read": "Left out a quote: its source was not checked for secrets.",
            "empty_claim": "Left out a quote: nothing said what it was for.",
            "short_quote": "Left out a quote: it was too short.",
            "not_in_source": (
                "Left out a quote: the words are not in its source, or they stand beside something withheld."
            ),
        }.items()
    },
    "evidence without a quote": Case(
        kept(GATHER, _check("citations", False, "coverage_gap", GAP, GAP), drafts=(sealed(),)),
        kept(GATHER, _check("citations", passed=True), drafts=(sealed(),)),
        "Checked the quotes: not every kind of evidence has one.",
    ),
    "evidence without a quote beside one that was left out": Case(
        kept(GATHER, _dropped("short_quote", GAP, GAP), drafts=(sealed(),)),
        kept(GATHER, _dropped("short_quote"), drafts=(sealed(),)),
        "Not every kind of evidence has a quote.",
    ),
    "a model that was asked again": Case(
        kept(GATHER, _model("M2"), line("1.4", "fallback", "M2", parent="1.3", rung=1)),
        kept(GATHER, _model("M2")),
        "The AI model's answer could not be used, so it was asked again.",
    ),
    **{
        f"rung {rung}": _by_span(
            line("1.3", "fallback", "M1", parent="1.2", fallback_id="M1", rung=rung), sentence=sentence
        )
        for rung, sentence in {
            1: "The AI model's answer could not be used, so it was asked again.",
            2: "The AI model was not available, so it was asked again.",
            3: "Another AI model was asked.",
            4: "No AI model could answer, so a fixed rule took over.",
            5: "No AI model could answer, so it took the safe way.",
        }.items()
    },
    # ---------- the draft and the write ----------
    "a locked draft": Case(
        kept(line("1.2", "node", "preflight"), drafts=(sealed(),)),
        kept(line("1.2", "node", "preflight")),
        "Locked the draft. Nobody can change it now.",
    ),
    "a receipt": Case(
        kept(
            line("1.2", "node", "submit"),
            receipt=c.WriteResult(status="written", record_id="TS-7", state="pending_manager"),
        ),
        kept(line("1.2", "node", "submit")),
        "The company system gave the receipt number TS-7.",
    ),
    "a record that was found again": Case(
        kept(
            line("1.2", "node", "submit"),
            receipt=c.WriteResult(status="recovered", record_id="TS-7", state="pending_manager"),
        ),
        kept(
            line("1.2", "node", "submit"),
            receipt=c.WriteResult(status="written", record_id="TS-7", state="pending_manager"),
        ),
        "Looked for the record in the company system and found it: TS-7.",
    ),
    "the record read again": Case(
        kept(
            line("1.2", "node", "report"),
            got("1.3", "/v1/timesheets/{id}", client="reporter"),
            outcome=OUTCOME,
        ),
        kept(line("1.2", "node", "report"), outcome=OUTCOME),
        "Read the record again.",
    ),
    "the state of the record": Case(
        kept(
            line("1.2", "node", "report"),
            got("1.3", "/v1/timesheets/{id}", client="reporter"),
            outcome=OUTCOME,
        ),
        kept(line("1.2", "node", "report"), got("1.3", "/v1/timesheets/{id}", client="reporter")),
        "Its state now: pending manager.",
    ),
    "the last message": Case(
        kept(line("1.2", "node", "report"), outcome=OUTCOME),
        kept(line("1.2", "node", "report")),
        "Told the employee how it ended.",
    ),
    # ---------- what went wrong ----------
    "a step that failed": _by_span(
        step=line("1.2", "node", "gather", failed=True, error_kind="timeout"),
        sentence="The time for this request ran out.",
    )._replace(without=kept(GATHER)),
    "a step with a fault": _by_span(
        step=line("1.2", "node", "gather", failed=True, error_kind="bug"),
        sentence="This step could not be finished.",
    )._replace(without=kept(GATHER)),
}


@pytest.mark.parametrize("case", SENTENCES.values(), ids=SENTENCES)
def test_sentence_is_said_when_its_record_is_there(case: Case) -> None:
    assert _says(case.recorded).count(case.sentence) == 1


@pytest.mark.parametrize("case", SENTENCES.values(), ids=SENTENCES)
def test_sentence_is_not_said_when_its_record_is_missing(case: Case) -> None:
    assert case.sentence not in _says(case.without)


def test_moments_of_a_request_with_no_records_are_none() -> None:
    assert moments_of(kept(nodes=())) == ()


# ---------- why it stopped ----------
def test_every_reason_to_stop_has_a_sentence() -> None:
    assert set(STOPPED) == set(get_args(c.RouteReason)) - {"confirmed"}


@pytest.mark.parametrize("reason", STOPPED)
def test_reason_to_stop_is_said_at_the_last_decision(reason: str) -> None:
    found = kept(ended(reason=reason), ROUTE, line("1.3", "node", "report"), outcome=OUTCOME)

    assert _says(found)[1:3] == [STOPPED[reason], "Told the employee how it ended."]  # type: ignore[index]


def test_stop_for_an_unresolved_record_also_fits_a_request_with_no_record() -> None:
    assert STOPPED["record_unresolved"] == "Stopped: it could not settle what to send."


def test_reason_to_stop_that_was_not_recorded_is_not_guessed() -> None:
    assert _says(kept(ended(), ROUTE)) == ["The request came in."]


# ---------- a check with no result ----------
def test_check_without_a_result_is_not_said_to_have_passed_or_refused() -> None:
    found = kept(GATHER, line("1.3", "guard", "preflight", parent="1.2", guard="preflight"))

    assert _says(found) == ["The request came in."]


def test_evidence_without_a_quote_is_not_told_when_there_was_no_draft() -> None:
    """The request had stopped before the evidence was read. Nothing was checked that a person would miss."""
    assert _says(kept(GATHER, _check("citations", False, "coverage_gap", GAP))) == ["The request came in."]


def test_yes_for_another_draft_is_told_once() -> None:
    other = _check("confirmation", False, "hash_mismatch", ("hash_mismatch", {}))

    assert _says(kept(GATHER, other))[1:] == ["Checked the yes: it was for another draft."]


def test_event_of_a_yes_for_another_draft_is_told_when_no_rule_names_it() -> None:
    other = _check("confirmation", False, "", ("hash_mismatch", {}))

    assert _says(kept(GATHER, other))[-1] == "The yes was for another draft."


def test_draft_that_the_employee_declined_is_not_told_as_a_failed_check() -> None:
    declined = c.Declined(sealed_id="S-1", reading="withholds")
    said_no = line("1.4", "guard", "confirmation", parent="1.2", passed=False, rule="declined")

    found = kept(CONFIRM, SHOWN, said_no, drafts=(sealed(),), replies={"S-1": declined})

    assert _says(found)[2:] == ["The employee said no, and does not want it sent."]


@pytest.mark.parametrize("rule", ["coverage_gap", "declined", "not_run", "too_short", "a_new_rule"])
def test_check_that_did_not_pass_is_never_said_to_have_passed(rule: str) -> None:
    assert not [each for each in _says(kept(GATHER, _check("citations", False, rule))) if "passed" in each]


def test_model_that_was_asked_again_is_one_moment_with_what_it_read() -> None:
    again = line("1.4", "fallback", "M5", parent="1.3", rung=3, ms=0)

    assert _the(kept(GATHER, _model("M5"), again), "Read the travel preferences.").more == (
        "Another AI model was asked.",
    )


def test_model_that_was_asked_again_to_read_the_request_says_so() -> None:
    again = line("1.4", "fallback", "M1", parent="1.3", rung=2, ms=0)
    says = "Read the request: a timesheet for the week of Monday 3 March."

    assert _the(kept(FRAME, READ_BY_M1, again, nodes=(*KNOWN, WEEK)), says).more == (
        "The AI model was not available, so it was asked again.",
    )


# ---------- the time each took ----------
def test_moment_of_several_calls_has_the_time_of_all_of_them() -> None:
    found = kept(GATHER, got("1.3", f"{OWN}/calendar", ms=20), got("1.4", f"{OWN}/notes", ms=30))

    assert _the(found, "Looked at the calendar and the work notes.").ms == 50


def test_moment_that_only_the_graph_recorded_has_no_time() -> None:
    assert _the(kept(GATHER), "The request came in.").ms is None


def test_proposal_has_the_time_of_its_step_without_the_calls_inside_it() -> None:
    found = kept(
        line("1.2", "node", "specialist", ms=900),
        got("1.3", "/v1/travel/quotes", ms=300),
        nodes=(*KNOWN, _found("open_ticket")),
    )

    assert _the(found, "There is already an open ticket.").ms == 600


def test_request_that_a_model_read_says_so() -> None:
    says = "Read the request: a timesheet for the week of Monday 3 March."

    assert _the(kept(FRAME, READ_BY_M1, nodes=(*KNOWN, WEEK)), says).by == "model"


def test_reading_of_the_request_is_told_once() -> None:
    assert len(_says(kept(FRAME, READ_BY_M1, nodes=(*KNOWN, WEEK)))) == 2


def test_reading_with_no_result_kept_is_still_told() -> None:
    assert _says(kept(FRAME, READ_BY_M1))[1:] == ["Read the request."]


def test_wait_for_a_system_that_was_down_is_the_time_of_that_moment() -> None:
    """The pause between two tries has no span. The start of each call is recorded, so it is known."""
    found = kept(
        line("1.2", "node", "specialist", ms=2100),
        got("1.3", "/v1/travel/quotes", ms=10, failed=True, error_kind="unavailable"),
        got("1.4", "/v1/travel/quotes", ms=20, started="2031-03-03T09:00:02+00:00"),
        nodes=(*KNOWN, _found("open_ticket")),
    )

    assert [moment.ms for moment in moments_of(found)[1:]] == [2000, 20, 80]


def test_request_that_no_model_read_does_not_say_that_one_did() -> None:
    says = "Read the request: a timesheet for the week of Monday 3 March."

    assert _the(kept(FRAME, nodes=(*KNOWN, WEEK)), says).by == ""


def test_first_of_two_proposals_was_not_kept_and_is_not_told() -> None:
    found = kept(SPECIALIST, line("1.4", "node", "specialist"), nodes=(*KNOWN, _found("open_ticket")))

    assert _says(found).count("There is already an open ticket.") == 1


def test_calls_of_a_step_that_was_killed_are_told() -> None:
    """The step has no span of its own, because it never ended."""
    assert "Looked at the calendar." in _says(kept(got("1.3", f"{OWN}/calendar", parent="1.2")))


def test_calls_come_before_what_was_worked_out_from_them() -> None:
    found = kept(SPECIALIST, got("1.3", "/v1/travel/quotes"), nodes=(*KNOWN, _found("no_suitable_option")))

    assert _says(found)[-2:] == ["Asked for travel options.", "Found no travel option that fits."]


# ---------- the conversation ----------
ABOUT_1, ABOUT_2 = "event:EV-1", "event:EV-2"
QUESTION = "What was the entry about?"


def _answered(about: str, answer_id: str, **pointer: Any) -> tuple[Any, Any]:
    return (
        node(f"{about}:answer", "Finding", answer_id=answer_id, **pointer),
        node(answer_id, "Answer", text=f"Words of {answer_id}"),
    )


def _asked(*nodes: Any, posts: int = 1, order: tuple[str, ...] = ()) -> Kept:
    calls = [
        got(f"1.{3 + at}", f"{OWN}/questions", client="liaison", method="POST", ms=10 + at)
        for at in range(posts)
    ]
    given = (*KNOWN, OPEN_ENTRY, PRIVATE_ENTRY, *nodes)
    return kept(line("1.2", "node", "ask"), *calls, nodes=given, order=order)


def test_request_is_the_first_turn_in_the_words_of_the_employee() -> None:
    assert _chat(kept())[0] == Said("employee", ASKED)


def test_question_is_shown_in_the_words_that_were_saved() -> None:
    found = _asked(*_answered(ABOUT_1, "AN-1", question=QUESTION))

    assert _chat(found)[1:] == [Said("assistant", QUESTION), Said("employee", "Words of AN-1")]


def test_question_of_an_older_run_says_that_its_wording_was_not_saved() -> None:
    found = _asked(*_answered(ABOUT_1, "AN-1"))

    assert _chat(found)[1] == Said("note", "The assistant asked a question. Its wording was not saved.")


def test_question_about_an_entry_names_its_day_and_time() -> None:
    found = _asked(*_answered(ABOUT_1, "AN-1", question=QUESTION))

    assert _the(found, "Asked about the entry on Tuesday 4 March, 10:00 to 11:30.").ms == 10


def test_question_about_a_private_entry_says_only_that_it_is_private() -> None:
    found = _asked(*_answered(ABOUT_2, "AN-1", question=QUESTION))

    assert _says(found)[1] == "Asked about a private entry on Wednesday 5 March, 07:30 to 08:30."


def test_question_about_the_request_itself_names_no_entry() -> None:
    assert _says(_asked(*_answered(f"task:{TASK}", "AN-1")))[1] == "Asked the employee a question."


def test_questions_are_told_in_the_order_they_were_saved() -> None:
    pairs = (*_answered(ABOUT_1, "AN-1"), *_answered(ABOUT_2, "AN-2"))
    order = (f"{ABOUT_2}:answer", "AN-2", f"{ABOUT_1}:answer", "AN-1")

    found = _asked(*pairs, posts=2, order=order)

    assert [each.text for each in _chat(found) if each.who == "employee"][1:] == [
        "Words of AN-2",
        "Words of AN-1",
    ]


ASK = line("1.2", "node", "ask")
NEVER_LEFT = ["unavailable", "unsendable", "timeout"]  # why a POST stayed here (core/gateway/client.py)


def _question(**came: Any) -> Any:
    return got("1.3", f"{OWN}/questions", client="liaison", method="POST", **came)


def test_question_with_no_reply_says_that_it_may_have_arrived() -> None:
    found = kept(ASK, _question(failed=True, error_kind="lost"))

    assert (_says(found)[1:], _chat(found)[1:]) == (["Asked the employee a question.", NO_REPLY], [])


@pytest.mark.parametrize("kind", NEVER_LEFT)
def test_question_that_never_left_is_not_said_to_have_been_asked(kind: str) -> None:
    says = "Tried to ask the employee a question, but it did not reach the company system."

    assert _says(kept(ASK, _question(failed=True, error_kind=kind)))[1:] == [says]


def test_question_that_got_an_error_does_not_take_the_words_of_the_next_one() -> None:
    answered = got("1.4", f"{OWN}/questions", client="liaison", method="POST", status=200)

    found = kept(
        ASK,
        _question(status=503),
        answered,
        nodes=(*KNOWN, OPEN_ENTRY, *_answered(ABOUT_1, "AN-1", question=QUESTION)),
    )

    assert _says(found)[1:3] == ["Asked the employee a question.", "No answer came."]


def test_question_that_was_refused_says_so() -> None:
    says = "Tried to ask the employee a question, but the company system refused it."

    assert _says(kept(ASK, _question(status=429)))[1:] == [says]


def test_answer_with_no_trace_of_its_question_is_still_shown() -> None:
    found = kept(nodes=(*KNOWN, OPEN_ENTRY, *_answered(ABOUT_1, "AN-1", question=QUESTION)))

    assert _chat(found)[1:] == [Said("assistant", QUESTION), Said("employee", "Words of AN-1")]


CONFIRM = line("1.2", "node", "confirm")
SHOWN = got("1.3", "/v1/confirmations", client="liaison", method="POST")


def _draft_in(found: Kept) -> Any:
    [said] = [each for each in _chat(found) if each.draft]
    return said.draft


def test_draft_of_a_timesheet_is_a_table_of_projects_and_days() -> None:
    found = kept(CONFIRM, SHOWN, nodes=(*KNOWN, CODE, INTERNAL, PROJECT), drafts=(sealed(),))

    draft = _draft_in(found)

    assert (draft.head, draft.lines) == (
        ("", "Mon 3", "Tue 4", "Total"),
        (("Alpha Survey", "5:30", "8:00", "13:30"), ("Internal work", "1:00", "", "1:00"),
         ("Total", "6:30", "8:00", "14:30")),
    )  # fmt: skip


def test_draft_of_a_trip_says_what_the_option_is() -> None:
    found = kept(CONFIRM, SHOWN, nodes=(*KNOWN, CODE, PROJECT, OPTION), drafts=(sealed(TRIP),))

    assert dict(_draft_in(found).lines) == {
        "Trip": "Rook to Fenwick",
        "There": "Tuesday 4 March, 09:20 to 10:30",
        "Back": "Wednesday 5 March, 17:15 to 18:30",
        "Hotel": "1 night",
        "Estimate": "USD 610",
        "Charged to": "Alpha Survey",
        "Exception": "asked for",
    }


def test_draft_of_a_changed_trip_has_no_day_because_none_is_sealed() -> None:
    change = TRIP.model_copy(update={"request_id": "TR-5"})

    found = kept(CONFIRM, SHOWN, nodes=(*KNOWN, CODE, PROJECT, OPTION), drafts=(sealed(change),))

    assert dict(_draft_in(found).lines)["There"] == "09:20 to 10:30"


def test_draft_of_a_ticket_names_the_resource() -> None:
    found = kept(CONFIRM, SHOWN, nodes=(*KNOWN, RESOURCE), drafts=(sealed(ACCESS),))

    assert dict(_draft_in(found).lines) == {
        "Ticket": "access request",
        "For": "Tide Archive",
        "Access": "read",
        "Goes to": "Archive Access",
    }


def test_draft_that_was_never_shown_is_not_in_the_conversation() -> None:
    assert _chat(kept(ended(), line("1.2", "node", "preflight"), drafts=(sealed(),))) == [
        Said("employee", ASKED)
    ]


REPLIES: dict[str, tuple[Any, str]] = {
    "yes": (CONFIRMED, "The employee said yes."),
    "keeps it back": (
        c.Declined(sealed_id="S-1", reading="withholds"),
        "The employee said no, and does not want it sent.",
    ),
    "not ready": (c.Declined(sealed_id="S-1", reading="not_ready"), "The employee is not ready to send it."),
    "private": (
        c.Declined(sealed_id="S-1", reading="private_detail"),
        "The employee said no: a private detail is in it.",
    ),
    "wrong": (
        c.Declined(sealed_id="S-1", reading="field_wrong", fields=("charge_code",)),
        "The employee said no: the charge code is wrong.",
    ),
    "a no that was not understood": (
        c.Declined(sealed_id="S-1", reading="unknown"),
        "The employee did not say yes.",
    ),
    "another hash": (
        c.HashMismatch(sealed_id="S-1", confirmation_id="C-1", sealed_hash=HASH, service_hash="b" * 64),
        "The yes was for something else, so it does not count.",
    ),
}


@pytest.mark.parametrize(("reply", "sentence"), REPLIES.values(), ids=REPLIES)
def test_reply_to_the_draft_is_told_as_the_journal_has_it(reply: Any, sentence: str) -> None:
    found = kept(CONFIRM, SHOWN, drafts=(sealed(),), replies={"S-1": reply})

    assert _says(found)[1:] == ["Showed the employee the draft.", sentence]


def test_reply_that_was_not_recorded_is_not_told() -> None:
    assert _says(kept(CONFIRM, SHOWN, drafts=(sealed(),)))[1:] == ["Showed the employee the draft."]


def test_draft_is_shown_with_no_words_that_nobody_said() -> None:
    [said] = [each for each in _chat(kept(CONFIRM, SHOWN, drafts=(sealed(),))) if each.draft]

    assert said.text == "The draft"


def _draft_sent(**came: Any) -> Kept:
    sent = got("1.3", "/v1/confirmations", client="liaison", method="POST", **came)
    return kept(CONFIRM, sent, drafts=(sealed(),))


def test_draft_with_no_reply_says_that_it_may_have_arrived() -> None:
    found = _draft_sent(failed=True, error_kind="lost")

    assert _says(found)[1:] == ["Showed the employee the draft.", NO_REPLY]


def test_draft_that_got_an_error_says_that_no_answer_came() -> None:
    assert _says(_draft_sent(status=503))[1:] == ["Showed the employee the draft.", "No answer came."]


@pytest.mark.parametrize("kind", NEVER_LEFT)
def test_draft_that_never_left_is_not_said_to_have_been_shown(kind: str) -> None:
    found = _draft_sent(failed=True, error_kind=kind)

    assert (_says(found)[1:], _chat(found)[1:]) == (
        ["Tried to show the employee the draft, but it did not reach the company system."],
        [],
    )


def test_draft_that_was_refused_is_not_said_to_have_been_shown() -> None:
    says = "Tried to show the employee the draft, but the company system refused it."

    assert _says(_draft_sent(status=422))[1:] == [says]


def test_yes_is_shown_as_a_note_because_its_words_are_not_kept() -> None:
    found = kept(CONFIRM, SHOWN, drafts=(sealed(),), replies={"S-1": CONFIRMED})

    assert _chat(found)[-1] == Said("note", "Ann Rook confirmed this draft.")


def test_last_message_is_the_last_turn() -> None:
    assert _chat(kept(line("1.2", "node", "report"), outcome=OUTCOME))[-1] == Said("assistant", MESSAGE)


def test_receipt_with_no_span_is_told_before_the_last_message() -> None:
    written = c.WriteResult(status="written", record_id="TS-7", state="pending_manager")

    found = kept(line("1.2", "node", "report"), receipt=written, outcome=OUTCOME)

    assert _says(found)[-1] == "Told the employee how it ended."


def test_last_message_without_a_trace_is_still_shown() -> None:
    assert _chat(kept(outcome=OUTCOME))[-1] == Said("assistant", MESSAGE)


# ---------- the write ----------
SUBMIT = line("1.2", "node", "submit")
POSTED = got("1.4", "/v1/timesheets", client="submitter", method="POST", ms=40)
INTENT = WriteIntent(task_id=TASK, sealed_id="S-1", started=datetime(2031, 3, 3, 9, tzinfo=UTC), before=())


def test_write_of_a_confirmed_draft_says_that_it_was_confirmed() -> None:
    found = kept(ended(), SUBMIT, POSTED, drafts=(sealed(),), replies={"S-1": CONFIRMED}, intent=INTENT)

    assert _the(found, "Sent the confirmed draft.").ms == 40


def test_write_with_no_recorded_yes_does_not_say_that_it_was_confirmed() -> None:
    assert "Sent the draft." in _says(kept(ended(), SUBMIT, POSTED, drafts=(sealed(),), intent=INTENT))


def _write(**came: Any) -> Any:
    return got("1.4", "/v1/timesheets", client="submitter", method="POST", **came)


def test_write_with_no_reply_says_that_it_may_have_arrived() -> None:
    found = kept(SUBMIT, _write(failed=True, error_kind="lost"))

    assert _says(found)[1:] == ["Sent the draft.", NO_REPLY]


@pytest.mark.parametrize("kind", NEVER_LEFT)
def test_write_that_never_left_is_not_said_to_have_been_sent(kind: str) -> None:
    says = "Tried to send the draft, but it did not reach the company system."

    assert _says(kept(SUBMIT, _write(failed=True, error_kind=kind)))[1:] == [says]


def test_write_that_never_left_is_not_followed_by_a_doubt_if_it_arrived() -> None:
    """The run looks for the record all the same, and then it ends as uncertain (core/write_boundary.py)."""
    found = kept(
        ended(reason="write_uncertain"),
        SUBMIT,
        _write(failed=True, error_kind="unavailable"),
        line("1.5", "guard", "write_boundary", parent="1.2", passed=False, rule="uncertain"),
        line("1.6", "node", "route"),
    )

    assert _says(found)[1:] == [
        "Tried to send the draft, but it did not reach the company system.",
        "There is no proof that the company system saved the draft. It does not try again.",
        "Stopped: there is no proof that the draft was saved, and it does not try again.",
    ]


def test_write_that_was_refused_shows_the_refusal() -> None:
    found = kept(SUBMIT, _write(status=409), drafts=(sealed(),), replies={"S-1": CONFIRMED}, intent=INTENT)

    assert _says(found)[1] == "Sent the confirmed draft, but the company system refused it."


def test_write_that_never_left_is_not_counted_as_sent_once() -> None:
    recovered = c.WriteResult(status="recovered", record_id="TS-7", state="pending_manager")

    found = kept(SUBMIT, _write(failed=True, error_kind="unavailable"), receipt=recovered)

    assert "It was sent only once." not in _says(found)


def test_write_with_a_server_error_says_that_no_receipt_came_back() -> None:
    lost = got("1.4", "/v1/timesheets", client="submitter", method="POST", status=504)

    assert _says(kept(SUBMIT, lost))[1:] == ["Sent the draft.", "No receipt came back."]


def test_record_that_was_found_again_says_that_it_was_sent_once() -> None:
    recovered = c.WriteResult(status="recovered", record_id="TS-7", state="pending_manager")

    assert "It was sent only once." in _says(kept(SUBMIT, POSTED, receipt=recovered))


def test_record_that_was_found_again_with_no_trace_does_not_say_how_often_it_was_sent() -> None:
    recovered = c.WriteResult(status="recovered", record_id="TS-7", state="pending_manager")

    assert "It was sent only once." not in _says(kept(SUBMIT, receipt=recovered))


def test_receipt_without_a_trace_is_still_told() -> None:
    written = c.WriteResult(status="written", record_id="TS-7", state="pending_manager")

    assert "The company system gave the receipt number TS-7." in _says(kept(receipt=written))


# ---------- what is never shown ----------
def test_private_title_and_words_of_somebody_else_are_in_no_moment() -> None:
    found = kept(
        GATHER,
        LOOKED,
        got("1.4", f"{OWN}/messages"),
        line("1.5", "model", "M3", parent="1.2"),
        nodes=(*KNOWN, OPEN_ENTRY, PRIVATE_ENTRY, THEIR_MESSAGE),
        edges=(Edge(src="MSG-1", type="CANCELS", dst="EV-2"),),
    )

    shown = repr(moments_of(found))

    assert (SECRET_TITLE in shown, THEIR_WORDS in shown) == (False, False)


def test_output_of_a_model_is_never_shown() -> None:
    found = replace(kept(GATHER, _model("M2", output="a private thought")), outcome=OUTCOME)

    assert "a private thought" not in repr(moments_of(found))
