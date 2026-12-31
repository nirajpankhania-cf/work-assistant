"""What a guard's line in the trace says to a person: the check, and what it decided.

A line that holds no result says nothing. A rule this module does not know gets a neutral sentence with the
recorded word, because a guess at what it means could be wrong.
"""

from collections.abc import Iterable, Mapping

from core.report.kept import words
from core.report.ops import Line

_PASSED = {
    "preflight": "Checked the draft before showing it: passed.",
    "confirmation": "Checked that the yes is for this exact draft: passed.",
    "write_boundary": "Checked that only the confirmed draft was sent: passed.",
    "citations": "Checked that each quote is in its source: passed.",
}
_GAP = "Not every kind of evidence has a quote."
_NEXT_DRAFT = "The new draft was not shown."
_STOPPED: Mapping[tuple[str, str], str] = {
    ("preflight", "schema"): "The draft was stopped at the check of its form.",
    ("preflight", "code_exists"): "The draft was stopped at the check of its charge code.",
    ("preflight", "option_quoted"): "The draft was stopped at the check of its travel option.",
    # It may be that this check could not run, and then the draft went on.
    ("preflight", "estimate"): "The check of the cost in the draft did not pass.",
    ("preflight", "scan"): "The draft was stopped at the check for private text.",
    ("confirmation", "hash_mismatch"): "Checked the yes: it was for another draft.",
    ("confirmation", "no_response"): "No answer came to the draft.",
    ("confirmation", "cap_reached"): "No more drafts can be shown for this request.",
    ("confirmation", "budget"): "No more drafts can be shown for this request.",
    ("confirmation", "not_shown"): "The draft was not shown to the employee.",
    ("confirmation", "first_not_declined"): _NEXT_DRAFT,
    ("confirmation", "no_field_named"): _NEXT_DRAFT,
    ("confirmation", "named_field_unchanged"): _NEXT_DRAFT,
    ("write_boundary", "uncertain"): (
        "There is no proof that the company system saved the draft. It does not try again."
    ),
    ("write_boundary", "write_refused"): "The draft was refused, so nothing was saved.",
    ("write_boundary", "writes_disabled"): "Nothing was sent: sending is turned off for this run.",
    **{
        ("write_boundary", rule): f"Nothing was sent: {why}."
        for rule, why in {
            "no_sealed_draft": "there was no locked draft",
            "hash_mismatch": "the yes was for another draft",
            "not_confirmed": "the employee did not say yes to the draft",
            "sealed_row_unreadable": "the saved draft could not be read",
            "listing_unavailable": "the records in the company system could not be read",
            "quotes_unavailable": "the travel options could not be read again",
            "hash_does_not_match": "it was not the same as the draft that was confirmed",
            "material_refused": "the draft did not have the right form",
            "already_present": "the change is there already",
            "option_not_quoted": "the travel option is not on offer any more",
            "no_writes": "sending is not allowed for this run",
            "intent_refused": "the plan to send could not be saved first",
        }.items()
    },
    ("citations", "coverage_gap"): "Checked the quotes: not every kind of evidence has one.",
    ("citations", "not_run"): "The check of the quotes did not run.",
}
_LEFT_OUT = {  # by the reasons of core/guards/citations.py
    "unreachable": "Left out a quote: its source is not one of the records of this request.",
    "never_quoted": "Left out a quote that may not be repeated, such as the words of somebody else.",
    "not_read": "Left out a quote: its source was not checked for secrets.",
    "empty_claim": "Left out a quote: nothing said what it was for.",
    "short_quote": "Left out a quote: it was too short.",
    "not_in_source": (
        "Left out a quote: the words are not in its source, or they stand beside something withheld."
    ),
}
_DID_NOT_PASS = {
    "preflight": "The check of the draft did not pass.",
    "confirmation": "The check of the yes did not pass.",
    "write_boundary": "The check of what is sent did not pass.",
    "citations": "The check of the quotes did not pass.",
}


def said_by(check: Line, *, has_draft: bool) -> tuple[str, ...]:
    """The sentence of a check and the small ones under it. Empty: there is nothing to say."""
    passed, rule = check.attributes.get("assistant.passed"), check.text("assistant.rule")
    if not isinstance(passed, bool):
        return ()
    if (check.name, rule) == ("confirmation", "declined"):  # the employee's choice, told with the reply
        return ()
    if (check.name, rule) == ("citations", "coverage_gap") and not has_draft:
        return ()  # it stopped before there was anything to prove
    more = () if rule == "coverage_gap" else tuple(_events(check, has_draft=has_draft))
    if passed:
        return _once([_PASSED.get(check.name, "A safety check passed."), *more])
    if any(event.name == "citation_dropped" for event in check.events):
        return _once(["Checked the quotes and did not use all of them.", *more])
    if known := _STOPPED.get((check.name, rule)):
        return _once([known, *more])
    reason = [_recorded(rule)] if rule else []
    return _once([_DID_NOT_PASS.get(check.name, "A safety check did not pass."), *reason, *more])


def _events(check: Line, *, has_draft: bool) -> Iterable[str]:
    for event in check.events:
        if event.name == "citation_dropped":
            why = str(event.attributes.get("assistant.rule") or "")
            yield _LEFT_OUT.get(why) or f"Left out a quote.{f' {_recorded(why)}' if why else ''}"
        elif event.name == "coverage_gap" and has_draft:
            yield _GAP
        elif event.name == "hash_mismatch" and check.text("assistant.rule") != event.name:  # said already
            yield "The yes was for another draft."


def _recorded(rule: str) -> str:
    return f"Recorded reason: {words(rule)}."


def _once(says: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(says))
