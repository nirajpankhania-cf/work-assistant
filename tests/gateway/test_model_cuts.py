"""M9 where the gateway uses it (ARCHITECTURE.md §5.4): what the patterns leave of the employee's texts is
read by a model before the Evidence agent gets it. Every string is invented."""

import pytest

from core.agents.submitter import list_records
from core.contracts import About, Agent
from core.gateway.airlock import UNSCANNED
from core.gateway.client import GET_ALLOWLIST, TaskGateway
from core.ports.employee_channel import DeclineReply
from core.ports.service import AcknowledgmentLost, GetRoute, ServiceRead
from core.records import Answer
from tests.gateway.conftest import EMPLOYEE_ID, SERVICE_URL, TASK_ID, RecordingService
from tests.gateway.finds import FindsSecrets
from tests.gateway.test_airlock_wiring import DRAFT, OWN_ADDRESS, OWN_PATH, WEEK

CALENDAR: GetRoute = "/v1/employees/{id}/calendar"
NOTES: GetRoute = "/v1/employees/{id}/notes"
SECRET = "juniper"
TOLD = "The side door opens with juniper after six."
TOLD_TWICE = f"{TOLD} So does the gate."  # the model also quotes a word that is not in it
CUT = "The side door opens with [withheld] after six."


@pytest.fixture
def models() -> FindsSecrets:
    return FindsSecrets({TOLD: [SECRET], TOLD_TWICE: [SECRET, "jasmine"]})


@pytest.fixture
def gateway(service: RecordingService, models: FindsSecrets) -> TaskGateway:
    service.reply(OWN_PATH, body={"employee_id": EMPLOYEE_ID, "email": OWN_ADDRESS})
    return TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport, models=models)


def _notes(service: RecordingService, gateway: TaskGateway, *texts: str) -> list[object]:
    rows = [{"note_id": f"N-{n}", "text": text} for n, text in enumerate(texts)]
    service.reply(f"{OWN_PATH}/notes", body={"notes": rows})
    body = gateway.client("evidence").read(ServiceRead(route=NOTES, query=WEEK))
    return [row["text"] for row in body["notes"]]  # type: ignore[index, call-overload, union-attr]


# ---------- the employee's own words ----------
def test_read_note_with_a_secret_no_pattern_knows_gives_the_evidence_agent_a_marker(
    service: RecordingService, gateway: TaskGateway
) -> None:
    assert _notes(service, gateway, TOLD) == [CUT]


