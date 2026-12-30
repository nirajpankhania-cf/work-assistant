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
_GAP = "Some of the evidence is missing."
# `estimate` can also mean that the check could not run, so these say where the draft was stopped and not why.
_STOPPED: Mapping[tuple[str, str], str] = {
    ("preflight", "schema"): "The draft was stopped at the check of its form.",
    ("preflight", "code_exists"): "The draft was stopped at the check of its charge code.",
    ("preflight", "option_quoted"): "The draft was stopped at the check of its travel option.",
    ("preflight", "estimate"): "The draft was stopped at the check of its cost.",
    ("preflight", "scan"): "The draft was stopped at the check for private text.",
    ("confirmation", "hash_mismatch"): "Checked the yes: it was for another draft.",
    ("confirmation", "no_response"): "No answer came to the draft.",
    ("confirmation", "cap_reached"): "No more drafts can be shown for this request.",
    ("confirmation", "budget"): "No more drafts can be shown for this request.",
    ("confirmation", "not_shown"): "The draft was not shown to the employee.",
    ("write_boundary", "uncertain"): "Could not find out if the draft arrived.",
    ("write_boundary", "writes_disabled"): "Nothing was sent: sending is turned off for this run.",
    ("citations", "coverage_gap"): _GAP,
    ("citations", "not_run"): "The check of the quotes did not run.",
}
_DID_NOT_PASS = {
    "preflight": "The check of the draft did not pass.",
    "confirmation": "The check of the yes did not pass.",
    "write_boundary": "The check of what is sent did not pass.",
    "citations": "The check of the quotes did not pass.",
}


def said_by(check: Line) -> tuple[str, ...]:
    """The sentence of a check and the small ones under it. Empty: there is nothing to say."""
    passed, rule = check.attributes.get("assistant.passed"), check.text("assistant.rule")
    if not isinstance(passed, bool):
        return ()
    if (check.name, rule) == ("confirmation", "declined"):  # the employee's choice, told with the reply
        return ()
    if passed:
        return _once([_PASSED.get(check.name, "A safety check passed."), *_events(check)])
    if any(event.name == "citation_dropped" for event in check.events):
        return _once(["Checked the quotes and did not use all of them.", *_events(check)])
    if known := _STOPPED.get((check.name, rule)):
        return _once([known, *_events(check)])
    reason = [_recorded(rule)] if rule else []
    return _once([_DID_NOT_PASS.get(check.name, "A safety check did not pass."), *reason, *_events(check)])


def _events(check: Line) -> Iterable[str]:
    for event in check.events:
        if event.name == "citation_dropped":
            why = event.attributes.get("assistant.rule")
            yield f"Left out a quote.{f' {_recorded(str(why))}' if why else ''}"
        elif event.name == "coverage_gap":
            yield _GAP
        elif event.name == "hash_mismatch" and check.text("assistant.rule") != event.name:  # said already
            yield "The yes was for another draft."


def _recorded(rule: str) -> str:
    return f"Recorded reason: {words(rule)}."


def _once(says: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(says))
