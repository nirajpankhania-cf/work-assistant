"""The Timesheet specialist on a small graph made by hand. The models are scripted."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.agents.evidence import keep_claim
from core.graph.sqlite_store import SqliteGraphStore
from core.llm.readings import AnswerReading, AnswerReadings, ChoiceReading
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import Node, TaskCitations, TaskGraph, WeekTotals
from core.ports.model import ModelFailure
from tests.evidence.world import ScriptedModel
from tests.workflows.timesheet.support import EMPLOYEE, TASK, assignment, code, trip
from tests.workflows.travel.real import POLICY
from workflows.timesheet.evidence import Found
from workflows.timesheet.rules import InternalCodes
from workflows.timesheet.specialist import TimesheetProposal, specialist

MONDAY, TUESDAY, YEAR = date(2031, 3, 3), date(2031, 3, 4), date(2031, 1, 1)
INTERNAL = InternalCodes(admin="ADMIN", training="COURSE")
NONE_OF_THEM = ChoiceReading(index=None)


class Desk:
    """One task's graph with two projects, and the pieces a test adds to it."""

    def __init__(self, folder: Path) -> None:
        self._store = SqliteGraphStore(folder / "graph.sqlite")
        self.graph: TaskGraph = self._store.task(TASK, EMPLOYEE)
        for project_id, name in (("P-1", "Harbour Survey"), ("P-2", "Canal Works")):
            row: Any = {"project_id": project_id, "name": name, "aliases": [], "client_id": "C-1"}
            self._store.put_reference(Node(id=project_id, type="Project", props=row))
            for item in code(f"{project_id}-CODE", project_id, YEAR):
                self._store.put_reference(item)
            self.graph.put_edge(assignment(project_id, YEAR))
        self._store.put_reference(Node(id="C-1", type="Client", props={"name": "Port Office"}))
        self._store.put_reference(
            Node(id="POL-1", type="Policy", props={"status": "in_force"}, raw="# The policy")
        )
        self._store.put_reference(
            Node(id="POL-OLD", type="Policy", props={"status": "superseded"}, raw="# Old")
        )
        self.claims: list[str] = []
        self.events: list[str] = []
        self.unread: list[str] = []

    def states(
        self, source_id: str, words: str, minutes: int, category: Any = "project", **more: Any
    ) -> None:
        """A note, and the one claim read from it."""
        text = more.pop("text", words)
        props = {"text": text, "author_role": "employee"}
        self.graph.put_node(
            Node(id=source_id, type="Note", props={**props}, raw=json.dumps({"note_id": source_id, **props}))
        )
        claim = c.WorkClaim(
            day=more.pop("day", MONDAY),
            minutes=minutes,
            category=category,
            span=c.Span(source_id=source_id, quote=words),
            **more,
        )
        keep_claim(self.graph, f"claim:{source_id}:0", claim)
        self.claims.append(f"claim:{source_id}:0")

    def enters(self, event_id: str, title: str, day: date = MONDAY, **changed: Any) -> None:
        props = {
            "event_id": event_id,
            "day": day.isoformat(),
            "start": "10:00",
            "end": "11:00",
            "private": False,
            "response": "accepted",
            "status": "confirmed",
            "title": title,
            "location": None,
            "organizer": None,
            "attendees": [],
            **changed,
        }
        self.graph.put_node(Node(id=event_id, type="CalendarEvent", props=props))
        if event_id not in self.events:
            self.events.append(event_id)

    def answers(self, event_id: str, text: str) -> None:
        """As the kernel stores the answer to a question about an entry."""
        about, answer_id = c.About(type="event", id=event_id), f"A-{event_id}"
        self.graph.put_node(Node(id=answer_id, type="Answer", props={"answer_id": answer_id, "text": text}))
        self.graph.put_node(Node(id=answer_pointer(about), type="Finding", props={"answer_id": answer_id}))

    def files(self, timesheet_id: str, *entries: tuple[str, int]) -> None:
        rows = [{"day": MONDAY.isoformat(), "code": code_, "minutes": minutes} for code_, minutes in entries]
        props: Any = {
            "timesheet_id": timesheet_id,
            "week_start": MONDAY.isoformat(),
            "entries": rows,
            "state": "approved",
        }
        self.graph.put_node(Node(id=timesheet_id, type="Timesheet", props=props, raw=json.dumps(props)))

    def proposes(self, *replies: Any, week_start: date | None = MONDAY) -> TimesheetProposal:
        found = Found(
            claim_ids=tuple(self.claims),
            event_ids=tuple(self.events),
            project_ids=("P-1", "P-2"),
            unread=tuple(self.unread),
        )
        if week_start is None:
            found = Found()
        self.graph.put_node(
            Node(id=f"{TASK}:week:found", type="Finding", props=found.model_dump(mode="json"))
        )
        frame = c.RequestFrame.model_validate(
            {
                "task_id": TASK,
                "employee_id": EMPLOYEE,
                "received_at": "2031-03-07T09:00",
                "as_of": "2031-03-07",
                "intent": c.TimesheetIntent(week_start=week_start),
            },
            strict=False,
        )
        self.models = ScriptedModel(*replies)
        given = SpecialistInput(
            frame=frame,
            policy=POLICY,
            graph=self.graph,
            service=None,  # type: ignore[arg-type]  # the plug-in reads nothing itself
            models=self.models,
        )
        return specialist(("POL-1", "POL-OLD"), INTERNAL)(given)

    def cited(self) -> dict[str, list[str | None]]:
        found: dict[str, list[str | None]] = {}
        for row in self.graph.query(TaskCitations()):
            found.setdefault(row.source_id, []).append(row.quote)
        return found


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def _entries(proposal: TimesheetProposal) -> list[tuple[str, int]]:
    return [(each.code, each.minutes) for each in proposal.facts.entries]


