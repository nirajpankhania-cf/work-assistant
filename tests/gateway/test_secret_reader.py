"""M9: a model names the secrets the patterns miss, and code decides what is cut. Every string is invented."""

import copy
import json
import pickle
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import get_args

import pytest

from core.contracts import ContractError, Shape
from core.gateway.airlock import WITHHELD
from core.gateway.secret_reader import Cuts, SecretReader, TextReading
from core.llm.instructions import instructions
from core.llm.schemas import output_schema
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelReply

Finding = tuple[int, str]  # the number of a text and a quote from it, as the model gives them
Answer = Sequence[Finding] | FailureKind

DOOR = "The side door opens with juniper after six."


class ScriptedModel:
    """Answers each text from its script, in order, held to the shape as a live reply is."""

    def __init__(self, script: Mapping[str, Sequence[Answer]]) -> None:
        self._script = {text: list(answers) for text, answers in script.items()}
        self.calls: list[ModelCall] = []

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.calls.append(call)
        (sent,) = json.loads(call.input)
        answers = self._script.get(sent["text"])
        if not answers:
            pytest.fail("one call more than the test scripted")  # no Exception, which the reader would catch
        answer = answers.pop(0)
        if isinstance(answer, str):
            raise ModelFailure(call.call_id, answer)
        found = {"secrets": [{"text": number, "quote": quote} for number, quote in answer]}
        try:
            read = output.model_validate_json(json.dumps(found))
        except ContractError:
            raise ModelFailure(call.call_id, "bad_schema") from None
        return ModelReply[OutputT](output=read, model="scripted", input_tokens=0, output_tokens=0)


def _reading(text: str, *quotes: str, names: Collection[str] = ()) -> TextReading:
    models = ScriptedModel({text: [[(1, quote) for quote in quotes]]})
    (reading,) = SecretReader(models).read([text], names)
    return reading


def _left(text: str, *quotes: str, names: Collection[str] = ()) -> str:
    """The text once the spans of the reading are cut."""
    for start, end in reversed(_reading(text, *quotes, names=names).spans):
        text = text[:start] + WITHHELD + text[end:]
    return text


# ---------- what is cut ----------


def test_read_quote_that_stands_in_the_text_is_cut_everywhere() -> None:
    text = "It opens with juniper. Yes, juniper."

    assert _left(text, "juniper") == "It opens with [withheld]. Yes, [withheld]."


def test_read_quote_inside_a_longer_word_is_not_cut_there() -> None:
    text = "Say fern at the desk, not fernery or tree-malfern."

    assert _left(text, "fern") == "Say [withheld] at the desk, not fernery or tree-malfern."


def test_read_quote_with_a_space_at_its_end_is_cut_without_it() -> None:
    assert _left("Say fern.", " fern ") == "Say [withheld]."


# ---------- what is sent ----------


def test_read_sends_each_text_in_a_call_of_its_own() -> None:
    # Measured: an odd text in one call with others moved what was cut in one of them.
    models = ScriptedModel({DOOR: [[]], "Café at nine": [[]]})

    SecretReader(models).read([DOOR, "Café at nine"], ())

    assert [call.input for call in models.calls] == [
        '[\n {\n  "number": 1,\n  "text": "The side door opens with juniper after six."\n }\n]',
        '[\n {\n  "number": 1,\n  "text": "Café at nine"\n }\n]',
    ]


def test_read_asks_the_reader_the_prompt_was_measured_on() -> None:
    models = ScriptedModel({DOOR: [[]]})

    SecretReader(models).read([DOOR], ())

    (call,) = models.calls
    assert (call.call_id, call.role, call.prompt_version) == ("M9", "reader.mid", "v1")


def test_instructions_hold_the_prompt_the_reader_asks_for() -> None:
    models = ScriptedModel({DOOR: [[]]})

    SecretReader(models).read([DOOR], ())

    (call,) = models.calls
    assert (call.call_id, call.prompt_version) in instructions()


@pytest.mark.parametrize("text", ["", " \n", "[withheld]", "[withheld]: [withheld]!"], ids=repr)
def test_read_text_with_no_word_left_is_read_without_a_call(text: str) -> None:
    models = ScriptedModel({})

    readings = SecretReader(models).read([text], ())

    assert (readings, models.calls) == ((TextReading((), was_read=True),), [])


