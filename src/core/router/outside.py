"""What the served policies say about a request outside the pilot (D-74).

Code reads the headers, which have a fixed form. It does not read the request: a model picks among the
policies listed here (M6, `pick_policy` in core/agents/router.py). No policy ID and no subject is written
here.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from itertools import takewhile

from core.contracts import Id
from core.graph.build import policy_headers

# ---------- the policies ----------
# The whole sentence. "Out of scope for contractors" and "Repairs are out of scope" say something else.
_SCOPE = re.compile(
    r"(?:(?:this policy|it) is )?(?:out of scope|out-of-scope|not in scope|outside (?:the )?scope)"
    r"(?: (?:for|of) (?:the|this) (?:work )?(?:assistant(?: pilot)?|pilot))?\.?",
    re.IGNORECASE,
)
_EVERY_REQUEST = re.compile(
    r"applies to (?:every|all|any|each) requests?"
    r"(?: (?:that )?the (?:work )?assistant (?:handles|receives)(?: for (?:an employee|employees))?)?\.?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _Policy:
    title: str
    header: tuple[str, ...]  # the sentences under the title
    sentences: tuple[str, ...]  # of the text under those


def _sentences(text: str) -> tuple[str, ...]:
    return tuple(each for each in re.split(r"(?<=\.)\s+", " ".join(text.split())) if each)


def _parsed(policy_id: Id, text: str) -> _Policy:
    first, *lines = text.splitlines() or [""]
    under = list(takewhile(str.strip, lines))
    rest = re.sub(r"(?m)^\d+\.\s+", "", "\n".join(lines[len(under) :]))
    return _Policy(first.replace(policy_id, "").lstrip("# "), _sentences("\n".join(under)), _sentences(rest))


def _without_scope(policy_id: Id, policy: _Policy) -> str:
    """The policy as it would stand if it were in scope. Its header is then judged as any other (D-43)."""
    kept = " ".join(each for each in policy.header if not _SCOPE.fullmatch(each))
    return f"# {policy_id} {policy.title}\n{kept}\n"


@dataclass(frozen=True, slots=True)
class OutsidePolicy:
    """A policy that puts a subject outside the pilot, as a reader is shown it."""

    policy_id: Id
    title: str
    text: str  # what it says under its header


@dataclass(frozen=True, slots=True)
class Outside:
    for_every_request: tuple[Id, ...]
    ruling: tuple[OutsidePolicy, ...]


def outside_policies(texts: Mapping[Id, str], on: date) -> Outside:
    policies = {policy_id: _parsed(policy_id, text) for policy_id, text in sorted(texts.items())}
    headers = policy_headers({i: _without_scope(i, policy) for i, policy in policies.items()}, on)
    in_force = {i: policy for i, policy in policies.items() if headers[i].status == "in_force"}
    scoped = {i: policy for i, policy in in_force.items() if any(map(_SCOPE.fullmatch, policy.header))}
    others = {i: policy for i, policy in in_force.items() if i not in scoped}
    general = (i for i, p in others.items() if any(map(_EVERY_REQUEST.fullmatch, p.header)))
    ruling = (OutsidePolicy(i, p.title, " ".join(p.sentences)) for i, p in scoped.items())
    return Outside(tuple(general), tuple(ruling))
