"""The local citation rule (ARCHITECTURE.md §6.2) on hand-built nodes. Every ID and text here is invented."""

import json
from collections.abc import Callable

import pytest

from core.contracts import Citation
from core.gateway.airlock import Register
from core.guards.citations import Checked, Dropped, check
from core.ports.graph_store import CitationRow, Node, NodeType

EMPLOYEE = "E-T100"
TASK = "T-100"
NOTE_TEXT = "Tuesday: four hours on the harbour survey, then two hours of filing."
NOTE = Node(
    id="NOTE-1",
    type="Note",
    props={"text": NOTE_TEXT, "author_role": "employee"},
    raw=json.dumps({"note_id": "NOTE-1", "employee_id": EMPLOYEE, "text": NOTE_TEXT}, sort_keys=True),
)


def _row(source_id: str, quote: str | None, claim: str = "Four hours went to the survey.") -> CitationRow:
    return CitationRow(decision_id="DEC-1", claim=claim, source_id=source_id, quote=quote)


def _check(rows: list[CitationRow], *nodes: Node, required: tuple[frozenset[NodeType], ...] = ()) -> Checked:
    return check(rows, {n.id: n for n in nodes}, task_id=TASK, employee_id=EMPLOYEE, required=required)


# ---------- the quote ----------
def test_check_quote_inside_source_is_kept() -> None:
    row = _row("NOTE-1", "four hours on the harbour survey")

    checked = _check([row], NOTE)

    assert checked.citations == (Citation(claim=row.claim, source_id="NOTE-1", quote=row.quote or ""),)


def test_check_quote_one_character_off_is_dropped_as_not_in_source() -> None:
    row = _row("NOTE-1", "four hours on the harbour surveys")

    checked = _check([row], NOTE)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="NOTE-1", reason="not_in_source"),)


def test_check_quote_of_fourteen_characters_is_dropped_as_short() -> None:
    row = _row("NOTE-1", "harbour survey")

    checked = _check([row], NOTE)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="NOTE-1", reason="short_quote"),)


def test_check_short_quote_padded_with_spaces_is_dropped_as_short() -> None:
    row = _row("NOTE-1", " harbour survey")  # 15 characters, 14 after strip, and in the source as written

    checked = _check([row], NOTE)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="NOTE-1", reason="short_quote"),)


def test_check_quote_of_exactly_fifteen_characters_is_kept() -> None:
    row = _row("NOTE-1", "harbour survey,")

    checked = _check([row], NOTE)

    assert [c.quote for c in checked.citations] == ["harbour survey,"]


def test_check_blank_claim_is_dropped_as_empty_claim() -> None:
    row = _row("NOTE-1", "four hours on the harbour survey", claim="   ")

    checked = _check([row], NOTE)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="NOTE-1", reason="empty_claim"),)


# ---------- reach ----------
def test_check_source_outside_task_graph_is_dropped_as_unreachable() -> None:
    row = _row("NOTE-OTHER-TASK", "four hours on the harbour survey")

    checked = _check([row], NOTE)

    assert checked.dropped == (
        Dropped(decision_id="DEC-1", source_id="NOTE-OTHER-TASK", reason="unreachable"),
    )


def test_check_answer_given_on_another_task_is_dropped_as_unreachable() -> None:
    text = "Charge the harbour survey hours to the second code."
    answer = Node(
        id="ANS-9",
        type="Answer",
        props={"text": text},
        raw=json.dumps({"answer_id": "ANS-9", "task_id": "T-OTHER", "text": text}, sort_keys=True),
    )

    checked = _check([_row("ANS-9", "harbour survey hours")], answer)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="ANS-9", reason="unreachable"),)


def test_check_another_employees_note_is_dropped_as_unreachable() -> None:
    others = NOTE.model_copy(update={"raw": NOTE.raw.replace(EMPLOYEE, "E-T200") if NOTE.raw else None})

    checked = _check([_row("NOTE-1", "four hours on the harbour survey")], others)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="NOTE-1", reason="unreachable"),)


def test_check_another_employee_node_is_dropped_as_unreachable_by_its_id() -> None:
    # The raw names no employee, so only the node's own ID can stop it, as the checker keys employees by ID.
    colleague = Node(id="E-T200", type="Employee", raw='{"name": "Harbour Survey Colleague"}')

    checked = _check([_row("E-T200", "Harbour Survey Colleague")], colleague)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="E-T200", reason="unreachable"),)