def test_read_note_with_a_secret_no_pattern_knows_registers_it(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _notes(service, gateway, TOLD)

    assert gateway.register.found_in("It is Juniper.")  # in any capitals, as for a secret of the patterns


def test_read_note_with_a_secret_no_pattern_knows_cuts_it_from_every_text_of_the_reply(
    service: RecordingService, gateway: TaskGateway
) -> None:
    other = "Planted a juniper by the pier."

    assert _notes(service, gateway, other, TOLD) == ["Planted a [withheld] by the pier.", CUT]


def test_read_note_with_a_secret_no_pattern_knows_says_the_employees_secret_was_cut(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _notes(service, gateway, TOLD)

    assert gateway.register.own_secret_was_cut


@pytest.mark.parametrize("quote", ["-", "a", "a-"], ids=["a_mark", "a_letter", "a_letter_and_a_mark"])
def test_read_note_with_a_quote_of_one_character_cuts_it_without_registering_it(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets, quote: str
) -> None:
    # In the register it would stop nearly every text that goes out.
    text = f"Say {quote} at the desk."
    models.secrets[text] = [quote]

    given = _notes(service, gateway, text)

    assert (given, gateway.register.found_in(f"Logged {quote} day.")) == (
        ["Say [withheld] at the desk."],
        False,
    )


def test_read_note_with_a_quote_of_two_characters_registers_it(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets["The gate is 4k."] = ["4k"]

    _notes(service, gateway, "The gate is 4k.")

    assert gateway.register.found_in("It is 4k.")


def test_read_note_that_is_only_a_secret_like_a_mail_address_loses_it(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets["Summer@2024.pw"] = ["Summer@2024.pw"]

    assert _notes(service, gateway, "Summer@2024.pw") == ["[withheld]"]


TWO_DOORS = "The side door opens with juniper, the shed with moss."
TWO_DOORS_CUT = "The side door opens with [withheld], the shed with [withheld]."
LANTERN = "The lantern hangs by the gate, the word is moss."


@pytest.mark.parametrize(
    "quotes", [["juniper", "moss"], ["juniper", "moss", "jasmine"]], ids=["read", "not_read"]
)
def test_read_note_again_keeps_a_short_secret_cut_when_the_reader_now_fails(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets, quotes: list[str]
) -> None:
    # The register cuts the long secret first, so the text that is left is not the one that was read.
    models.secrets[TWO_DOORS] = quotes
    _notes(service, gateway, TWO_DOORS)
    models.fails = "timeout"

    assert _notes(service, gateway, TWO_DOORS) == [TWO_DOORS_CUT]


def test_read_note_again_asks_about_it_once(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets[TWO_DOORS] = ["juniper", "moss"]
    _notes(service, gateway, TWO_DOORS)

    _notes(service, gateway, TWO_DOORS)

    assert models.read == [TWO_DOORS]


def test_read_note_again_after_another_text_told_a_secret_in_it_keeps_its_own_cut(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets |= {LANTERN: ["moss"], "Say lantern at the pier.": ["lantern"]}
    _notes(service, gateway, LANTERN)
    _notes(service, gateway, "Say lantern at the pier.")
    models.fails = "timeout"

    assert _notes(service, gateway, LANTERN) == ["The [withheld] hangs by the gate, the word is [withheld]."]


FERN_JACARANDA = "Door word fern, shed jacaranda."
FERN_SUNFLOWER = "Door word fern, shed sunflower."


def test_read_note_again_keeps_its_cuts_when_an_earlier_note_has_come_to_read_alike(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    # Both are "Door word fern, shed [withheld]." once the register knows the two long secrets.
    models.secrets |= {FERN_JACARANDA: ["jacaranda"], FERN_SUNFLOWER: ["fern", "sunflower"]}
    _notes(service, gateway, FERN_JACARANDA)
    _notes(service, gateway, FERN_SUNFLOWER)

    assert _notes(service, gateway, FERN_SUNFLOWER) == ["Door word [withheld], shed [withheld]."]


def test_read_note_again_keeps_its_own_cut_when_an_earlier_note_without_one_has_come_to_read_alike(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    # The second note is read with "sunflower" cut, and the first comes to that same text later.
    later = "Door word [withheld], shed moss."
    models.secrets |= {"Say sunflower.": ["sunflower"], later: ["moss"], "Say jacaranda.": ["jacaranda"]}
    _notes(service, gateway, "Say sunflower.")
    _notes(service, gateway, "Door word jacaranda, shed moss.")
    _notes(service, gateway, "Door word sunflower, shed moss.")
    _notes(service, gateway, "Say jacaranda.")

    given = _notes(service, gateway, "Door word sunflower, shed moss.")

    assert given == ["Door word [withheld], shed [withheld]."]


def test_read_note_again_when_a_text_that_reads_alike_was_read_counts_as_read(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets |= {FERN_JACARANDA: ["jacaranda"], FERN_SUNFLOWER: ["sunflower", "nowhere"]}
    _notes(service, gateway, FERN_JACARANDA)
    _notes(service, gateway, FERN_SUNFLOWER)
    models.fails = "timeout"

    [given] = _notes(service, gateway, FERN_SUNFLOWER)

    assert not gateway.register.is_unread(str(given))


def test_read_note_without_a_secret_does_not_say_that_one_was_cut(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _notes(service, gateway, "Lunch at noon.")

    assert not gateway.register.own_secret_was_cut


def _answer(service: RecordingService, gateway: TaskGateway, text: str) -> Answer:
    service.reply(f"{OWN_PATH}/questions", body={"answer_id": "ANS-1", "text": text})
    return gateway.channel().ask(About(type="task", id=TASK_ID), "Was it project work?")


def test_ask_returns_the_answer_without_a_secret_no_pattern_knows(
    service: RecordingService, gateway: TaskGateway
) -> None:
    assert _answer(service, gateway, TOLD) == Answer(answer_id="ANS-1", text=CUT)


def test_ask_returns_the_answer_without_a_secret_that_is_like_a_mail_address(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets["Summer@2024.pw"] = ["Summer@2024.pw"]

    assert _answer(service, gateway, "Summer@2024.pw").text == "[withheld]"


def test_confirm_returns_a_decline_without_a_secret_no_pattern_knows(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply("/v1/confirmations", status=409, body={"status": "declined", "comment": TOLD})

    assert gateway.channel().confirm(DRAFT) == DeclineReply(comment=CUT)


# ---------- the request ----------
OWNER = {"task_id": TASK_ID, "employee_id": EMPLOYEE_ID}
QUEUED = {**OWNER, "utterance": TOLD}


def test_checked_request_with_a_secret_no_pattern_knows_holds_a_marker(gateway: TaskGateway) -> None:
    assert gateway.checked_request(QUEUED) == {**QUEUED, "utterance": CUT}


@pytest.mark.parametrize("text", [{}, {"utterance": None}, {"utterance": ["juniper"]}], ids=repr)
def test_checked_request_whose_text_is_no_text_is_left_alone(
    gateway: TaskGateway, text: dict[str, object]
) -> None:
    assert gateway.checked_request({**OWNER, **text}) == {**OWNER, **text}


def test_checked_request_that_names_no_employee_asks_no_model(
    gateway: TaskGateway, models: FindsSecrets
) -> None:
    gateway.checked_request({**QUEUED, "employee_id": None})  # it ends as `clarify` before any model is asked

    assert models.read == []


def test_checked_request_with_a_secret_cuts_it_from_the_employees_other_texts(
    service: RecordingService, gateway: TaskGateway
) -> None:
    gateway.checked_request(QUEUED)

    assert _notes(service, gateway, "Planted a juniper by the pier.") == ["Planted a [withheld] by the pier."]


# An earlier process kept the text with its cuts, and the reader is down when this one starts.
def test_checked_request_keeps_the_cuts_of_the_saved_text_when_the_reader_fails(
    gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = "timeout"

    assert gateway.checked_request(QUEUED, saved=CUT)["utterance"] == CUT


def test_checked_request_registers_the_secret_that_the_saved_text_no_longer_holds(
    gateway: TaskGateway,
) -> None:
    gateway.checked_request(QUEUED, saved=CUT)

    assert gateway.register.found_in("It is juniper.")


def test_checked_request_cuts_a_secret_that_the_saved_text_still_holds(gateway: TaskGateway) -> None:
    assert gateway.checked_request(QUEUED, saved=TOLD)["utterance"] == CUT


# ---------- what another person may have written ----------
def _title(service: RecordingService, gateway: TaskGateway, title: str) -> object:
    event = {"event_id": "EV-1", "employee_id": EMPLOYEE_ID, "private": False, "title": title}
    service.reply(f"{OWN_PATH}/calendar", body={"events": [event]})
    body = gateway.client("evidence").read(ServiceRead(route=CALENDAR, query=WEEK))
    return body["events"][0]["title"]  # type: ignore[index, call-overload]


def test_read_event_title_with_a_secret_no_pattern_knows_cuts_it_there(
    service: RecordingService, gateway: TaskGateway
) -> None:
    assert _title(service, gateway, TOLD) == CUT


def test_read_event_title_with_a_secret_no_pattern_knows_registers_it(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _title(service, gateway, TOLD)

    assert gateway.register.found_in("It is juniper.")


def test_read_event_title_with_a_secret_cuts_nothing_out_of_the_employees_notes(
    service: RecordingService, gateway: TaskGateway
) -> None:
    # Anybody can send an invitation, so its title must not take a word out of the employee's own evidence.
    _title(service, gateway, TOLD)

    assert _notes(service, gateway, "Planted a juniper by the pier.") == ["Planted a juniper by the pier."]


LONG_PHRASE = "The phrase is juniper opens daily."


def _title_again_once_a_note_told_part_of_its_secret(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> object:
    models.secrets |= {LONG_PHRASE: ["juniper opens"], "Say juniper at the pier.": [SECRET]}
    _title(service, gateway, LONG_PHRASE)
    _notes(service, gateway, "Say juniper at the pier.")
    return _title(service, gateway, LONG_PHRASE)


def test_read_event_title_again_after_a_note_told_part_of_its_secret_keeps_it_cut_whole(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    given = _title_again_once_a_note_told_part_of_its_secret(service, gateway, models)

    assert given == "The phrase is [withheld] daily."


def test_read_event_title_again_after_a_note_told_part_of_its_secret_registers_no_marker(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    # The marker is in many texts that go out, so a registered one would stop them.
    _title_again_once_a_note_told_part_of_its_secret(service, gateway, models)

    assert not gateway.register.found_in("The gate [withheld] opens at nine.")


def test_read_event_title_with_a_secret_does_not_say_the_employees_secret_was_cut(
    service: RecordingService, gateway: TaskGateway
) -> None:
    _title(service, gateway, TOLD)

    assert not gateway.register.own_secret_was_cut


ADDRESS = "wren.moss@fernby.example"


def test_read_event_title_that_is_only_a_mail_address_asks_no_model(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    given = _title(service, gateway, ADDRESS)

    assert (given, models.read, gateway.register.is_unread(ADDRESS)) == (ADDRESS, [], False)


@pytest.mark.parametrize(
    "text",
    [f"Ask {ADDRESS}", f"{ADDRESS} {ADDRESS}", "juniper@moss", "moss!@#fern.wren"],
    ids=["in_a_text", "two", "no_domain", "other_marks"],
)
def test_read_event_title_that_is_more_or_less_than_a_mail_address_is_sent(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets, text: str
) -> None:
    _title(service, gateway, text)

    assert models.read == [text]


def test_read_event_title_like_a_note_that_was_not_read_leaves_the_note_marked(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = "timeout"
    _notes(service, gateway, ADDRESS)

    _title(service, gateway, ADDRESS)

    assert gateway.register.is_unread(ADDRESS)


def test_read_event_title_like_a_note_that_was_cut_keeps_the_cut(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.secrets[ADDRESS] = ["moss"]  # too short to be cut from other texts
    _notes(service, gateway, ADDRESS)

    assert _title(service, gateway, ADDRESS) == "wren.[withheld]@fernby.example"


# ---------- which texts are read, and for whom ----------
def test_read_company_records_asks_no_model(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    service.reply("/v1/projects", body={"projects": [{"project_id": "P-1", "name": "Harbour Survey"}]})

    gateway.client("evidence").read(ServiceRead(route="/v1/projects"))

    assert models.read == []


# Every handle but the Evidence agent's, on each route whose texts the patterns scan.
OTHER_READS = [
    ("router", "/v1/tasks/{task_id}", {"task_id": TASK_ID, "utterance": TOLD}),
    ("submitter", "/v1/timesheets", {"timesheets": [{"timesheet_id": "TS-1", "comment": TOLD}]}),
    ("submitter", "/v1/travel/requests", {"requests": [{"request_id": "TR-1", "justification": TOLD}]}),
    ("submitter", "/v1/it/tickets", {"tickets": [{"ticket_id": "IT-1", "summary": TOLD}]}),
    ("reporter", "/v1/timesheets/{id}", {"timesheet_id": "TS-1", "comment": TOLD}),
    ("reporter", "/v1/travel/requests/{id}", {"request_id": "TR-1", "justification": TOLD}),
    ("reporter", "/v1/it/tickets/{id}", {"ticket_id": "IT-1", "summary": TOLD}),
]


@pytest.mark.parametrize(("agent", "route", "body"), OTHER_READS, ids=[f"{a}:{r}" for a, r, _ in OTHER_READS])
def test_read_for_another_agent_gives_the_record_as_the_service_holds_it(
    service: RecordingService,
    gateway: TaskGateway,
    models: FindsSecrets,
    agent: Agent,
    route: GetRoute,
    body: dict[str, object],
) -> None:
    gateway._listed.update(("TS-1", "TR-1", "IT-1"))
    path = route.replace("{task_id}", TASK_ID).replace("{id}", str(next(iter(body.values()))))
    service.reply(path, body=body)
    record_id = path.split("/")[-1] if "{id}" in route else None

    given = gateway.client(agent).read(ServiceRead(route=route, id=record_id))

    assert (given, models.read) == (body, [])


def test_other_reads_hold_every_route_that_is_scanned_and_not_for_the_evidence_agent() -> None:
    scanned = {
        (agent, route)
        for agent, routes in GET_ALLOWLIST.items()
        for route in routes - UNSCANNED - {"/v1/tasks"}
    }

    assert {(agent, route) for agent, route, _ in OTHER_READS} == {
        (agent, route) for agent, route in scanned if agent != "evidence"
    }


def test_look_up_after_a_lost_reply_compares_the_records_as_the_service_holds_them(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    saved = {"timesheet_id": "TS-1", "employee_id": EMPLOYEE_ID, "state": "pending", "comment": TOLD}
    service.reply("/v1/timesheets", status=504, body={"error": "timed out"})
    with pytest.raises(AcknowledgmentLost):
        gateway.record_writer().post("timesheet_create", None, {"employee_id": EMPLOYEE_ID})
    service.reply("/v1/timesheets", body={"timesheets": [saved]})

    found = list_records(gateway.client("submitter"), DRAFT)

    assert (found, models.read) == ({"TS-1": saved}, [])


# ---------- known names ----------
OWN_RECORD = {
    "employee_id": EMPLOYEE_ID,
    "name": "Juniper Quill",
    "email": OWN_ADDRESS,
    "title": "Principal",
    "home_office": "Marrow",
}
COMPANY = [
    ("/v1/clients", {"clients": [{"client_id": "CL-1", "name": "Juniper", "site": {"city": "Marrow"}}]}),
    ("/v1/projects", {"projects": [{"project_id": "P-1", "name": "Pier", "aliases": ["Juniper Works"]}]}),
    ("/v1/codes", {"codes": [{"code": "juniper", "name": "Pier"}]}),
    ("/v1/cities", {"cities": [{"city_id": "CT-1", "city": "Juniper", "airport": "JUN"}]}),
    ("/v1/resources", {"resources": [{"resource_id": "R-1", "name": "Pier", "aliases": ["Juniper"]}]}),
    ("/v1/employees/{id}", OWN_RECORD),
]


@pytest.mark.parametrize(("route", "body"), COMPANY, ids=[route for route, _ in COMPANY])
def test_read_note_keeps_a_name_the_company_lists_gave(
    service: RecordingService, gateway: TaskGateway, route: GetRoute, body: dict[str, object]
) -> None:
    service.reply(route.replace("{id}", EMPLOYEE_ID), body=body)
    gateway.client("evidence").read(ServiceRead(route=route))

    assert _notes(service, gateway, TOLD) == [TOLD]


def test_read_note_loses_a_word_that_a_company_record_holds_and_that_is_no_name(
    service: RecordingService, gateway: TaskGateway
) -> None:
    service.reply(OWN_PATH, body={**OWN_RECORD, "name": "Ada Quill", "title": "juniper"})
    gateway.client("evidence").read(ServiceRead(route="/v1/employees/{id}"))

    assert _notes(service, gateway, TOLD) == [CUT]


@pytest.mark.parametrize("name", [None, 7, ["Juniper"], {"name": 7}], ids=repr)
def test_read_company_list_with_a_name_that_is_no_text_still_gives_the_list(
    service: RecordingService, gateway: TaskGateway, name: object
) -> None:
    listed = {"clients": [{"client_id": "CL-1", "name": name}]}
    service.reply("/v1/clients", body=listed)

    assert gateway.client("evidence").read(ServiceRead(route="/v1/clients")) == listed


def test_read_title_that_calls_itself_a_name_does_not_make_one(
    service: RecordingService, gateway: TaskGateway
) -> None:
    event = {"event_id": "EV-1", "employee_id": EMPLOYEE_ID, "private": False, "title": "", "name": SECRET}
    service.reply(f"{OWN_PATH}/calendar", body={"events": [event]})
    gateway.client("evidence").read(ServiceRead(route=CALENDAR, query=WEEK))

    assert _notes(service, gateway, TOLD) == [CUT]


# ---------- a text that was not read ----------
def test_read_note_when_the_reader_fails_gives_it_as_the_patterns_left_it(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = "timeout"

    given = _notes(service, gateway, f"{TOLD} My password is Heron42lake.")

    assert given == [f"{TOLD} My password is [withheld]."]


def test_read_note_when_the_reader_fails_marks_the_text_as_not_read(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = "timeout"

    [given] = _notes(service, gateway, "My password is Heron42lake.")

    assert gateway.register.is_unread(str(given))


def test_checked_request_when_the_reader_breaks_marks_the_text_as_not_read(
    gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = RuntimeError("a fault")

    gateway.checked_request(QUEUED)

    assert gateway.register.is_unread(TOLD)


def test_read_note_when_a_quote_is_not_in_it_cuts_the_others_and_marks_what_is_left(
    service: RecordingService, gateway: TaskGateway
) -> None:
    [given] = _notes(service, gateway, TOLD_TWICE)

    assert (given, gateway.register.is_unread(str(given))) == (f"{CUT} So does the gate.", True)


def test_read_note_that_was_read_is_not_marked(service: RecordingService, gateway: TaskGateway) -> None:
    [given] = _notes(service, gateway, TOLD)

    assert not gateway.register.is_unread(str(given))


def test_read_note_again_when_the_reader_answers_takes_the_mark_away(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = "timeout"
    _notes(service, gateway, "Lunch at noon.")
    models.fails = None

    _notes(service, gateway, "Lunch at noon.")

    assert not gateway.register.is_unread("Lunch at noon.")


def test_ask_when_the_reader_fails_marks_the_answer_as_not_read(
    service: RecordingService, gateway: TaskGateway, models: FindsSecrets
) -> None:
    models.fails = "server_error"

    answer = _answer(service, gateway, TOLD)

    assert gateway.register.is_unread(answer.text)