# ---------- not read ----------


def test_read_valid_answer_says_the_text_was_read() -> None:
    assert _reading(DOOR).was_read


@pytest.mark.parametrize(
    "quote", ["Juniper", "junip", "jasmine", " "], ids=["other_case", "part_of_a_word", "absent", "blank"]
)
def test_read_quote_that_is_not_in_the_text_leaves_it_not_read(quote: str) -> None:
    assert not _reading(DOOR, quote).was_read


def test_read_quote_from_a_text_that_was_not_sent_leaves_it_not_read() -> None:
    models = ScriptedModel({DOOR: [[(2, "juniper")]]})

    (reading,) = SecretReader(models).read([DOOR], ())

    assert not reading.was_read


def test_read_quote_from_a_text_that_was_not_sent_beside_a_right_one_leaves_it_not_read() -> None:
    models = ScriptedModel({DOOR: [[(1, "juniper"), (2, "juniper")]]})

    (reading,) = SecretReader(models).read([DOOR], ())

    assert not reading.was_read


def test_read_quote_with_a_wrong_number_is_still_cut_where_it_stands() -> None:
    models = ScriptedModel({DOOR: [[(2, "juniper")]]})

    (reading,) = SecretReader(models).read([DOOR], ())

    assert [DOOR[start:end] for start, end in reading.spans] == ["juniper"]


def test_read_answer_that_is_partly_wrong_is_still_cut_where_it_is_right() -> None:
    assert _left(DOOR, "jasmine", "juniper") == "The side door opens with [withheld] after six."


OUTAGES = ("timeout", "throttled", "server_error", "not_configured", "skipped")
TEXT_FAILURES = ("content_filter", "bad_schema")


@pytest.mark.parametrize("kind", OUTAGES, ids=str)
def test_read_after_the_service_fails_asks_for_no_other_text(kind: FailureKind) -> None:
    # Each failure can take a minute, and a request has about 16 texts.
    models = ScriptedModel({DOOR: [kind]})

    readings = SecretReader(models).read([DOOR, "Lunch at noon.", "Home at six."], ())

    assert readings == (TextReading((), was_read=False),) * 3


@pytest.mark.parametrize("kind", TEXT_FAILURES, ids=str)
def test_read_after_a_failure_of_one_text_asks_for_the_next(kind: FailureKind) -> None:
    models = ScriptedModel({DOOR: [kind], "Lunch at noon.": [[]]})

    readings = SecretReader(models).read([DOOR, "Lunch at noon."], ())

    assert [reading.was_read for reading in readings] == [False, True]


def test_failures_of_the_service_and_of_a_text_are_all_the_failures_there_are() -> None:
    assert {*OUTAGES, *TEXT_FAILURES} == set(get_args(FailureKind))


def test_read_after_the_service_fails_still_reads_what_needs_no_call() -> None:
    reader = SecretReader(ScriptedModel({"Say fern.": [[(1, "fern")]], DOOR: ["timeout"]}))
    reader.read(["Say fern."], ())

    readings = reader.read([DOOR, "Say fern.", "[withheld]"], ())

    assert [reading.was_read for reading in readings] == [False, True, True]


def test_read_after_the_service_failed_in_an_earlier_read_asks_again() -> None:
    reader = SecretReader(ScriptedModel({DOOR: ["timeout"], "Lunch at noon.": [[]]}))
    reader.read([DOOR], ())

    (reading,) = reader.read(["Lunch at noon."], ())

    assert reading.was_read


def test_read_text_no_model_call_can_hold_is_the_only_one_not_read() -> None:
    # The service can send half of a surrogate pair, which no request can carry.
    broken = "The door \ud800 opens."

    readings = SecretReader(ScriptedModel({DOOR: [[]]})).read([broken, DOOR], ())

    assert [reading.was_read for reading in readings] == [False, True]


# ---------- what is remembered ----------