# ---------- a row with no quote ----------
RESOURCE = Node(
    id="RES-9",
    type="Resource",
    props={"resource_id": "RES-9", "name": "Harbour survey archive"},
    raw=json.dumps({"resource_id": "RES-9", "name": "Harbour survey archive"}, sort_keys=True),
)


def test_check_row_without_quote_quotes_the_records_raw_text() -> None:
    checked = _check([_row("RES-9", None)], RESOURCE)

    assert [c.quote for c in checked.citations] == [RESOURCE.raw]


def test_check_preference_quote_from_its_text_alone_is_dropped_as_not_in_source() -> None:
    # The raw text escapes the newline, so a span across it is only in the text property.
    text = "Seat preferences:\n- an aisle seat on the harbour ferry"
    preference = Node(
        id="PREF-9",
        type="Preference",
        props={"source_id": "PREF-9", "text": text},
        raw=json.dumps({"source_id": "PREF-9", "employee_id": EMPLOYEE, "text": text}, sort_keys=True),
    )

    checked = _check([_row("PREF-9", "preferences:\n- an aisle")], preference)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="PREF-9", reason="not_in_source"),)


def test_check_policy_quote_from_its_text_is_kept() -> None:
    policy = Node(
        id="POL-9", type="Policy", raw="# POL-9 Harbour work\n1. Survey hours are billable to the client."
    )

    checked = _check([_row("POL-9", "Survey hours are billable")], policy)

    assert [c.source_id for c in checked.citations] == ["POL-9"]


def test_check_the_tasks_own_task_node_is_dropped_as_unreachable() -> None:
    # The checker offers no task as a source, though the task graph holds this one with its raw text.
    utterance = "Please log my harbour survey hours for this week."
    record = {"task_id": TASK, "employee_id": EMPLOYEE, "utterance": utterance}
    task = Node(id=TASK, type="Task", props=dict(record), raw=json.dumps(record, sort_keys=True))

    checked = _check([_row(TASK, "log my harbour survey hours")], task)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id=TASK, reason="unreachable"),)


# ---------- never quoted ----------
# Each node below still carries its raw text, so only its type and properties can stop the quote (§5.4).
EVENT_RECORD = {
    "event_id": "EV-9",
    "employee_id": EMPLOYEE,
    "title": "Clinic visit about my knee",
    "private": True,
}
PRIVATE_EVENT = Node(
    id="EV-9", type="CalendarEvent", props={"private": True}, raw=json.dumps(EVENT_RECORD, sort_keys=True)
)


@pytest.mark.parametrize("quote", ["Clinic visit about my knee", None], ids=["quoted", "whole-record"])
def test_check_private_event_is_dropped_as_never_quoted(quote: str | None) -> None:
    checked = _check([_row("EV-9", quote)], PRIVATE_EVENT)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="EV-9", reason="never_quoted"),)


MESSAGE_TEXT = "Your harbour survey slot moved to Thursday, sorry for the short notice."
THIRD_PARTY_MESSAGE = Node(
    id="MSG-9",
    type="Message",
    props={"text": MESSAGE_TEXT, "author_role": "third_party"},
    raw=json.dumps({"msg_id": "MSG-9", "employee_id": EMPLOYEE, "text": MESSAGE_TEXT}, sort_keys=True),
)


@pytest.mark.parametrize("quote", ["survey slot moved to Thursday", None], ids=["quoted", "whole-record"])
def test_check_third_party_message_is_dropped_as_never_quoted(quote: str | None) -> None:
    checked = _check([_row("MSG-9", quote)], THIRD_PARTY_MESSAGE)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="MSG-9", reason="never_quoted"),)


def test_check_message_without_author_role_is_dropped_as_never_quoted() -> None:
    unmarked = THIRD_PARTY_MESSAGE.model_copy(update={"props": {"text": MESSAGE_TEXT}})

    checked = _check([_row("MSG-9", "survey slot moved to Thursday")], unmarked)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="MSG-9", reason="never_quoted"),)


def test_check_node_without_raw_text_is_dropped_as_never_quoted() -> None:
    stripped = NOTE.model_copy(update={"raw": None})

    checked = _check([_row("NOTE-1", "four hours on the harbour survey")], stripped)

    assert checked.dropped == (Dropped(decision_id="DEC-1", source_id="NOTE-1", reason="never_quoted"),)


def test_check_employees_own_message_is_kept() -> None:
    own = THIRD_PARTY_MESSAGE.model_copy(update={"props": {"text": MESSAGE_TEXT, "author_role": "employee"}})

    checked = _check([_row("MSG-9", "survey slot moved to Thursday")], own)

    assert [c.source_id for c in checked.citations] == ["MSG-9"]


