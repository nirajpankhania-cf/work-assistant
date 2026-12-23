"""The checks before the first confirmation (ARCHITECTURE.md §5.6, D-40). Every ID here is made up."""

import contextlib
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

from core.contracts import (
    AmendmentExtras,
    ContractError,
    Draft,
    Entry,
    ITDraft,
    TicketExtras,
    TimesheetDraft,
    TimesheetExtras,
    TravelDraft,
    TripExtras,
    WriteExtras,
)
from core.gateway.airlock import Register
from core.graph.sqlite_store import SqliteGraphStore
from core.guards.preflight import Checked, Refused, check_and_seal, seal
from core.journal import Journal, open_journal
from core.ports.graph_store import Node, TaskGraph
from core.records import TravelOption
from tests.fakes import InMemoryGraphStore

TASK = "T-1"
EMPLOYEE = "E-1"
MONDAY = date(2031, 3, 3)
TIMESHEET = TimesheetDraft(
    employee_id=EMPLOYEE,
    week_start=MONDAY,
    entries=(Entry(day=MONDAY, code="C-1", minutes=60), Entry(day=MONDAY, code="C-2", minutes=30)),
)
UNKNOWN_CODE = TimesheetDraft(
    employee_id=EMPLOYEE,
    week_start=MONDAY,
    entries=(*TIMESHEET.entries, Entry(day=MONDAY, code="C-9", minutes=15)),
)
# An amendment, so the extras are one templated line.
TRIP = TravelDraft(
    employee_id=EMPLOYEE,
    request_id="TR-1",
    option_id="OPT-1",
    estimate_usd=500,
    charge_code="C-1",
    exception=False,
)
TRIP_EXTRAS = AmendmentExtras(justification="Requote of the request")
OPTION = Node(
    id="OPT-1",
    type="Option",
    props={
        "option_id": "OPT-1",
        "outbound": {"depart": "08:00:00", "arrive": "09:00:00"},
        "inbound": {"depart": "17:00:00", "arrive": "18:00:00"},
        "fare_usd": 300,
        "fare_refundable": True,
        "lodging": None,
        "ground_usd": 200,
    },
)
PLANTED = "Dentist at four, bring the x-rays"
# Each is refused by a different check, and each carries the planted string in the field that check reads.
PLANTED_DRAFTS: dict[str, tuple[Draft, WriteExtras]] = {
    "timesheet_code": (
        TimesheetDraft(
            employee_id=EMPLOYEE, week_start=MONDAY, entries=(Entry(day=MONDAY, code=PLANTED, minutes=60),)
        ),
        TimesheetExtras(),
    ),
    "travel_code": (TRIP.model_copy(update={"charge_code": PLANTED}), TRIP_EXTRAS),
    "option": (TRIP.model_copy(update={"option_id": PLANTED}), TRIP_EXTRAS),
    "schema": (
        TimesheetDraft.model_construct(
            workflow="timesheet", employee_id=PLANTED, week_start=MONDAY, entries=()
        ),
        TRIP_EXTRAS,
    ),
}
TICKET = ITDraft(
    employee_id=EMPLOYEE,
    ticket_type="access_request",
    resource_id="RES-1",
    access_level="read",
    queue="Q-1",
    existing_ticket="",
)
# Private text in a field no other check reads. Only the scan can stop these.
PRIVATE_ONLY_THE_SCAN_SEES: dict[str, tuple[Draft, WriteExtras]] = {
    "in_the_draft": (
        TICKET.model_copy(update={"queue": PLANTED}),
        TicketExtras(summary="Access to a resource"),
    ),
    "in_the_extras": (TICKET, TicketExtras(summary=PLANTED)),
}
TUESDAY = MONDAY + timedelta(days=1)
NEXT_MONDAY = MONDAY + timedelta(days=7)
ENTRY = Entry(day=MONDAY, code="C-1", minutes=60)
# Built with model_construct, which skips the contract, as a bug or a loosened contract would.
UNFIT = {
    "week_not_a_monday": TimesheetDraft.model_construct(
        workflow="timesheet",
        employee_id=EMPLOYEE,
        week_start=TUESDAY,
        entries=(Entry(day=TUESDAY, code="C-1", minutes=60),),
    ),
    "entry_outside_the_week": TimesheetDraft.model_construct(
        workflow="timesheet",
        employee_id=EMPLOYEE,
        week_start=MONDAY,
        entries=(Entry(day=NEXT_MONDAY, code="C-1", minutes=60),),
    ),
    "two_entries_for_one_day_and_code": TimesheetDraft.model_construct(
        workflow="timesheet", employee_id=EMPLOYEE, week_start=MONDAY, entries=(ENTRY, ENTRY)
    ),
    "empty_employee": TimesheetDraft.model_construct(
        workflow="timesheet", employee_id="", week_start=MONDAY, entries=(ENTRY,)
    ),
}
# What the contracts refuse today. If one is loosened, the draft is built and the pin below sees it sealed.
CONTRACT_REFUSES: dict[str, tuple[Callable[[], Draft], WriteExtras]] = {
    "week_not_a_monday": (
        lambda: TimesheetDraft(
            employee_id=EMPLOYEE, week_start=TUESDAY, entries=(Entry(day=TUESDAY, code="C-1", minutes=60),)
        ),
        TimesheetExtras(),
    ),
    "entry_outside_the_week": (
        lambda: TimesheetDraft(
            employee_id=EMPLOYEE, week_start=MONDAY, entries=(Entry(day=NEXT_MONDAY, code="C-1", minutes=60),)
        ),
        TimesheetExtras(),
    ),
    "two_entries_for_one_day_and_code": (
        lambda: TimesheetDraft(employee_id=EMPLOYEE, week_start=MONDAY, entries=(ENTRY, ENTRY)),
        TimesheetExtras(),
    ),
    "zero_minutes": (
        lambda: TimesheetDraft(
            employee_id=EMPLOYEE, week_start=MONDAY, entries=(Entry(day=MONDAY, code="C-1", minutes=0),)
        ),
        TimesheetExtras(),
    ),
    "negative_estimate": (lambda: TravelDraft(**{**TRIP.model_dump(), "estimate_usd": -1}), TRIP_EXTRAS),
    "estimate_not_whole_dollars": (
        lambda: TravelDraft(**{**TRIP.model_dump(), "estimate_usd": 500.5}),
        TRIP_EXTRAS,
    ),
    "unknown_field": (lambda: TravelDraft(**{**TRIP.model_dump(), "note": "x"}), TRIP_EXTRAS),
}


