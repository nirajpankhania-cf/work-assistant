"""The employee message, filled by code (ARCHITECTURE.md §5.7). No model writes it (D-64).

The plug-in's template speaks when the workflow is the cause. When something else stopped the request, a
fixed text says what. Where it is not clear what happened, there is no message here, and the Reporter's last
resort claims nothing.
"""

from collections.abc import Mapping
from typing import Any

from core.contracts import NodeError, Outcome, Proposal, RouteDecision, RouteReason
from core.orchestration.registry import WorkflowSpec

_NOTHING_SENT = "Nothing was sent, changed or approved."
BY_REASON: Mapping[RouteReason, str] = {
    "unsupported": (
        "I cannot help with this request, so I did nothing with it. I can fill in your own timesheet, send "
        "or update your own travel request, and ask for access to a company resource for you."
    ),
    "history_unsettled": (
        "You already have this access, and I could not tell if it has ever worked for you, so I raised no "
        "ticket. Please try to open it, and tell me if it worked before or if you have never used it."
    ),
    "not_ready": (
        f"You told me that you are not ready to send this, so I stopped. {_NOTHING_SENT} Please send me the "
        "request again when you have settled what is still open."
    ),
    "declined": (
        f"You did not confirm what I prepared, so I stopped. {_NOTHING_SENT} Please send me the request "
        "again and tell me what should be different."
    ),
    "hash_mismatch": (
        "What was recorded for your confirmation did not match what I prepared, so I stopped to be safe. "
        f"{_NOTHING_SENT} Please send me the request again."
    ),
    "budget_spent": (
        "I reached the limit on how often I may ask you about one request, and something was still open. "
        f"{_NOTHING_SENT} Please send me the request again with the missing details."
    ),
    "dependency_down": (
        "A company system that I need did not answer, so I could not finish your request. "
        f"{_NOTHING_SENT} Please send me the request again later."
    ),
    "time_limit": (
        f"Your request took longer than I am allowed to spend on one, so I stopped. {_NOTHING_SENT} "
        "Please send me the request again."
    ),
    "write_uncertain": (
        "I sent the request you confirmed, but no answer came back, and I could not find it in the system. I "
        "will not send it again, because that could make a second one. Please check the system before you "
        "ask me again."
    ),
    "writes_disabled": (
        f"I prepared your request, but I am not allowed to send anything in this run. {_NOTHING_SENT} "
        "Please send it yourself, or ask me again when sending is turned on."
    ),
}

# Not in BY_REASON: with a proposal, `record_unresolved` follows a question, and the workflow speaks. With
# none, the request could not be told at all (D-30). This also answers a message of spaces only, or one that
# is not in English.
UNCLEAR_REQUEST = (
    f"I could not tell what you want me to do, so I did nothing with this message. {_NOTHING_SENT} Please "
    "write it to me again in English and say what you need, for example: 'Send in my hours for last week', "
    "'Move my trip back by a day' or 'I need to open a shared folder'."
)


def told(
    spec: WorkflowSpec[Any, Any] | None,
    route: RouteDecision | None,
    proposal: Proposal[Any, Any] | None,
    error: NodeError | None,
    outcome: Outcome,
) -> str | None:
    """What this outcome tells the employee. None when no text is known to be true of it."""
    if route is None or outcome.action != route.action or _may_have_been_sent(route, error):
        return None
    if route.reason == "record_unresolved" and proposal is None:
        return UNCLEAR_REQUEST
    if text := BY_REASON.get(route.reason):
        return text
    if spec is None:
        return None
    template = spec.message_templates.get((outcome.action, outcome.workflow_state))
    if template is None or proposal is None or route.reason == "internal_failure":
        return None
    brief = spec.brief_builder(route, proposal, outcome.workflow_state)
    try:
        text = template.format(**{slot.slot: slot.phrase for slot in brief.slots})
    except KeyError:  # the facts have no value for a slot
        return None
    return f"{text} The reference is {outcome.receipt_ref}." if outcome.receipt_ref else text


def _may_have_been_sent(route: RouteDecision, error: NodeError | None) -> bool:
    """A failure in `submit` can come after the request went out, so nobody may say that nothing did."""
    return error is not None and error.node == "submit" and route.reason != "confirmed"


def moved_on(record_id: str, state: str) -> str:
    """The message of a record whose state changed after the message was written, before the file was."""
    shown = state.replace("_", " ")
    return (
        f"I worked on your request, and its record is {record_id}. The state of the record has changed since "
        f"then, and it is now: {shown}. Please open the record to see what happens next."
    )