def _work(quote: str, minutes: int, category: Any = "admin", project: str | None = None) -> AnswerReading:
    return AnswerReading(
        disposition="work", minutes=minutes, category=category, project_mention=project, quote=quote
    )


def _says(disposition: Any, quote: str) -> AnswerReading:
    return AnswerReading(
        disposition=disposition, minutes=None, category=None, project_mention=None, quote=quote
    )


# ---------- which project ----------
def test_specialist_project_named_exactly_is_charged_without_a_model(desk: Desk) -> None:
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")

    assert _entries(desk.proposes()) == [("P-1-CODE", 180)]


def test_specialist_project_named_in_short_is_charged_without_a_model(desk: Desk) -> None:
    longer = {**desk.graph.node("P-1").props, "name": "Harbour Survey Phase Two"}
    desk.graph.put_node(Node(id="P-1", type="Project", props=longer))
    desk.states("N-1", "3h harbour survey drawings", 180, project_mention="harbour survey")

    assert _entries(desk.proposes()) == [("P-1-CODE", 180)]


def test_specialist_project_in_other_words_is_picked_from_the_list(desk: Desk) -> None:
    desk.states("N-1", "3h on the canal job, drawings", 180, project_mention="the canal job")

    proposal = desk.proposes(ChoiceReading(index=1))

    assert _entries(proposal) == [("P-2-CODE", 180)]


def test_specialist_list_for_the_model_gives_each_project_with_its_client(desk: Desk) -> None:
    desk.states("N-1", "3h on the canal job, drawings", 180, project_mention="the canal job")

    desk.proposes(ChoiceReading(index=1))

    assert '1: "Canal Works", "Port Office"' in desk.models.calls[0].input


@pytest.mark.parametrize(
    "reply",
    [NONE_OF_THEM, ChoiceReading(index=7), ModelFailure("M6", "timeout")],
    ids=["none", "not in the list", "no reading"],
)
def test_specialist_project_nobody_can_tell_is_never_guessed(desk: Desk, reply: Any) -> None:
    desk.states("N-1", "3h on the drawings of the job", 180, project_mention="the job")

    proposal = desk.proposes(reply)

    assert (proposal.draft, proposal.blockers, _entries(proposal)) == (None, ("unallocated_time",), [])


def _week_with_a_project_in_short(desk: Desk) -> None:
    desk.states("N-1", "2h Canal Works, gates", 120, project_mention="Canal Works")
    desk.states("N-2", "Canal: 3h of drawings", 180, project_mention="Canal", day=TUESDAY)


def test_specialist_project_in_short_is_read_again_beside_the_work_that_code_matched(desk: Desk) -> None:
    _week_with_a_project_in_short(desk)

    proposal = desk.proposes(NONE_OF_THEM, ChoiceReading(index=1))

    assert _entries(proposal) == [("P-2-CODE", 120), ("P-2-CODE", 180)]
    assert '<week>\n1: "2h Canal Works, gates"\n</week>' in desk.models.calls[1].input