def test_read_valid_answer_is_asked_for_once() -> None:
    reader = SecretReader(ScriptedModel({DOOR: [[(1, "juniper")]]}))
    first = reader.read([DOOR, DOOR], ())

    assert reader.read([DOOR], ()) == first[:1]


@pytest.mark.parametrize("first", ["timeout", [(1, "jasmine")]], ids=["failure", "not_in_the_text"])
def test_read_text_that_was_not_read_is_asked_for_again(first: Answer) -> None:
    reader = SecretReader(ScriptedModel({DOOR: [first, []]}))
    reader.read([DOOR], ())

    (again,) = reader.read([DOOR], ())

    assert again.was_read


@pytest.mark.parametrize(
    "later", ["timeout", [], [(1, "nowhere")]], ids=["failure", "empty", "not_in_the_text"]
)
def test_read_cut_once_made_is_not_undone_by_a_later_answer(later: Answer) -> None:
    reader = SecretReader(ScriptedModel({DOOR: [[(1, "juniper"), (1, "jasmine")], later]}))
    first = reader.read([DOOR], ())

    again = reader.read([DOOR], ())

    assert [reading.spans for reading in again] == [reading.spans for reading in first] == [((25, 32),)]


def test_read_same_text_twice_in_one_read_is_asked_for_once_when_it_fails() -> None:
    models = ScriptedModel({DOOR: ["content_filter"]})  # a failure that lets the read go on

    SecretReader(models).read([DOOR, DOOR], ())

    assert len(models.calls) == 1


# ---------- what is never cut ----------


@pytest.mark.parametrize(
    "value",
    [
        *("KES-42", "FR-KES-7", "KES-T1204", "QX-VOYAGES-3141", "RZK-2031-004", "VX-KE-T031-LOD", "KES-42's"),
        *("2031-03-14", "14/03/2031", "3/14/31", "14.3.31", "14-03-2031"),
        *("14 March", "14th Mar 2031", "March 14", "sept 3rd, 2031", "Thursday", "Mondays", "weds"),
        *("09:30", "9.30", "5 pm", "9:30 p.m."),
        *("7.5h", "3 hours", "45 mins", "2 days", "80%"),
        *("$400", "\N{EURO SIGN}1,250.50", "300 GBP"),
        *("2031-03-14T09:30", "2031-03-14 09:30", "2031-03-14T09:30:15.250Z", "2031-03-14T09:30+01:00"),
        *("14/03", "2031/03/14", "14th of March", "14-Mar-2031", "14-mar", "March 2031", "Friday's"),
        *("17h00", "7h30m", "2 weeks", "7,5 hours", "3h/day", "2-day", "3 months"),
        *("USD 1,200", "EUR1,200", "1,200 dollars", "1250\u20ac", "$5k", "\u00a32.5m", "US$400", "$50/day"),
        *("\u20ac1.250,50", "20 pounds"),
        *("09:00-17:00", "9am-5pm", "9-5pm", "9:30 a.m. - 5 p.m.", "Mon-Fri", "Mon/Wed/Fri", "7.5h-8h"),
        *(
            "2-3 hours",
            "$400-$500",
            "\u00a3400\u2013500",
            "10-15 USD",
            "14/03-18/03",
            "2031-03-14/2031-03-18",
        ),
        *(
            "14\u201318 March",
            "March 14-18",
            "14 - 18 March",
            "14 March\u20132 April 2031",
            "KES-42/KES-43",
            "KES-42,3h",
            "Mar. 14",
            "14 Mar. 2031",
            "2031.03.14",
            "14-03-31",
            "14 Mar '31",
            "KES-42\u2019s",
        ),
    ],
    ids=str,
)
def test_read_quoted_work_value_is_kept(value: str) -> None:
    text = f"Put {value} on the sheet."

    assert _left(text, value) == text


def test_read_quote_around_a_work_value_is_cut_on_both_sides_of_it() -> None:
    assert _left("Say fern 14 March moss, thanks.", "fern 14 March moss") == (
        "Say [withheld] 14 March [withheld], thanks."
    )


def test_read_spans_of_quotes_that_overlap_are_joined() -> None:
    assert _left("Say fern moss reed.", "moss reed", "fern moss") == "Say [withheld]."


