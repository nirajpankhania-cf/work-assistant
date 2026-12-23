"""The reviewed copy of the policies, which core/router/policy.py compares the served ones with (§2.4)."""

from pathlib import Path

from core.contracts import Id

_REVIEWED = Path(__file__).with_name("reviewed_policies")


def reviewed_policies() -> dict[Id, str]:
    """The policies as a person last read them against the rules in this code, with the values left blank."""
    return {path.stem: path.read_text(encoding="utf-8") for path in sorted(_REVIEWED.glob("*.md"))}
