"""The local citation rule (ARCHITECTURE.md §6.2) on hand-built nodes. Every ID and text here is invented."""

import json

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


# ---------- a source with a cut in it ----------
def _preference(text: str) -> Node:
    record = {"source_id": "PREF-9", "employee_id": EMPLOYEE, "text": text}
    return Node(id="PREF-9", type="Preference", props=dict(record), raw=json.dumps(record, sort_keys=True))


def _quotes(*rows: CitationRow, node: Node) -> list[str]:
    return [citation.quote for citation in _check(list(rows), node).citations]


def test_check_whole_record_with_a_cut_is_quoted_by_its_sentences_further_away() -> None:
    wishes = _preference(
        "I like:\n- a quiet harbour room.\n- an aisle seat.\n- rail for a short trip.\n"
        "- My lounge PIN is [withheld]."
    )

    quotes = _quotes(_row("PREF-9", None), node=wishes)

    assert quotes == [r"I like:\n- a quiet harbour room.\n- an aisle seat."]


ANSWER_TEXT = 'It is for the "Marrow Lane" job.\nI am at the pier all day.\nMy password is [withheld].'
ANSWER = Node(id="ANS-7", type="Answer", props={"text": ANSWER_TEXT}, raw=ANSWER_TEXT)


def test_check_whole_answer_with_a_cut_is_quoted_by_its_sentences_further_away() -> None:
    assert _quotes(_row("ANS-7", None), node=ANSWER) == ['It is for the "Marrow Lane" job.']


def test_check_source_with_words_on_both_sides_of_a_cut_is_quoted_by_the_longer_side() -> None:
    text = (
        "Rail is fine by me. I am at the pier. My PIN is [withheld]. "
        "I am away on Friday. Charge all of it to the harbour survey."
    )
    answer = Node(id="ANS-7", type="Answer", props={"text": text}, raw=text)

    assert _quotes(_row("ANS-7", None), node=answer) == ["Charge all of it to the harbour survey."]


def test_check_source_with_a_cut_in_its_only_sentence_is_dropped() -> None:
    # The words beside a cut can be the rest of the secret.
    text = "Charge the harbour job, my password is [withheld] by the way"
    answer = Node(id="ANS-7", type="Answer", props={"text": text}, raw=text)

    assert _quotes(_row("ANS-7", None), node=answer) == []


def test_check_sentence_beside_a_cut_does_not_end_at_a_decimal_point() -> None:
    # If it did, "I was at the pier for 4." would be the sentence beside the cut, and the first one quoted.
    text = "I like a quiet harbour room. I was at the pier for 4.5 hours in all, code [withheld]."
    note = Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))

    assert _quotes(_row("NOTE-8", None), node=note) == []


def test_check_event_with_a_cut_in_its_place_is_quoted_by_its_title_not_by_an_address() -> None:
    record = {
        "event_id": "EV-7",
        "employee_id": EMPLOYEE,
        "title": "Harbour survey review",
        "location": "Pier, code [withheld]",
        "attendees": ["a.very.long.name@harbour-survey.example"],
    }
    event = Node(
        id="EV-7", type="CalendarEvent", props={"private": False}, raw=json.dumps(record, sort_keys=True)
    )

    assert _quotes(_row("EV-7", None), node=event) == ["Harbour survey review"]


def _checked_beside_a_private_string(text: str) -> Checked:
    register = Register()
    register.add("Quillfern Lattice")
    node = Node(id="ANS-7", type="Answer", props={"text": text}, raw=text)
    rows = [_row("ANS-7", None)]
    return check(rows, {"ANS-7": node}, task_id=TASK, employee_id=EMPLOYEE, required=(), register=register)


def test_check_part_of_a_cut_source_with_a_private_string_gives_way_to_a_clean_part() -> None:
    checked = _checked_beside_a_private_string(
        "On Friday I am at Quillfern Lattice. I go by rail. It is a short trip. My PIN is [withheld]. "
        "I am away on Monday. Use the harbour code."
    )

    assert [c.quote for c in checked.citations] == ["Use the harbour code."]