@pytest.mark.parametrize(
    "secret",
    [
        *(
            "sunflower",
            "monkey",
            "money",
            "Frieda",
            "marble 42",
            "decoy 7",
            "marble 12",
            "42 marbles",
            "march 88",
        ),
        *(
            "march 4417",
            "14-moss-2031",
            "12-24-36 h",
            "mon-moss-fri",
            "Mon-Fri-9",
            "monsat",
            "KES-42/wren",
            "7h302",
        ),
        *("WREN-WOLF-MOSS", "WREN-OWL", "1/2/3/4", "KESTREL42-OWL", "42-19", "6-28-14"),
        *("wren-wolf-42", "Kes-42", "12-24-36", "2031-44-91", "88/71/2031", "4417m", "5520 h"),
    ],
    ids=str,
)
def test_read_quoted_secret_that_only_looks_like_a_work_value_is_cut(secret: str) -> None:
    assert _left(f"Say {secret} at the desk.", secret) == "Say [withheld] at the desk."


@pytest.mark.parametrize(
    "secret",
    [
        *("Sunday.Best9", "sat;nav88", "$400!moon", "2 days!left", "12:34:56:78", "owl,monday"),
        *("Friday!2024", "KES-42!wren", "14.03.31!moss", "5pm?owl", 'fri"day9', "mon'key22", "owl.5pm"),
    ],
    ids=str,
)
def test_read_quoted_secret_that_goes_on_after_punctuation_is_cut_whole(secret: str) -> None:
    assert _left(f"Say {secret} at the desk.", secret) == "Say [withheld] at the desk."


@pytest.mark.parametrize(
    "written",
    [
        "(KES-42)",
        "[KES-42]",
        "\u201cKES-42\u201d",
        "'KES-42'",
        '"KES-42".',
        "(KES-42),",
        "KES-42?!",
        "KES-42...",
    ],
    ids=str,
)
def test_read_work_value_between_marks_is_kept(written: str) -> None:
    left = _left(f"fern {written} moss", f"fern {written} moss")

    assert "KES-42" in left


@pytest.mark.parametrize("quote", ["Friday!", "Thursday, 14 March", "(09:30)", "Monday & Friday"], ids=str)
def test_read_marks_left_over_beside_a_work_value_are_not_cut(quote: str) -> None:
    # The register would look for a cut "," in all that goes out, and stop every text that has one.
    text = f"Put {quote} on the sheet."

    assert _left(text, quote) == text


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Away 14 March, 2031-03-18 too.", "14 March, 2031-03-18"),
        ("Away Mar 14 May 2 too.", "Mar 14 May 2"),
    ],
    ids=["date_with_a_year_behind_it", "day_between_two_months"],
)
def test_read_work_values_that_overlap_are_both_kept(text: str, kept: str) -> None:
    assert _left(text, kept) == text


def test_read_quote_of_marks_only_is_cut() -> None:
    assert _left("Say *#*# at the desk.", "*#*#") == "Say [withheld] at the desk."


def test_read_quoted_end_date_of_a_card_is_cut() -> None:
    # Month and year. With the day first, no year after 2012 can pass for a month.
    assert _left("The card runs to 04/29, thanks.", "04/29") == "The card runs to [withheld], thanks."


@pytest.mark.parametrize(
    "unit",
    [
        "A-1-",
        "mon-",
        "1/1-",
        "1 - 1 - ",
        "$1,",
        "march 14, ",
        "mon!",
        "7h-",
        "A-",
        "1 - 2 h/",
        "A--",
        "14 march,",
    ],
    ids=str,
)
@pytest.mark.parametrize("whole", [True, False], ids=["all_of_it", "its_last_word"])
def test_read_long_text_of_near_misses_is_judged_in_a_moment(unit: str, whole: bool) -> None:
    text = (unit * 30_000)[:30_000] + "!fern"
    began = time.process_time()  # this process only, so a busy machine changes nothing

    _reading(text, text if whole else "fern")

    assert time.process_time() - began < 1


@pytest.mark.parametrize("quote", ["ab", "#"], ids=["a_word", "a_mark"])
def test_read_quote_that_stands_thousands_of_times_is_judged_in_a_moment(quote: str) -> None:
    text = f"{quote} " * 30_000
    began = time.process_time()

    _reading(text, quote)

    assert time.process_time() - began < 1