# ---------- the egress scan ----------
PLANTED_SECRET = "vault passphrase is Kelp-Otter-4417"
SECRET_TEXT = f"Survey kit is in locker 3; {PLANTED_SECRET}, do not share."
SECRET_NOTE = Node(
    id="NOTE-7",
    type="Note",
    props={"text": SECRET_TEXT, "author_role": "employee"},
    raw=json.dumps({"note_id": "NOTE-7", "employee_id": EMPLOYEE, "text": SECRET_TEXT}, sort_keys=True),
)


def test_check_whole_record_quote_with_planted_secret_is_not_returned() -> None:
    checked = _check([_row("NOTE-7", None)], SECRET_NOTE)

    assert [c for c in checked.citations if PLANTED_SECRET in c.quote] == []


def _checked_with(private: str, *rows: CitationRow) -> Checked:
    register = Register()
    register.add(private)
    sources = {node.id: node for node in (NOTE, PASSWORD_POLICY)}
    return check(rows, sources, task_id=TASK, employee_id=EMPLOYEE, required=(), register=register)


PASSWORD_POLICY = Node(id="POL-3", type="Policy", raw="# POL-3\n1. The password is Heron42lake in examples.")


def test_check_quote_with_a_registered_string_is_dropped() -> None:
    checked = _checked_with("harbour survey", _row("NOTE-1", None), _row("NOTE-1", "two hours of filing"))

    assert ([c.quote for c in checked.citations], [d.reason for d in checked.dropped]) == (
        ["two hours of filing"],
        ["never_quoted"],
    )


def test_check_claim_with_a_registered_string_is_dropped() -> None:
    checked = _checked_with("Quillfern Lattice", _row("POL-3", None, claim="Held at Quillfern Lattice."))

    assert (checked.citations, [d.reason for d in checked.dropped]) == ((), ["never_quoted"])


def test_check_policy_clause_about_passwords_is_still_cited() -> None:
    checked = _checked_with("Quillfern Lattice", _row("POL-3", None))

    assert [c.source_id for c in checked.citations] == ["POL-3"]


# ---------- a source that M9 did not read ----------
UNREAD_TEXT = (
    'Four hours at the pier,\nthen "filing" for two.'  # a record's JSON escapes the quotes and the line
)


def _holding(kind: NodeType, props: tuple[str, ...], **fields: object) -> Node:
    """A record as the builder stores it: all of it in the raw text, and in the props what the shape keeps."""
    record = {"id": "SRC-1", "employee_id": EMPLOYEE, **fields}
    kept = {name: record[name] for name in props}
    return Node(id="SRC-1", type=kind, props=kept, raw=json.dumps(record, sort_keys=True))  # type: ignore[arg-type]


UNREAD_SOURCES = {
    "a note": _holding("Note", ("text",), text=UNREAD_TEXT),
    "an own message": _holding(
        "Message", ("text", "author_role"), text=UNREAD_TEXT, subject="Pier hours", author_role="employee"
    ),
    "the subject of a message": _holding(
        "Message",
        ("text", "author_role"),
        text="At the pier for hours.",
        subject=UNREAD_TEXT,
        author_role="employee",
    ),
    "a preference": _holding("Preference", ("text",), text=UNREAD_TEXT),
    "the title of an event": _holding("CalendarEvent", ("title",), title=UNREAD_TEXT, private=False),
    "a comment on a ticket": _holding("Ticket", (), updates=[{"text": UNREAD_TEXT}]),
    "an answer": Node(id="SRC-1", type="Answer", props={"text": UNREAD_TEXT}, raw=UNREAD_TEXT),
}
UNREAD_QUOTES = {
    "the whole record": None,
    "words of the text": "Four hours at the pier",
    "words of the record": '"SRC-1", "',
}


def _check_unread(node: Node, quote: str | None, unread: str = UNREAD_TEXT) -> Checked:
    register = Register()
    register.mark_reading(unread, was_read=False)
    row = _row(node.id, quote)
    return check([row], {node.id: node}, task_id=TASK, employee_id=EMPLOYEE, required=(), register=register)