def test_specialist_second_reading_is_given_the_whole_sentence(desk: Desk) -> None:
    _week_with_a_project_in_short(desk)

    desk.proposes(NONE_OF_THEM, NONE_OF_THEM)

    assert "<work>\nCanal: 3h of drawings\n</work>" in desk.models.calls[1].input


def test_specialist_second_reading_is_not_shown_time_that_was_not_project_work(desk: Desk) -> None:
    desk.states("N-1", "2h course on Canal Works", 120, "training", project_mention="Canal Works")
    desk.states("N-2", "Canal: 3h of drawings", 180, project_mention="Canal", day=TUESDAY)

    desk.proposes(NONE_OF_THEM, NONE_OF_THEM)

    assert "<week>\n\n</week>" in desk.models.calls[1].input


def test_specialist_second_reading_that_picks_a_project_with_fewer_of_the_words_is_not_used(
    desk: Desk,
) -> None:
    _week_with_a_project_in_short(desk)

    proposal = desk.proposes(NONE_OF_THEM, ChoiceReading(index=0))

    assert (proposal.draft, proposal.blockers) == (None, ("unallocated_time",))


def test_specialist_words_that_fit_two_projects_are_not_read_a_second_time(desk: Desk) -> None:
    desk.states("N-1", "3h, canal or harbour", 180, project_mention="canal or harbour")

    proposal = desk.proposes(NONE_OF_THEM)

    assert (_entries(proposal), len(desk.models.calls)) == ([], 1)


def _renames(desk: Desk, project_id: str, **changed: Any) -> None:
    node = desk.graph.node(project_id)
    desk.graph.put_node(Node(id=node.id, type=node.type, props={**node.props, **changed}))


@pytest.mark.parametrize("mention", ["Port", "Port work", "Port follow-up"])
def test_specialist_clients_name_is_not_charged_to_the_one_project_that_carries_it(
    desk: Desk, mention: str
) -> None:
    # Both projects are for the Port Office.
    _renames(desk, "P-2", name="Port Canal Repairs")
    desk.states("N-1", "2h Port Canal Repairs, gates", 120, project_mention="Port Canal Repairs")
    desk.states("N-2", f"3h more {mention}", 180, project_mention=mention, day=TUESDAY)

    proposal = desk.proposes(NONE_OF_THEM, ChoiceReading(index=1))

    assert (_entries(proposal), proposal.draft) == ([("P-2-CODE", 120)], None)


def test_specialist_word_of_another_projects_former_name_is_not_read_a_second_time(desk: Desk) -> None:
    _renames(desk, "P-1", aliases=["Canal count"])
    desk.states("N-1", "3h, canal drawings", 180, project_mention="canal")

    desk.proposes(NONE_OF_THEM)

    assert len(desk.models.calls) == 1


def test_specialist_mention_that_the_source_does_not_hold_is_not_used(desk: Desk) -> None:
    desk.states("N-1", "3h of drawings for the job", 180, project_mention="Harbour Survey")

    proposal = desk.proposes(NONE_OF_THEM)

    assert _entries(proposal) == []


def test_specialist_travel_is_charged_to_the_approved_trip_and_cites_it(desk: Desk) -> None:
    for item in trip("TR-1", "approved", MONDAY, TUESDAY, "TRIP-CODE"):
        desk.graph.put_node(item) if isinstance(item, Node) else desk.graph.put_edge(item)
    desk.states("N-1", "3 hours travel to the port", 180, "travel")

    proposal = desk.proposes()

    assert (_entries(proposal), "TR-1" in desk.cited()) == ([("TRIP-CODE", 180)], True)


# ---------- which entries are covered ----------
def test_specialist_entry_named_in_a_note_is_not_asked_about(desk: Desk) -> None:
    desk.states("N-1", "2h training: Rope Handling", 120, "training")
    desk.enters("E-1", "Rope Handling")

    proposal = desk.proposes()

    assert (proposal.needs, _entries(proposal)) == ((), [("COURSE", 120)])


def test_specialist_entry_in_other_words_is_put_to_the_model_with_that_days_work(desk: Desk) -> None:
    desk.states("N-1", "2h learning to tie knots", 120, "training")
    desk.states("N-2", "1h of filing and post", 60, "admin", day=TUESDAY)
    desk.enters("E-1", "Rope Handling")

    proposal = desk.proposes(ChoiceReading(index=0))

    assert (proposal.needs, "filing" in desk.models.calls[0].input) == ((), False)