NAMES = ("Orla Quillfern", "Tidewell", "Marsh Lane 7731", "")


@pytest.mark.parametrize("written", ["Orla Quillfern", "ORLA  quillfern", "tidewell"], ids=str)
def test_read_known_name_inside_a_quote_is_kept_in_any_capitals(written: str) -> None:
    assert _left(f"Say fern {written} moss.", f"fern {written} moss", names=NAMES) == (
        f"Say [withheld] {written} [withheld]."
    )


@pytest.mark.parametrize("short", ["Orla", "quillfern", "Marsh Lane"], ids=str)
def test_read_quote_that_is_part_of_a_known_name_is_kept(short: str) -> None:
    text = f"Ask {short} at the desk."

    assert _left(text, short, names=NAMES) == text


@pytest.mark.parametrize(
    "secret",
    [
        "quill",
        "orla-quillfern",
        "Lane Marsh",
        "Tidewell-moss-9",
        "Orla fern",
        "7731",
        "Tidewell-ledger",
        "oldtidewell",
    ],
    ids=[
        "part_of_a_word",
        "joined",
        "other_order",
        "in_a_longer_word",
        "with_another_word",
        "only_a_number",
        "led_by_more",
        "at_the_end_of_a_word",
    ],
)
def test_read_quote_that_only_resembles_a_known_name_is_cut(secret: str) -> None:
    assert _left(f"Say {secret} at the desk.", secret, names=NAMES) == "Say [withheld] at the desk."


@pytest.mark.parametrize(
    ("name", "written"),
    [
        ("Dana O'Fern", "Dana O\u2019Fern"),
        ("Dana O\u2019Fern", "Dana O'Fern"),
        ("Jos\u00e9 Moss", "Jose\u0301 Moss"),
        ("Jose\u0301 Moss", "Jos\u00e9 Moss"),
        ("Tidewell", "Tidewell-led"),
        ("Tidewell", "Tidewell\u2019s"),
        ("Fernby (UK) & Co.", "Fernby (UK) & Co."),
    ],
    ids=["curly", "straight", "decomposed", "composed", "led", "possessive", "marks"],
)
def test_read_known_name_in_another_spelling_is_kept(name: str, written: str) -> None:
    text = f"Say fern {written} moss."

    assert _left(text, text.removesuffix("."), names=[name]) == f"[withheld] {written} [withheld]."


@pytest.mark.parametrize(
    ("name", "short"),
    [
        ("Dana O'Fern", "O\u2019Fern"),
        ("Jos\u00e9 Moss", "Jose\u0301"),
        ("Orla Quill", "Orla's"),
        ("Orla Quill", "Quill-led"),
    ],
    ids=["curly", "decomposed", "possessive", "led"],
)
def test_read_quote_of_part_of_a_name_in_another_spelling_is_kept(name: str, short: str) -> None:
    text = f"Ask {short} at the desk."

    assert _left(text, short, names=[name]) == text


@pytest.mark.parametrize(
    "secret",
    [
        *("tidewell.moss9", "Tidewell!2024", "Tidewell$moss", "Tidewell:4417", "moss@Tidewell"),
        *("Orla@4417", "moss-Tidewell", "Orla Quillfern!moss", "Tidewell/KES-42/fern"),
    ],
    ids=str,
)
def test_read_secret_built_on_a_known_name_is_cut_whole(secret: str) -> None:
    assert _left(f"Say {secret} at the desk.", secret, names=NAMES) == "Say [withheld] at the desk."


def test_read_name_quoted_apart_from_the_secret_it_is_part_of_is_cut() -> None:
    assert _left("Say Orla@4417.", "Orla", "4417", names=NAMES) == "Say [withheld]@[withheld]."


@pytest.mark.parametrize(
    "written", ["-Tidewell", "Tidewell/KES-42", "(Tidewell),", "[withheld]/Tidewell"], ids=str
)
def test_read_known_name_beside_marks_and_work_values_is_kept(written: str) -> None:
    text = f"Ask {written} at the desk."

    assert _left(text, written, names=NAMES) == text