@pytest.mark.parametrize("quote", UNREAD_QUOTES.values(), ids=UNREAD_QUOTES)
@pytest.mark.parametrize("node", UNREAD_SOURCES.values(), ids=UNREAD_SOURCES)
def test_check_source_with_a_text_that_was_not_read_is_dropped(node: Node, quote: str | None) -> None:
    checked = _check_unread(node, quote)

    assert (checked.citations, [d.reason for d in checked.dropped]) == ((), ["not_read"])


@pytest.mark.parametrize("node", UNREAD_SOURCES.values(), ids=UNREAD_SOURCES)
def test_check_source_whose_texts_were_all_read_is_kept(node: Node) -> None:
    checked = _check_unread(node, None, unread="Lunch at noon.")

    assert [c.source_id for c in checked.citations] == ["SRC-1"]


# ---------- a source with a cut in it ----------
def _note(text: str) -> Node:
    return Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))


def _preference(text: str) -> Node:
    record = {"source_id": "PREF-9", "employee_id": EMPLOYEE, "text": text}
    return Node(id="PREF-9", type="Preference", props=dict(record), raw=json.dumps(record, sort_keys=True))


@pytest.mark.parametrize(
    "node",
    [_note("I like rail. PIN [withheld]."), _preference("I like rail. PIN [withheld].")],
    ids=["note", "record"],
)
def test_check_source_with_a_cut_and_no_quote_that_a_reader_picked_is_dropped(node: Node) -> None:
    checked = _check([_row(node.id, None)], node)

    assert (checked.citations, [d.reason for d in checked.dropped]) == ((), ["not_in_source"])


@pytest.mark.parametrize(
    "quote",
    [
        "code [withheld]. I filed for six hours",
        "I was at the pier, code [withheld",
        "ithheld]. I filed for six hours",
    ],
    ids=["across_the_marker", "ends_in_the_marker", "starts_in_the_marker"],
)
def test_check_quote_with_any_part_of_a_marker_is_dropped(quote: str) -> None:
    # The checker holds the text as it was written, so it finds no part of the marker in it.
    note = _note("I was at the pier, code [withheld]. I filed for six hours.")

    assert _check([_row("NOTE-8", quote)], note).citations == ()


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("My passphrase is [withheld] harbour lantern of the sea", "harbour lantern of the sea"),
        ("Blue harbour lantern [withheld] is my password", "Blue harbour lantern"),
        ("My passphrase is [withheld]\nharbour lantern of the sea", "harbour lantern of the sea"),
    ],
    ids=["after_a_cut", "before_a_cut", "on_the_line_after_a_cut"],
)
@pytest.mark.parametrize("source", [_note, _preference], ids=["note", "record"])
def test_check_quote_that_touches_a_cut_is_dropped(
    text: str, quote: str, source: Callable[[str], Node]
) -> None:
    # What stands right beside a cut is most often the rest of the secret.
    node = source(text)

    assert _check([_row(node.id, quote)], node).citations == ()


@pytest.mark.parametrize("source", [_note, _preference], ids=["note", "record"])
def test_check_quote_that_a_reader_picked_away_from_a_cut_is_kept(source: Callable[[str], Node]) -> None:
    node = source("No flights before 07:00.\nMy PIN is [withheld].")

    checked = _check([_row(node.id, "No flights before 07:00")], node)

    assert [c.quote for c in checked.citations] == ["No flights before 07:00"]


def test_check_quote_that_stands_once_beside_a_cut_and_once_away_from_it_is_kept() -> None:
    note = _note("3h of filing today [withheld]. On Friday: 3h of filing today, and post.")

    checked = _check([_row("NOTE-8", "3h of filing today")], note)

    assert [c.quote for c in checked.citations] == ["3h of filing today"]


# ---------- required evidence ----------
POLICY = Node(
    id="POL-9", type="Policy", raw="# POL-9 Harbour work\n1. Survey hours are billable to the client."
)
REQUIRED: tuple[frozenset[NodeType], ...] = (frozenset({"Policy", "Answer"}), frozenset({"Note", "Message"}))


def test_check_required_group_with_only_a_dropped_citation_is_reported_as_gap() -> None:
    rows = [_row("NOTE-1", "four hours on the harbour survey"), _row("POL-9", "Survey hours")]

    checked = _check(rows, NOTE, POLICY, required=REQUIRED)

    assert checked.gaps == (("Answer", "Policy"),)


def test_check_with_a_coverage_gap_still_returns_kept_citations() -> None:
    rows = [_row("NOTE-1", "four hours on the harbour survey")]

    checked = _check(rows, NOTE, required=REQUIRED)

    assert [c.source_id for c in checked.citations] == ["NOTE-1"]
