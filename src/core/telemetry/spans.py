"""The kinds of span and the attributes each may hold (ARCHITECTURE.md §7.2). Anything else is dropped.

Names without the `assistant.` prefix are OpenInference names, which Phoenix understands.

A `decision` span is written in one case only: a finding turned a request for access into the report of a
fault, which no other line shows (D-89). Any other would repeat the evidence graph. A `message` span is never
written: it belongs to the writing model, which is not built.
"""

from collections.abc import Mapping
from typing import Literal

SpanKind = Literal["task", "node", "http", "model", "guard", "fallback", "decision", "message"]
EventName = Literal[
    "route_changed",
    "withheld",
    "quarantined",
    "coverage_gap",
    "citation_dropped",
    "unknown_field",  # a warning: the service sent a field that core/records.py does not know
    "hash_mismatch",
]

_COMMON = frozenset(
    {"openinference.span.kind", "session.id", "assistant.task_id", "assistant.agent", "assistant.error_kind"}
)

ALLOWED: Mapping[SpanKind, frozenset[str]] = {
    "task": _COMMON
    | {
        "assistant.workflow",
        "assistant.action",
        "assistant.reason",
        "assistant.workflow_state",
        "assistant.receipt_ref",
        "assistant.run_attempt",
    },
    "node": _COMMON
    | {
        "assistant.node",
        "assistant.route_before",
        "assistant.route_after",
        "assistant.finding_id",
        "assistant.finding_kind",
    },
    "http": _COMMON
    | {
        "http.request.method",
        "http.route",
        "http.response.status_code",
        "assistant.x_client",
        "assistant.retries",
        "assistant.record_type",  # with the field, for an unknown_field warning
        "assistant.field",
    },
    "model": _COMMON
    | {
        "llm.model_name",
        "llm.token_count.prompt",
        "llm.token_count.completion",
        "assistant.call_id",
        "assistant.role",
        "assistant.prompt_version",
        "assistant.cost_usd",
        "assistant.output",  # the parsed shape, scrubbed
        "assistant.source_ids",  # in place of the text that was read
    },
    "guard": _COMMON | {"assistant.guard", "assistant.passed", "assistant.rule"},
    "fallback": _COMMON | {"assistant.fallback_id", "assistant.rung"},
    "decision": _COMMON
    | {
        "assistant.route_before",
        "assistant.route_after",
        "assistant.finding_id",
        "assistant.rule",
        "assistant.source_ids",
    },
    "message": _COMMON
    | {
        "assistant.brief",  # clean by construction (§5.7)
        "assistant.message",
        "assistant.message_source",
        "assistant.failed_checks",
        "assistant.attempts",
    },
}