def test_read_word_that_a_mark_in_a_name_would_match_is_cut() -> None:
    # As a pattern, the dot in the name stands for any letter.
    assert _left("Say fernxmoss.", "fernxmoss", names=["fern.moss"]) == "Say [withheld]."


@pytest.mark.parametrize("quotes", [["Tidewell"], ["Tidewell", "nowhere"]], ids=["read", "not_read"])
def test_read_cut_once_made_is_not_undone_by_a_name_that_is_known_later(quotes: list[str]) -> None:
    # What was cut may already be in the register, so no later reading gives it back.
    reader = SecretReader(ScriptedModel({"Ask Tidewell.": [[(1, quote) for quote in quotes], []]}))
    first = reader.read(["Ask Tidewell."], ())

    again = reader.read(["Ask Tidewell."], NAMES)

    assert [reading.spans for reading in again] == [reading.spans for reading in first] == [((4, 12),)]


def test_read_cut_of_a_later_answer_is_joined_to_the_earlier_one() -> None:
    reader = SecretReader(ScriptedModel({"Say fern moss.": [[(1, "moss"), (1, "reed")], [(1, "fern moss")]]}))
    reader.read(["Say fern moss."], ())

    assert reader.read(["Say fern moss."], ()) == (TextReading(((4, 13),), was_read=True),)


@pytest.mark.parametrize("later", [[], [(1, "#*# fern")]], ids=["empty", "wider"])
def test_read_cut_of_marks_is_not_undone_by_a_later_answer(later: Answer) -> None:
    text = "Say *#*# fern."
    reader = SecretReader(ScriptedModel({text: [[(1, "*#*#"), (1, "reed")], later]}))
    reader.read([text], ())

    ((start, end),) = reader.read([text], ())[0].spans

    assert text[start:end].startswith("*#*#")


@pytest.mark.parametrize("quote", ["[withheld]", "withheld"], ids=str)
@pytest.mark.parametrize("word", ["[withheld]", "moss[withheld]"], ids=["alone", "in_a_password"])
def test_read_quote_of_the_marker_cuts_nothing(quote: str, word: str) -> None:
    text = f"Say {word} at the desk."

    assert _left(text, quote) == text


def test_read_quote_around_the_marker_is_cut_on_both_sides_of_it() -> None:
    assert _left("Say fern [withheld] moss.", "fern [withheld] moss") == (
        "Say [withheld] [withheld] [withheld]."
    )


# ---------- nothing about a secret gets out ----------


@pytest.mark.parametrize(
    "save", [pickle.dumps, copy.copy, copy.deepcopy, json.dumps, vars], ids=lambda f: f.__name__
)
def test_reader_that_is_saved_or_copied_is_refused(save: Callable[[object], object]) -> None:
    reader = SecretReader(ScriptedModel({}))

    with pytest.raises(TypeError):
        save(reader)


def test_reader_shows_a_count_and_no_text() -> None:
    reader = SecretReader(ScriptedModel({DOOR: [[(1, "juniper")]]}))

    reader.read([DOOR], ())

    assert repr(reader) == "<SecretReader: 1 read>"


def test_reading_shows_places_and_no_text() -> None:
    assert repr(_reading(DOOR, "juniper")) == "TextReading(spans=((25, 32),), was_read=True)"


def test_quote_of_the_model_is_not_shown() -> None:
    answer = Cuts.model_validate_json('{"secrets": [{"text": 1, "quote": "juniper"}]}')

    assert "juniper" not in f"{answer!r} {answer}"


# ---------- the shape of the answer ----------


def test_schema_sent_to_the_model_is_the_one_that_was_measured() -> None:
    # A docstring on a shape would join it as a description.
    cut = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"text": {"type": "integer"}, "quote": {"type": "string", "minLength": 1}},
        "required": ["text", "quote"],
    }

    assert output_schema(Cuts) == {
        "$defs": {"Cut": cut},
        "type": "object",
        "additionalProperties": False,
        "properties": {"secrets": {"type": "array", "items": {"$ref": "#/$defs/Cut"}}},
        "required": ["secrets"],
    }
