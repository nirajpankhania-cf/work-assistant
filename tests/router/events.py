"""One example of everything that can have happened to a task when it is routed, with the reason it gives."""

from typing import Any

from core.agents.liaison import BudgetReached, Closed, NotShown, SecondDraftRefused
from core.contracts import Declined, HashMismatch, NodeError, WriteResult
from core.guards.preflight import Refused
from core.write_boundary import Refusal

EVENTS: dict[str, tuple[Any, Any]] = {
    "declined_not_ready": (Declined(sealed_id="S-1", reading="not_ready"), "not_ready"),
    "declined_a_field": (Declined(sealed_id="S-1", reading="field_wrong", fields=("queue",)), "declined"),
    "declined_private_detail": (Declined(sealed_id="S-1", reading="private_detail"), "declined"),
    "declined_unknown": (Declined(sealed_id="S-1", reading="unknown"), "declined"),
    "second_draft_refused": (SecondDraftRefused(sealed_id="S-1", reason="no_field_named"), "declined"),
    "questions_spent": (BudgetReached(budget="questions"), "budget_spent"),
    "confirmations_spent": (BudgetReached(budget="confirmations"), "budget_spent"),
    "service_cap": (Closed(kind="cap_reached"), "budget_spent"),
    "no_response": (Closed(kind="no_response"), "dependency_down"),
    "draft_not_shown": (NotShown(sealed_id="S-1"), "internal_failure"),
    "draft_failed_a_check": (Refused(check="estimate", field="estimate_usd"), "internal_failure"),
    "node_dependency_down": (NodeError(node="gather", kind="dependency_down"), "dependency_down"),
    "node_timeout": (NodeError(node="gather", kind="timeout"), "time_limit"),
    "node_bad_shape": (NodeError(node="gather", kind="bad_shape"), "internal_failure"),
    "node_refused": (NodeError(node="gather", kind="refused"), "internal_failure"),
    "node_bug": (NodeError(node="gather", kind="bug"), "internal_failure"),
}
WITHHOLDS = Declined(sealed_id="S-1", reading="withholds")
MISMATCH = HashMismatch(sealed_id="S-1", confirmation_id="C-1", sealed_hash="a" * 64, service_hash="b" * 64)
LANDED = [
    WriteResult(status="written", record_id="K-9", state="open"),
    WriteResult(status="recovered", record_id="K-9", state="open"),
]
NOT_LANDED: dict[str, tuple[Any, Any]] = {
    "uncertain": (WriteResult(status="uncertain"), "write_uncertain"),
    "writes_disabled": (Refusal(reason="writes_disabled"), "writes_disabled"),
    "journal_takes_no_writes": (Refusal(reason="no_writes"), "writes_disabled"),
    "hash_mismatch": (Refusal(reason="hash_mismatch"), "hash_mismatch"),
    "listing_unavailable": (Refusal(reason="listing_unavailable"), "dependency_down"),
    "quotes_unavailable": (Refusal(reason="quotes_unavailable"), "dependency_down"),
    "not_confirmed": (Refusal(reason="not_confirmed"), "internal_failure"),
    "write_refused": (Refusal(reason="write_refused"), "internal_failure"),
    "refused_without_a_reason": (WriteResult(status="refused"), "internal_failure"),
}