def _fare_and_ground(option: TravelOption) -> int:
    """A stand-in for the Travel plug-in's rule. For OPTION it gives 500, the estimate TRIP carries."""
    return option.fare_usd + option.ground_usd


def _graph(*task_nodes: Node) -> TaskGraph:
    """The reference data holds two codes. The task's own scope holds what the test puts there."""
    store = InMemoryGraphStore()
    store.put_reference(Node(id="C-1", type="Code"))
    store.put_reference(Node(id="C-2", type="Code"))
    graph = store.task(TASK, EMPLOYEE)
    for node in task_nodes:
        graph.put_node(node)
    return graph


# ---------- a draft that passes ----------


def test_check_and_seal_draft_passing_every_check_is_sealed_as_seal_alone_would(
    journal: Journal, tmp_path: Path
) -> None:
    with contextlib.closing(open_journal(tmp_path / "other")) as other:
        alone = seal(other.for_drafts(), TASK, TIMESHEET, TimesheetExtras())

    result = check_and_seal(journal.for_drafts(), _graph(), TASK, TIMESHEET, TimesheetExtras(), None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (Checked(sealed=alone), (alone,))


# ---------- codes exist ----------


def test_check_and_seal_timesheet_entry_with_a_code_not_in_the_reference_data_is_refused_unsealed(
    journal: Journal,
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(), TASK, UNKNOWN_CODE, TimesheetExtras(), None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (
        Refused(check="code_exists", field="entries"),
        (),
    )


def test_check_and_seal_travel_draft_with_a_charge_code_not_in_the_reference_data_is_refused_unsealed(
    journal: Journal,
) -> None:
    draft = TRIP.model_copy(update={"charge_code": "C-9"})

    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, draft, TRIP_EXTRAS, None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (
        Refused(check="code_exists", field="charge_code"),
        (),
    )


def test_check_and_seal_charge_code_that_names_a_node_of_another_type_is_refused(journal: Journal) -> None:
    draft = TRIP.model_copy(update={"charge_code": "OPT-1"})

    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, draft, TRIP_EXTRAS, None)

    assert result == Refused(check="code_exists", field="charge_code")


# ---------- the option came from this task's quotes ----------


def test_check_and_seal_travel_draft_whose_option_is_not_in_the_task_graph_is_refused_unsealed(
    journal: Journal,
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(), TASK, TRIP, TRIP_EXTRAS, None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (
        Refused(check="option_quoted", field="option_id"),
        (),
    )


def test_check_and_seal_option_quoted_for_another_task_is_refused_on_the_real_store(
    journal: Journal, tmp_path: Path
) -> None:
    with contextlib.closing(SqliteGraphStore(tmp_path / "graph.sqlite")) as store:
        store.put_reference(Node(id="C-1", type="Code"))
        store.task("T-2", EMPLOYEE).put_node(OPTION)

        result = check_and_seal(
            journal.for_drafts(), store.task(TASK, EMPLOYEE), TASK, TRIP, TRIP_EXTRAS, None
        )

    assert result == Refused(check="option_quoted", field="option_id")


def test_check_and_seal_option_quoted_for_this_task_passes_on_the_real_store(
    journal: Journal, tmp_path: Path
) -> None:
    with contextlib.closing(SqliteGraphStore(tmp_path / "graph.sqlite")) as store:
        store.put_reference(Node(id="C-1", type="Code"))
        store.task(TASK, EMPLOYEE).put_node(OPTION)

        result = check_and_seal(
            journal.for_drafts(), store.task(TASK, EMPLOYEE), TASK, TRIP, TRIP_EXTRAS, _fare_and_ground
        )

    assert isinstance(result, Checked)


# ---------- the estimate is recomputed from the option record ----------


@pytest.mark.parametrize("estimate_usd", [499, 501], ids=["below_the_rule", "above_the_rule"])
def test_check_and_seal_travel_draft_whose_estimate_is_not_the_rule_result_for_its_option_is_refused_unsealed(
    journal: Journal, estimate_usd: int
) -> None:
    draft = TRIP.model_copy(update={"estimate_usd": estimate_usd})

    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, draft, TRIP_EXTRAS, _fare_and_ground)

    assert (result, journal.reader().sealed_drafts(TASK)) == (
        Refused(check="estimate", field="estimate_usd"),
        (),
    )


def test_check_and_seal_travel_draft_with_no_estimate_rule_passed_in_says_the_estimate_check_did_not_run(
    journal: Journal,
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, TRIP, TRIP_EXTRAS, None)

    assert isinstance(result, Checked) and result.not_run == ("estimate",)


def test_check_and_seal_travel_draft_whose_estimate_is_the_rule_result_has_no_check_left_unrun(
    journal: Journal,
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, TRIP, TRIP_EXTRAS, _fare_and_ground)

    assert isinstance(result, Checked) and result.not_run == ()


def test_check_and_seal_travel_draft_whose_option_node_holds_no_option_record_is_refused_unsealed(
    journal: Journal,
) -> None:
    graph = _graph(Node(id="OPT-1", type="Option", props={"option_id": "OPT-1"}))

    result = check_and_seal(journal.for_drafts(), graph, TASK, TRIP, TRIP_EXTRAS, _fare_and_ground)

    assert (result, journal.reader().sealed_drafts(TASK)) == (
        Refused(check="option_quoted", field="option_id"),
        (),
    )


# ---------- schema ----------


@pytest.mark.parametrize("draft", UNFIT.values(), ids=UNFIT.keys())
def test_check_and_seal_draft_built_around_its_contract_is_refused_unsealed(
    journal: Journal, draft: TimesheetDraft
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(), TASK, draft, TimesheetExtras(), None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (Refused(check="schema", field=None), ())


@pytest.mark.parametrize(("build", "extras"), CONTRACT_REFUSES.values(), ids=CONTRACT_REFUSES.keys())
def test_check_and_seal_draft_its_contract_refuses_is_never_sealed(
    journal: Journal, build: Callable[[], Draft], extras: WriteExtras
) -> None:
    with contextlib.suppress(ContractError):
        check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, build(), extras, None)

    assert journal.reader().sealed_drafts(TASK) == ()


def test_check_and_seal_extras_of_another_kind_are_refused_unsealed(journal: Journal) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(), TASK, TIMESHEET, TRIP_EXTRAS, None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (Refused(check="schema", field=None), ())


# ---------- the refusal carries nothing from the draft ----------


@pytest.mark.parametrize(("draft", "extras"), PLANTED_DRAFTS.values(), ids=PLANTED_DRAFTS.keys())
def test_check_and_seal_refusal_of_a_draft_holding_private_text_does_not_repeat_it(
    journal: Journal, draft: Draft, extras: WriteExtras
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, draft, extras, None)

    assert isinstance(result, Refused) and PLANTED not in result.model_dump_json() + repr(result)


def test_refused_field_that_is_not_a_draft_field_name_cannot_be_built() -> None:
    with pytest.raises(ContractError):
        Refused(check="code_exists", field=PLANTED)  # type: ignore[arg-type]


# ---------- the scan (the egress scan is not built: gateway/egress.py, Day 7) ----------


@pytest.mark.xfail(
    strict=True, reason="The egress scan is not built. Preflight has a marked seam for it (D-40)."
)
@pytest.mark.parametrize(
    ("draft", "extras"), PRIVATE_ONLY_THE_SCAN_SEES.values(), ids=PRIVATE_ONLY_THE_SCAN_SEES.keys()
)
def test_check_and_seal_private_text_in_a_draft_or_its_extras_is_refused_unsealed(
    journal: Journal, draft: Draft, extras: WriteExtras
) -> None:
    result = check_and_seal(journal.for_drafts(), _graph(), TASK, draft, extras, None)

    assert (result, journal.reader().sealed_drafts(TASK)) == (Refused(check="scan", field=None), ())


def _holding(private: str) -> Register:
    register = Register()
    register.add(private)
    return register


def test_check_and_seal_registered_string_in_the_extras_is_refused_unsealed(journal: Journal) -> None:
    extras = TicketExtras(summary=f"Access before {PLANTED}")

    result = check_and_seal(journal.for_drafts(), _graph(), TASK, TICKET, extras, None, _holding(PLANTED))

    assert (result, journal.reader().sealed_drafts(TASK)) == (Refused(check="scan", field=None), ())


def test_check_and_seal_password_no_source_held_is_refused(journal: Journal) -> None:
    extras = TicketExtras(summary="The password is Heron42lake.")

    result = check_and_seal(journal.for_drafts(), _graph(), TASK, TICKET, extras, None)

    assert result == Refused(check="scan", field=None)


# ---------- found by review: extras, another option's record, a draft that cannot be written ----------

NEW_TRIP = TRIP.model_copy(update={"request_id": ""})
NEW_TRIP_EXTRAS = TripExtras(
    origin_city="A",
    destination_city="B",
    depart_date=MONDAY,
    return_date=TUESDAY,
    justification="Client meeting",
)
# The mock checks a new trip's option and code on the write route, so each check must hold for one.
NEW_TRIP_REFUSED: dict[str, tuple[TravelDraft, Refused]] = {
    "option_not_quoted": (
        NEW_TRIP.model_copy(update={"option_id": "OPT-9"}),
        Refused(check="option_quoted", field="option_id"),
    ),
    "option_names_a_code": (
        NEW_TRIP.model_copy(update={"option_id": "C-1"}),
        Refused(check="option_quoted", field="option_id"),
    ),
    "unknown_code": (
        NEW_TRIP.model_copy(update={"charge_code": "C-9"}),
        Refused(check="code_exists", field="charge_code"),
    ),
    "estimate_off": (
        NEW_TRIP.model_copy(update={"estimate_usd": 501}),
        Refused(check="estimate", field="estimate_usd"),
    ),
}


def test_check_and_seal_extras_built_around_their_contract_are_refused_unsealed(journal: Journal) -> None:
    extras = TripExtras.model_construct(
        kind="travel_create",
        origin_city="",
        destination_city="B",
        depart_date=MONDAY,
        return_date=TUESDAY,
        justification="Client meeting",
    )

    result = check_and_seal(journal.for_drafts(), _graph(OPTION), TASK, NEW_TRIP, extras, _fare_and_ground)

    assert (result, journal.reader().sealed_drafts(TASK)) == (Refused(check="schema", field=None), ())


def test_check_and_seal_option_node_holding_the_record_of_another_option_is_refused_unsealed(
    journal: Journal,
) -> None:
    other = OPTION.model_copy(update={"props": {**OPTION.props, "option_id": "OPT-2"}})

    result = check_and_seal(journal.for_drafts(), _graph(other), TASK, TRIP, TRIP_EXTRAS, _fare_and_ground)

    assert (result, journal.reader().sealed_drafts(TASK)) == (
        Refused(check="option_quoted", field="option_id"),
        (),
    )


def test_check_and_seal_draft_that_cannot_be_written_as_json_is_refused_not_raised(journal: Journal) -> None:
    draft = TimesheetDraft.model_construct(
        workflow="timesheet", employee_id="E\ud800", week_start=MONDAY, entries=(ENTRY,)
    )

    result = check_and_seal(journal.for_drafts(), _graph(), TASK, draft, TimesheetExtras(), None)

    assert result == Refused(check="schema", field=None)


@pytest.mark.parametrize(("draft", "refusal"), NEW_TRIP_REFUSED.values(), ids=NEW_TRIP_REFUSED.keys())
def test_check_and_seal_new_trip_is_held_to_the_same_checks_as_an_amendment(
    journal: Journal, draft: TravelDraft, refusal: Refused
) -> None:
    result = check_and_seal(
        journal.for_drafts(), _graph(OPTION), TASK, draft, NEW_TRIP_EXTRAS, _fare_and_ground
    )

    assert (result, journal.reader().sealed_drafts(TASK)) == (refusal, ())


def test_check_and_seal_unknown_code_in_the_first_of_several_entries_is_refused(journal: Journal) -> None:
    draft = TimesheetDraft(
        employee_id=EMPLOYEE,
        week_start=MONDAY,
        entries=(Entry(day=MONDAY, code="A-UNKNOWN", minutes=15), *TIMESHEET.entries),
    )

    result = check_and_seal(journal.for_drafts(), _graph(), TASK, draft, TimesheetExtras(), None)

    assert result == Refused(check="code_exists", field="entries")


def test_check_and_seal_option_record_held_by_a_node_of_another_type_is_refused(journal: Journal) -> None:
    graph = _graph(Node(id="OPT-1", type="Itinerary", props=OPTION.props))

    result = check_and_seal(journal.for_drafts(), graph, TASK, TRIP, TRIP_EXTRAS, _fare_and_ground)

    assert result == Refused(check="option_quoted", field="option_id")