def test_specialist_entry_nothing_covers_is_asked_about(desk: Desk) -> None:
    desk.states("N-1", "2h of filing and post", 120, "admin")
    desk.enters("E-1", "Rope Handling")

    proposal = desk.proposes(NONE_OF_THEM)

    assert [(need.about.id, need.reason) for need in proposal.needs] == [("E-1", "uncovered_event")]


def test_specialist_hold_that_a_note_also_names_is_still_asked_about(desk: Desk) -> None:
    desk.states("N-1", "2h training: Rope Handling (hold)", 120, "training")
    desk.enters("E-1", "Rope Handling (hold)", is_hold=True)

    proposal = desk.proposes()

    assert [(need.about.id, need.reason) for need in proposal.needs] == [("E-1", "hold")]


def test_specialist_hold_is_offered_to_no_model_as_covered(desk: Desk) -> None:
    desk.states("N-1", "2h learning to tie knots", 120, "training")
    desk.enters("E-1", "Hold", is_hold=True)

    desk.proposes()

    assert desk.models.calls == []


def test_specialist_one_piece_of_work_covers_one_entry(desk: Desk) -> None:
    desk.states("N-1", "1h training: Rope Handling", 60, "training")
    desk.enters("E-1", "Rope Handling")
    desk.enters("E-2", "Rope Handling", start="14:00", end="15:00")

    proposal = desk.proposes()

    assert [need.about.id for need in proposal.needs] == ["E-2"]


def test_specialist_run_again_after_a_question_keeps_what_it_linked(desk: Desk) -> None:
    desk.states("N-1", "1h training: Rope Handling", 60, "training")
    desk.enters("E-1", "Rope Handling")
    desk.enters("E-2", "Rope Handling", start="14:00", end="15:00")
    desk.proposes()
    desk.answers("E-2", "I do not know yet, sorry.")

    # The claim that covers E-1 is not offered for E-2, so only M4 is asked.
    proposal = desk.proposes(AnswerReadings(facts=(_says("undecided", "I do not know yet"),)))

    assert (proposal.facts.open_items, len(desk.models.calls)) == (("E-2",), 1)


# ---------- answers ----------
def _asked_about(desk: Desk, text: str, *facts: AnswerReading) -> TimesheetProposal:
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")
    desk.enters("E-1", "Hold", day=TUESDAY, is_hold=True)
    desk.answers("E-1", text)
    return desk.proposes(AnswerReadings(facts=facts))


def test_specialist_work_in_an_answer_is_counted_on_the_day_of_the_entry(desk: Desk) -> None:
    proposal = _asked_about(desk, "2h of filing, not in my notes.", _work("2h of filing", 120))

    assert [(e.day, e.code, e.minutes) for e in proposal.facts.entries] == [
        (MONDAY, "P-1-CODE", 180),
        (TUESDAY, "ADMIN", 120),
    ]
    assert proposal.draft is not None


def test_specialist_project_work_in_an_answer_is_charged_to_its_project(desk: Desk) -> None:
    proposal = _asked_about(
        desk, "1h of Canal Works.", _work("1h of Canal Works", 60, "project", "Canal Works")
    )

    assert _entries(proposal) == [("P-1-CODE", 180), ("P-2-CODE", 60)]


def test_specialist_answer_that_settles_nothing_ends_the_week_open(desk: Desk) -> None:
    proposal = _asked_about(desk, "Let me check that.", _says("undecided", "Let me check that"))

    assert (proposal.draft, proposal.needs, proposal.facts.open_items) == (None, (), ("E-1",))


def test_specialist_answer_that_says_two_things_counts_neither(desk: Desk) -> None:
    text = "2h of filing. Or it was the session in my notes."
    facts = (_work("2h of filing", 120), _says("same_session", "it was the session in my notes"))

    proposal = _asked_about(desk, text, *facts)

    assert (_entries(proposal), proposal.facts.open_items) == ([("P-1-CODE", 180)], ("E-1",))


def test_specialist_answer_read_only_in_part_is_not_submitted(desk: Desk) -> None:
    # The second quote is not in the answer, so its hour is in no fact.
    text = "2h of filing and an hour of post."
    facts = (_work("2h of filing", 120), _work("1h of post", 60))

    proposal = _asked_about(desk, text, *facts)

    assert (proposal.draft, proposal.blockers) == (None, ("unallocated_time",))


