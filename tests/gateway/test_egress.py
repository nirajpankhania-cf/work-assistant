"""The egress scan on values built by hand. Every name, place and secret here is invented."""

from core.gateway.airlock import Register
from core.gateway.egress import scan

PRIVATE = "Quillfern Lattice"


def _register() -> Register:
    register = Register()
    register.add(PRIVATE)
    return register


# ---------- what the register holds ----------
def test_scan_draft_with_a_private_string_names_its_field() -> None:
    draft = {"week": "2031-03-03", "entries": [{"code": "C-1", "minutes": 60}, {"code": f"see {PRIVATE}"}]}

    assert scan(draft, _register()) == ("entries.1.code",)


def test_scan_draft_with_nothing_private_finds_nothing() -> None:
    assert scan({"entries": [{"code": "C-1", "minutes": 60}], "note": None}, _register()) == ()


def test_scan_text_on_its_own_with_a_private_string_is_a_hit() -> None:
    assert scan(f"About {PRIVATE}.", _register()) == ("text",)


# ---------- what looks like a secret ----------
def test_scan_text_with_an_unregistered_password_is_a_hit() -> None:
    assert scan({"summary": "The password is Heron42lake."}, Register()) == ("summary",)