def test_check_cut_source_with_no_clean_part_is_dropped() -> None:
    checked = _checked_beside_a_private_string("Rail. My PIN: [withheld].")

    assert (checked.citations, [d.reason for d in checked.dropped]) == ((), ["not_in_source"])


def test_check_quote_with_no_clean_sentence_of_its_own_gives_way_to_the_rest_of_its_source() -> None:
    text = (
        "I filed the survey for six hours. I had lunch at noon. Tue: 3h survey, code [withheld] at the pier."
    )
    note = Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))

    quotes = _quotes(_row("NOTE-8", "3h survey, code [withheld] at the pier"), node=note)

    assert quotes == ["I filed the survey for six hours."]


def test_check_quote_across_a_cut_is_quoted_by_its_own_sentence_before_a_longer_one() -> None:
    text = (
        "I filed the whole survey for the port on Tuesday. I was at the harbour. I went home by rail. "
        "My PIN is [withheld]."
    )
    note = Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))

    quotes = _quotes(
        _row("NOTE-8", "I was at the harbour. I went home by rail. My PIN is [withheld]"), node=note
    )

    assert quotes == ["I was at the harbour."]


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        (
            "I was at the harbour. I went home by rail. My PIN is [withheld].",
            "I was at the harbour. I went home by rail. My PIN is [withheld",
        ),
        (
            "My PIN is [withheld]. I went home by rail. I was at the harbour.",
            "withheld]. I went home by rail. I was at the harbour.",
        ),
    ],
    ids=["ends_in_the_marker", "starts_in_the_marker"],
)
def test_check_quote_with_a_piece_of_the_marker_is_treated_as_one_with_a_cut(text: str, quote: str) -> None:
    # The checker holds the text as it was written, so it finds no piece of the marker in it.
    note = Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))

    assert _quotes(_row("NOTE-8", quote), node=note) == ["I was at the harbour."]


def test_check_sentence_beside_a_cut_in_the_source_but_not_in_the_quote_is_left_out() -> None:
    # The quote holds the second cut only. The words after the first one are still beside a cut.
    text = "My PIN is [withheld]. It used to be 558203. I go by rail. It is late. My code is [withheld]."
    note = Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))

    quotes = _quotes(
        _row("NOTE-8", "It used to be 558203. I go by rail. It is late. My code is [withheld]"), node=note
    )

    assert quotes == []


def test_check_quote_with_a_clean_sentence_too_short_to_quote_gives_way_to_the_rest_of_its_source() -> None:
    text = "I filed the survey for six hours. Rail is fine. I go home at noon. My PIN is [withheld]."
    note = Node(id="NOTE-8", type="Note", props={"text": text}, raw=json.dumps({"text": text}))

    quotes = _quotes(_row("NOTE-8", "Rail is fine. I go home at noon. My PIN is [withheld]"), node=note)

    assert quotes == ["I filed the survey for six hours. Rail is fine."]


def test_check_numbered_list_with_a_cut_in_one_item_is_quoted_by_an_item_further_away() -> None:
    text = "1) a quiet harbour room\n2) an aisle seat please\n3) My PIN is [withheld]"
    answer = Node(id="ANS-7", type="Answer", props={"text": text}, raw=text)

    assert _quotes(_row("ANS-7", None), node=answer) == ["1) a quiet harbour room"]


def test_check_whole_message_with_a_cut_is_quoted_from_its_text_not_from_fields_we_added() -> None:
    # The gateway adds `author_role` to the record, so the service's own record does not hold its JSON text.
    text = "It fell over on Thursday. I need it for Friday. My PIN is [withheld]."
    record = {"author_role": "employee", "employee_id": EMPLOYEE, "msg_id": "MSG-8", "text": text}
    own = Node(id="MSG-8", type="Message", props=dict(record), raw=json.dumps(record, sort_keys=True))

    assert _quotes(_row("MSG-8", None), node=own) == ["It fell over on Thursday."]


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
