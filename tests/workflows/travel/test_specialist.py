"""The Travel agent over a real graph store and an invented fare engine."""

import json
from datetime import time
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import Node, TaskCitations, TaskGraph
from core.ports.service import ServiceFailure
from core.router.decide import decide
from tests.workflows.travel.world import NOTE, POLICY, Service, frame, option, request, store_with
from workflows.travel.evidence import Found, leave
from workflows.travel.rows import ROWS
from workflows.travel.specialist import specialist

NOTHING_STATED = c.Preferences(source_id="PREF-7", prefer_refundable=False)
FOUND = Found(
    event_id="EV-1", city_id="C-Q", client_ids=("CL-O",), preference_id="PREF-7", preferences=NOTHING_STATED
)
CHEAP, DEAR, OVER = option("OPT-CHEAP", 300), option("OPT-DEAR", 400), option("OPT-OVER", 501)


class Desk:
    """Runs the specialist over one graph, and keeps the graph and the waits for a test to read."""

    def __init__(self, folder: Path) -> None:
        self._folder, self.waits = folder, list[int]()
        self.graph: TaskGraph

    def propose(
        self,
        service: Service,
        found: Found = FOUND,
        projects: tuple[str, ...] = ("Alder",),
        answer: str | None = None,
        note: str | None = None,
    ) -> Any:
        with store_with(self._folder, projects=projects, requests=service.requests) as graph:
            if note is not None:
                raw = json.dumps({**NOTE, "text": note})
                graph.put_node(Node(id="PREF-7", type="Preference", raw=raw))
            leave(graph, "T-7", found)
            if answer is not None:
                graph.put_node(Node(id="ANS-1", type="Answer", raw=answer))
                about = answer_pointer(c.About(type="task", id="T-7"))
                graph.put_node(Node(id=about, type="Finding", props={"answer_id": "ANS-1"}))
            given: Any = {
                "frame": frame(),
                "policy": POLICY,
                "graph": graph,
                "service": service,
                "models": None,
            }
            made = specialist(("POL-NOW", "POL-OLD"), self.waits.append)(SpecialistInput(**given))
            self.quoted = {row.source_id: row.quote for row in graph.query(TaskCitations())}
            self.cited = set(self.quoted)
        return made


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def _prefers(**stated: Any) -> Found:
    return FOUND.model_copy(update={"preferences": NOTHING_STATED.model_copy(update=stated)})


# ---------- the choice ----------
def test_specialist_trip_over_the_limit_is_drafted_as_an_exception(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(OVER,)))

    assert (proposal.draft.exception, proposal.facts.exception_required) == (True, True)


def test_specialist_exception_is_explained_in_the_justification(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(OVER,)))

    assert "USD 500 limit" in proposal.write_extras.justification


def test_specialist_option_that_breaks_a_stated_constraint_is_not_chosen(desk: Desk) -> None:
    span = c.Span(source_id="PREF-7", quote="No flights before nine")
    nine = c.PreferenceConstraint(kind="earliest_departure", time=time(9), span=span)
    late = option("OPT-LATE", 400, leaves="09:00")

    proposal = desk.propose(Service(options=(CHEAP, late)), _prefers(constraints=(nine,)))

    assert proposal.draft.option_id == "OPT-LATE"


def test_specialist_refundable_option_is_chosen_for_an_employee_who_prefers_it(desk: Desk) -> None:
    refundable = option("OPT-REFUND", 400, refundable=True)

    proposal = desk.propose(Service(options=(CHEAP, refundable)), _prefers(prefer_refundable=True))

    assert proposal.draft.option_id == "OPT-REFUND"


def test_specialist_preferences_nobody_could_read_leave_the_choice_open(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(CHEAP,)), FOUND.model_copy(update={"preferences": None}))

    assert (proposal.draft, proposal.facts.option_id) == (None, "")
    assert decide(ROWS, proposal).reason == "record_unresolved"


def test_specialist_employee_who_wrote_no_preferences_gets_the_cheapest(desk: Desk) -> None:
    none_written = FOUND.model_copy(update={"preference_id": None, "preferences": None})

    proposal = desk.propose(Service(options=(DEAR, CHEAP)), none_written)

    assert proposal.draft.option_id == "OPT-CHEAP"


def test_specialist_request_with_no_single_event_proposes_nothing(desk: Desk) -> None:
    proposal = desk.propose(Service(), Found())

    assert [finding.kind for finding in proposal.findings] == ["no_business_event"]
    assert decide(ROWS, proposal).reason == "record_unresolved"


def test_specialist_new_trip_with_a_draft_is_submitted(desk: Desk) -> None:
    assert decide(ROWS, desk.propose(Service(options=(CHEAP,)))).action == "submit"


# ---------- the sources ----------
def test_specialist_new_trip_cites_the_policies_in_force_and_each_record_it_used(desk: Desk) -> None:
    desk.propose(Service(options=(CHEAP, DEAR)))

    assert desk.cited == {"POL-NOW", "EV-1", "C-Q", "PREF-7", "OPT-CHEAP"}


def test_specialist_change_cites_its_request(desk: Desk) -> None:
    desk.propose(Service(requoted=(DEAR,), requests=(request("TR-1"),)))

    assert "TR-1" in desk.cited


EIGHT = c.PreferenceConstraint(
    kind="earliest_departure", time=time(8), span=c.Span(source_id="PREF-7", quote="No flights before eight")
)
DIRECT = c.PreferenceConstraint(
    kind="other", time=None, span=c.Span(source_id="PREF-7", quote="Direct flights only, please")
)
WISH = "I like fares I can cancel"