def test_specialist_short_answer_is_cited_with_its_whole_text(desk: Desk) -> None:
    _asked_about(desk, "None, I skipped it.", _says("no_work", "None"))

    assert desk.cited()["A-E-1"] == ["None, I skipped it."]


# ---------- what is missing ----------
def test_specialist_source_nobody_could_read_ends_the_week_unsent(desk: Desk) -> None:
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")
    desk.unread.append("N-2")

    proposal = desk.proposes()

    assert (proposal.draft, proposal.blockers) == (None, ("unallocated_time",))
    assert [finding.subject_id for finding in proposal.findings] == ["N-2"]


def test_specialist_week_with_an_unread_source_asks_about_no_entry(desk: Desk) -> None:
    # The unread note may cover the entry, and the week is not sent whatever the answer is.
    desk.unread.append("N-2")
    desk.enters("E-1", "Rope Handling")

    proposal = desk.proposes()

    assert (proposal.needs, proposal.facts.open_items) == ((), ("E-1",))


def test_specialist_request_with_no_week_proposes_nothing_and_asks_nothing(desk: Desk) -> None:
    proposal = desk.proposes(week_start=None)

    assert (proposal.facts.week_start, proposal.draft, proposal.needs, proposal.blockers) == (
        None,
        None,
        (),
        (),
    )


def test_specialist_words_with_a_cut_in_them_are_not_quoted(desk: Desk) -> None:
    # The source holds other words there, so a quote across the cut is not in it.
    words = "3h Harbour Survey [withheld] drawings"
    desk.states("N-1", words, 180, project_mention="Harbour Survey")

    proposal = desk.proposes()

    assert (_entries(proposal), "N-1" in desk.cited()) == ([("P-1-CODE", 180)], False)


# ---------- a timesheet that is there ----------
def test_specialist_week_already_filed_reports_the_filed_hours_and_asks_nothing(desk: Desk) -> None:
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")
    desk.enters("E-1", "Rope Handling")
    desk.files("TS-1", ("ADMIN", 60))

    proposal = desk.proposes()

    assert (proposal.needs, _entries(proposal), proposal.facts.open_items) == ((), [("ADMIN", 60)], ())
    assert [(f.kind, f.subject_id) for f in proposal.findings] == [("existing_timesheet", "TS-1")]


def test_specialist_week_already_filed_cites_the_timesheet(desk: Desk) -> None:
    desk.files("TS-1", ("ADMIN", 60))

    desk.proposes()

    assert "TS-1" in desk.cited()


# ---------- citations ----------
def test_specialist_cites_the_note_and_the_policy_in_force_only(desk: Desk) -> None:
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")

    desk.proposes()

    assert desk.cited() == {"N-1": ["3h Harbour Survey drawings"], "POL-1": [None]}


# ---------- a second run on the same graph ----------
def test_specialist_run_again_without_a_claim_takes_its_time_out(desk: Desk) -> None:
    # The note was changed between two runs. The store has no delete, and Q2b sums every session.
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")
    desk.states("N-2", "2h of filing and post", 120, "admin")
    desk.proposes()
    desk.claims.remove("claim:N-2:0")

    proposal = desk.proposes()

    assert _entries(proposal) == [("P-1-CODE", 180)]
    assert [row.code for row in desk.graph.query(WeekTotals())] == ["P-1-CODE"]
    assert "N-2" not in desk.cited()


def test_specialist_run_again_without_the_covering_claim_asks_about_the_entry(desk: Desk) -> None:
    desk.states("N-1", "3h Harbour Survey drawings", 180, project_mention="Harbour Survey")
    desk.states("N-2", "2h training: Rope Handling", 120, "training")
    desk.enters("E-1", "Rope Handling")
    desk.proposes()
    desk.claims.remove("claim:N-2:0")

    proposal = desk.proposes(NONE_OF_THEM)

    assert [need.about.id for need in proposal.needs] == ["E-1"]


def test_specialist_run_twice_on_the_same_week_proposes_the_same(desk: Desk) -> None:
    desk.states("N-1", "2h training: Rope Handling", 120, "training")
    desk.enters("E-1", "Rope Handling")
    first = desk.proposes()

    assert desk.proposes() == first
