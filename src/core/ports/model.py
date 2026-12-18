"""Model calls, by role (ARCHITECTURE.md §2.4, §8.1). No model or deployment name appears on this side.

The fallback ladder is behind this port. A caller sees a valid reply or one ModelFailure.

Output shapes must be flat. Measured on 2026-12-16: all three reader deployments refuse `oneOf` (a
discriminated union) and `minimum` or `maximum` on an integer. They accept enums, null, dates, patterns,
minimum lengths and nested lists. They refuse a forced tool choice, so the adapter sends a JSON schema.
"""

from typing import Literal, Protocol

from core.contracts import Count, Shape, Text

Role = Literal["reader.small", "reader.mid", "reader.large", "writer", "checker"]
CallId = Literal["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M11", "M12", "M13", "M14"]
# `not_configured` is for a person to fix: the sign-in is refused or missing, or a deployment does not exist.
FailureKind = Literal[
    "timeout", "throttled", "server_error", "bad_schema", "content_filter", "not_configured", "skipped"
]


class ModelCall(Shape):
    call_id: CallId
    role: Role
    prompt_version: Text
    input: Text  # the text to read. The instructions belong to the call ID and the prompt version.


class ModelReply[OutputT: Shape](Shape):
    output: OutputT
    model: Text  # the deployment that answered, for the trace and the cost
    input_tokens: Count
    output_tokens: Count


class ModelFailure(Exception):
    """No rung of the ladder answered. It is not evidence: never read it as "nothing found"."""

    def __init__(self, call_id: CallId, kind: FailureKind) -> None:
        super().__init__(f"{call_id}: {kind}")
        self.call_id, self.kind = call_id, kind


class ModelPort(Protocol):
    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        """Raises ModelFailure."""