@pytest.mark.parametrize(
    ("limits", "quote"),
    [((DIRECT, EIGHT), EIGHT.span.quote), ((DIRECT,), WISH), ((), WISH)],
    ids=["a_limit_that_was_applied", "a_limit_no_code_can_apply", "no_limit"],
)
def test_specialist_preferences_with_a_cut_are_cited_by_the_words_that_bear_most_on_the_choice(
    desk: Desk, limits: tuple[c.PreferenceConstraint, ...], quote: str
) -> None:
    found = _prefers(constraints=limits).model_copy(update={"refundable_quote": WISH})
    text = f"{DIRECT.span.quote}. {EIGHT.span.quote}. {WISH}. My PIN is [withheld]."

    desk.propose(Service(options=(CHEAP,)), found, note=text)

    assert desk.quoted["PREF-7"] == quote


def test_specialist_answer_with_a_cut_is_cited_by_the_name_that_decided_the_code(desk: Desk) -> None:
    projects = ("Alder Harbour Survey", "Birch")
    answer = "Take the alder harbour survey one. My password is [withheld]."

    desk.propose(Service(options=(CHEAP,)), projects=projects, answer=answer)

    assert desk.quoted["ANS-1"] == "alder harbour survey"


# ---------- the charge code ----------
def test_specialist_several_projects_become_one_question_that_names_them(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(CHEAP,)), projects=("Alder", "Birch"))

    assert [need.template_vars for need in proposal.needs] == [(("projects", "Alder, Birch"),)]
    assert (proposal.facts.option_id, proposal.facts.charge_code) == ("OPT-CHEAP", "")


def test_specialist_answer_that_names_a_project_gives_its_code(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(CHEAP,)), projects=("Alder", "Birch"), answer="Birch, please.")

    assert proposal.draft.charge_code == "CODE-Birch"
    assert "ANS-1" in desk.cited


def test_specialist_trip_for_no_project_of_the_employee_misses_its_code(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(CHEAP,)), projects=())

    assert (proposal.blockers, proposal.facts.option_id) == (("charge_code",), "OPT-CHEAP")


# ---------- a pending request ----------
def test_specialist_pending_request_for_the_same_trip_is_changed_at_the_new_price(desk: Desk) -> None:
    service = Service(options=(CHEAP,), requoted=(DEAR,), requests=(request("TR-1"),))

    proposal = desk.propose(service)

    assert (proposal.draft.request_id, proposal.draft.estimate_usd) == ("TR-1", 400)
    assert decide(ROWS, proposal).action == "amend"


def test_specialist_change_names_its_request_in_the_justification(desk: Desk) -> None:
    proposal = desk.propose(Service(requoted=(DEAR,), requests=(request("TR-1"),)))

    assert "TR-1" in proposal.write_extras.justification


def test_specialist_change_keeps_the_dates_of_its_request(desk: Desk) -> None:
    held = request("TR-1", depart_date="2031-03-19")
    asked = FOUND.model_copy(update={"request_id": "TR-1"})

    proposal = desk.propose(Service(requoted=(DEAR,), requests=(held,)), asked)

    assert (proposal.facts.request_ref, str(proposal.facts.depart_date)) == ("TR-1", "2031-03-19")


def test_specialist_change_keeps_the_code_of_its_request(desk: Desk) -> None:
    service = Service(requoted=(DEAR,), requests=(request("TR-1"),))

    assert desk.propose(service, projects=("Alder", "Birch")).draft.charge_code == "CODE-OLD"


def test_specialist_two_pending_requests_for_the_trip_change_neither(desk: Desk) -> None:
    service = Service(requoted=(DEAR,), requests=(request("TR-1"), request("TR-2")))

    assert desk.propose(service).draft is None


# ---------- the fare engine ----------
def test_specialist_no_option_for_the_dates_keeps_the_itinerary(desk: Desk) -> None:
    proposal = desk.propose(Service())

    assert (proposal.draft, str(proposal.facts.depart_date)) == (None, "2031-03-20")
    assert decide(ROWS, proposal).reason == "record_unresolved"


def test_specialist_read_the_engine_asks_to_repeat_is_repeated_after_the_pause(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(CHEAP,), failures=(ServiceFailure("unavailable", 3),) * 2))

    assert (proposal.draft.option_id, desk.waits) == ("OPT-CHEAP", [3, 3])


def test_specialist_engine_that_stays_down_keeps_the_itinerary_for_a_later_run(desk: Desk) -> None:
    proposal = desk.propose(Service(options=(CHEAP,), failures=(ServiceFailure("unavailable", 1),) * 6))

    assert (str(proposal.facts.depart_date), desk.waits) == ("2031-03-20", [1] * 5)
    assert decide(ROWS, proposal).reason == "dependency_down"


def test_specialist_waits_for_the_engine_thirty_seconds_at_most(desk: Desk) -> None:
    desk.propose(Service(options=(CHEAP,), failures=(ServiceFailure("unavailable", 14),) * 5))

    assert desk.waits == [14, 14]


def test_specialist_refused_read_is_not_repeated(desk: Desk) -> None:
    with pytest.raises(ServiceFailure):
        desk.propose(Service(options=(CHEAP,), failures=(ServiceFailure("refused"),)))

    assert desk.waits == []
