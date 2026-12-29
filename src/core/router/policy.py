"""M8 by code: the values the rules use, read from the policies in force (ARCHITECTURE.md §2.4, §8.1).

No model reads them, and no value is compiled in. A policy that cannot be read costs its own workflow and no
other: a wrong value would be written into every request of the run, and an unread one writes nothing.

The rules in this code were written against the policies as a person read them, and code cannot tell what a
new sentence does to a value: "Those are for the fare only" changes every limit. So a served policy is
compared with that reviewed copy, sentence by sentence. Only a sentence that states a value may differ, and it
must fit a form below from its first word to its last. Its values are first replaced by marks:

    For an event that starts before 12:00, travel the day before.
    for an event that starts before <time>, travel the day before
"""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, time
from functools import partial
from itertools import pairwise, takewhile
from typing import Literal, NamedTuple

from core.contracts import Id, PolicyParams, Workflow
from core.graph.build import policy_headers

Value = Literal[
    "limits by tier",
    "departure cut-off",
    "return cut-off",
    "arrival buffer",
    "departure buffer",
    "service desk queue",
    "administration code",
    "training code",
]
VALUES: Mapping[Workflow, tuple[Value, ...]] = {
    "timesheet": ("administration code", "training code"),
    "travel": (
        "limits by tier",
        "departure cut-off",
        "return cut-off",
        "arrival buffer",
        "departure buffer",
    ),
    "it": ("service desk queue",),
}
Read = dict[Value, object]


class InternalCharge(NamedTuple):
    """The two internal charge codes. PolicyParams is frozen and has no field for them (D-08)."""

    admin: Id
    training: Id


@dataclass(frozen=True, slots=True)
class PolicyReading:
    params: PolicyParams  # of a workflow in `unread`, the values stand for nothing and no rule may run
    internal: InternalCharge
    governing: Mapping[Workflow, tuple[Id, ...]]  # its own policy, and those for every request
    unread: Mapping[Workflow, tuple[Value, ...]]


# ---------- the marks ----------
class _Mark(NamedTuple):
    kind: str
    value: object


_UNITS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"
    " seventeen eighteen nineteen"
)
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety"
_NUMBERS = {word: number for number, word in enumerate(_UNITS.split(), start=1)}
_NUMBERS |= {word: number * 10 for number, word in enumerate(_TENS.split(), start=2)}
_WORD = "|".join(sorted(_NUMBERS, key=len, reverse=True))
_NUMBER = rf"(?:\d+|(?:{_WORD})(?:[ -](?:{_WORD}))?)"
_PART_OF_AN_HOUR = {"quarter": 15, "half": 30, "three quarters": 45}

_MONEY = re.compile(
    r"(?:\busd ?|\bus\$ ?|(?<![a-z])\$ ?)(?P<before>\d{1,3}(?:,\d{3})+|\d+)(?![\d.,]*\d)"
    r"|(?<![\d.,])(?P<after>\d{1,3}(?:,\d{3})+|\d+) (?:usd|us dollars)\b"
)
_CLOCK = re.compile(
    r"(?<![\d:])(?P<hour>\d{1,2}):(?P<minute>\d{2})(?![\d:])(?: ?(?P<half>am|pm)\b)?"
    r"|(?<![\d:])(?P<bare>\d{1,2}) ?(?P<bare_half>am|pm)\b"
    r"|\b(?:12 )?(?P<noon>noon|midday)\b"
)
_LENGTH = re.compile(
    rf"\b(?P<hours>an|a|{_NUMBER}) hours?(?: and (?:(?P<part>a quarter|a half|three quarters)"
    rf"|(?P<more>{_NUMBER}) minutes?))?\b"
    rf"|\b(?P<halves>{_NUMBER}) and a half hours\b"
    rf"|\b(?P<minutes>{_NUMBER}) minutes?\b"
)
_TIER = r"(?:[123]|one|two|three)\b"
_TIERS = re.compile(rf"\btiers? (?P<tiers>{_TIER}(?:(?:, and |, | and | or )(?:tiers? )?{_TIER})*)")
_CODE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_PLAIN = "[A-Za-z0-9&]"  # no other letter or digit: a small raised 2 is a footnote and no part of a name
_NAME = rf"[A-Z]{_PLAIN}*(?:(?: [-\u2013&] | and | |-)[A-Z]{_PLAIN}*(?:-{_PLAIN}+)?)*"
_QUEUE = re.compile(rf"(?P<name>{_NAME}) queue\b|\bqueue (?:named|called) [\"“](?P<quoted>{_NAME})[\"”]")


def _number(words: str) -> int:
    parts = re.split(r"[ -]", words)
    if len(parts) == 2 and not (_NUMBERS[parts[0]] >= 20 and _NUMBERS[parts[1]] < 10):
        return 0  # "twenty twelve" is no number
    return sum(int(part) if part.isdigit() else _NUMBERS[part] for part in parts)


def _money(found: re.Match[str]) -> object:
    return int((found["before"] or found["after"]).replace(",", ""))


def _clock(found: re.Match[str]) -> object:
    if found["noon"]:
        return time(12)
    hour, half = int(found["hour"] or found["bare"]), found["half"] or found["bare_half"]
    if (half and not 1 <= hour <= 12) or (hour, half) == (12, "am"):
        return None  # midnight ends one day and starts the next
    if not half and len(found["hour"]) == 1:
        return None  # to most readers "4:00", with no half of the day, is four in the afternoon
    hour = hour % 12 + (12 if half == "pm" else 0) if half else hour
    minute = int(found["minute"] or 0)
    return time(hour, minute) if hour < 24 and minute < 60 else None


def _length(found: re.Match[str]) -> object:
    named = [found[each] for each in ("minutes", "halves", "hours", "more") if found[each]]
    numbers = [1 if each in ("a", "an") else _number(each) for each in named]
    if 0 in numbers:
        return None
    if found["minutes"]:
        return numbers[0]
    part = _PART_OF_AN_HOUR[found["part"].removeprefix("a ")] if found["part"] else 0
    return numbers[0] * 60 + part + sum(numbers[1:]) + (30 if found["halves"] else 0)


def _tiers(found: re.Match[str]) -> object:
    named = re.findall(_TIER, found["tiers"])
    return tuple(int(each) if each.isdigit() else _NUMBERS[each] for each in named)


_MARKS: tuple[tuple[str, re.Pattern[str], Callable[[re.Match[str]], object]], ...] = (
    ("money", _MONEY, _money),
    ("time", _CLOCK, _clock),
    ("length", _LENGTH, _length),
    ("tiers", _TIERS, _tiers),
)


@dataclass(frozen=True, slots=True)
class _Sentence:
    text: str  # in lower case with no full stop, and each value replaced by its mark, such as `<time>`
    marks: tuple[_Mark, ...]  # in the order they stand


def _marked(sentence: str) -> _Sentence:
    """Names first: a code and a queue are known by their capitals."""
    if re.search("[<>#]", sentence):  # it would be taken for a mark
        return _Sentence(sentence, ())
    found: list[_Mark] = []

    def keep(kind: str, value: object) -> str:
        found.append(_Mark(kind, value))
        return f"<{kind}#{len(found) - 1}>"

    text = re.sub(r"\b([ap])\.m\.", r"\1m", sentence)
    text = _QUEUE.sub(
        lambda hit: f"{keep('queue', hit['quoted'] or hit['name'].removeprefix('The '))} queue", text
    )
    text = _CODE.sub(lambda hit: keep("code", hit[0]), text).lower()
    for kind, pattern, value in _MARKS:
        text = pattern.sub(partial(_keep_value, keep, kind, value), text)
    order = [int(number) for number in re.findall(r"<\w+#(\d+)>", text)]
    text = re.sub(r"#\d+>", ">", text).removesuffix(".")
    return _Sentence(text, tuple(found[number] for number in order))


def _keep_value(
    keep: Callable[[str, object], str],
    kind: str,
    value: Callable[[re.Match[str]], object],
    found: re.Match[str],
) -> str:
    return keep(kind, value(found))


# ---------- the forms of a sentence that states a value ----------
def _pairs(marks: Iterable[_Mark], one: str, other: str) -> list[tuple[object, object]]:
    """Each `one` with its `other`: "USD 650 for Tier 2, USD 900 for Tier 1", or the other way round. None
    unless the two take turns: "Tier 1 and Tier 2: USD 900 and USD 650" is not paired by guessing."""
    turns = [mark for mark in marks if mark.kind in (one, other)]
    if len(turns) % 2 or any(a.kind == b.kind for a, b in pairwise(turns)):
        return []
    return [
        (a.value, b.value) if a.kind == one else (b.value, a.value)
        for a, b in zip(turns[::2], turns[1::2], strict=True)
    ]


def _limits(sentence: _Sentence) -> Read:
    pairs = _pairs(sentence.marks, "tiers", "money")
    named = [(tier, usd) for tiers, usd in pairs if isinstance(tiers, tuple) for tier in tiers]
    every_tier_once = sorted(tier for tier, _ in named) == [1, 2, 3]
    return {"limits by tier": tuple(sorted(named))} if every_tier_once else {}


_WORK: Mapping[str, Value] = {"administration": "administration code", "training": "training code"}


def _codes(sentence: _Sentence) -> Read:
    codes = iter(sentence.marks)
    turns = [
        next(codes) if hit["code"] else _Mark("work", hit["work"])
        for hit in re.finditer(r"(?P<code><code>)|internal (?P<work>\w+)", sentence.text)
    ]
    pairs = _pairs(turns, "work", "code")
    return {_WORK[str(work)]: code for work, code in pairs} if len(dict(pairs)) == len(pairs) else {}


def _in_order(*values: Value) -> Callable[[_Sentence], Read]:
    """The first mark is the first value, and so on."""

    def read(sentence: _Sentence) -> Read:
        return dict(zip(values, (mark.value for mark in sentence.marks), strict=True))

    return read


def _form(pattern: str) -> re.Pattern[str]:
    """`{NAME}` stands for a part below, and a space for one space."""
    while "{" in pattern:
        pattern = re.sub(r"\{([A-Z_]+)\}", lambda hit: f"(?:{_PARTS[hit[1]]})", pattern)
    return re.compile(pattern)


_PARTS = {
    "AND": r",? and |, |; |,? or ",
    "UP_TO": r"up to and including|up to|no more than|not more than|at most|a maximum of",
    "FOR_TIERS": r"for (?:a )?<tiers>(?: destinations?| cities)?",
    "LIMITS": r"<money> {FOR_TIERS}(?:{AND}(?:{UP_TO} )?<money> {FOR_TIERS})*",
    "EVENT": r"(?:business )?(?:event|meeting)",
    "STARTS": r"starts|begins",
    "ENDS": r"ends|finishes",
    "WHEN_IT": r"for an {EVENT} that|(?:if|when|whenever) (?:an|the) {EVENT}",
    "WHO": r"(?:the employee )?(?:must |should )?",
    "GO": r"travels?|fly|flies|leaves?|departs?",
    "GO_THE_DAY_BEFORE": r"{WHO}{GO} (?:on )?the (?:day before|previous day)",
    "EARLY": r"{STARTS} (?:before|earlier than) <time>",
    "IN_TIME": r"{ENDS} (?:by|at or before|no later than) <time>",
    "AT_LEAST": r"at least|no less than|a minimum of",
    "ITS_START": r"the {EVENT} {STARTS}|the start of the {EVENT}",
    "ITS_END": r"the {EVENT} {ENDS}|the end of the {EVENT}",
    "LONG_AFTER_IT": r"{AT_LEAST} <length> after {ITS_END}",
    "LONG_BEFORE_IT": r"(?:{AT_LEAST} <length>|no later than <length>|<length> or more) before {ITS_START}",
    "SAME_DAY": r"{WHO}returns? (?:on )?the same day",
    "ELSE_NEXT_DAY": r"(?:otherwise|in all other cases),? {WHO}returns? (?:on )?the (?:next|following) day",
    "HELD": r"(?:if|when|where) the employee already (?:holds|has) the level they need"
    r" and says it used to work",
    "SEND": r"(?:raise|open|send) an incident{INCIDENT} (?:to|in|with) the <queue> queue"
    r"(?: \(state open_service_desk\))?",
    "INCIDENT": r"(?: \(ticket type incident(?:, state open_service_desk)?\))?",
    "WORK": r"internal (?:administration|training)",
}
_FORMS: Mapping[Workflow, tuple[tuple[re.Pattern[str], Callable[[_Sentence], Read]], ...]] = {
    "timesheet": (
        (
            _form(r"(?:charge )?{WORK}(?: goes| is charged)? to <code>(?:{AND}{WORK}(?: goes)? to <code>)?"),
            _codes,
        ),
        (_form(r"use <code> for {WORK}(?:{AND}(?:use )?<code> for {WORK})?"), _codes),
    ),
    "travel": (
        (_form(r"standard approval applies {UP_TO} {LIMITS}"), _limits),
        (
            _form(
                r"standard approval covers an estimate of {UP_TO} {LIMITS}(?:, the limit itself included)?"
            ),
            _limits,
        ),
        (_form(r"a trip gets standard approval if its estimate is {UP_TO} {LIMITS}"), _limits),
        (_form(r"the (?:standard )?approval limits? (?:is|are) {LIMITS}"), _limits),
        (_form(r"{WHEN_IT} {EARLY}, {GO_THE_DAY_BEFORE}"), _in_order("departure cut-off")),
        (_form(r"{GO_THE_DAY_BEFORE} {WHEN_IT} {EARLY}"), _in_order("departure cut-off")),
        (
            _form(
                r"{WHEN_IT} {IN_TIME}, {SAME_DAY} on a flight that (?:leaves|departs) {LONG_AFTER_IT}"
                r"(?:; {ELSE_NEXT_DAY})?"
            ),
            _in_order("return cut-off", "departure buffer"),
        ),
        (_form(r"{WHEN_IT} {IN_TIME}, {SAME_DAY}(?:; {ELSE_NEXT_DAY})?"), _in_order("return cut-off")),
        (_form(r"the return flight must (?:leave|depart) {LONG_AFTER_IT}"), _in_order("departure buffer")),
        (_form(r"the outbound flight must (?:arrive|land) {LONG_BEFORE_IT}"), _in_order("arrival buffer")),
        (
            _form(r"choose an outbound flight that (?:arrives|lands) {LONG_BEFORE_IT}"),
            _in_order("arrival buffer"),
        ),
    ),
    "it": (
        (_form(r"{HELD}, {SEND}"), _in_order("service desk queue")),
        (_form(r"{SEND} {HELD}"), _in_order("service desk queue")),
    ),
}


# ---------- the reviewed copy ----------
_VALUES_HERE = re.compile(r"\{[\w ,-]+\}\.?")
_ISO_DATE = re.compile(r"\b\d{4}-\d\d-\d\d\b")


@dataclass(frozen=True, slots=True)
class _Policy:
    header: tuple[str, ...]  # the title and the sentences under it, with no ID and no date
    sentences: tuple[str, ...]  # of the clauses


def _sentences(text: str) -> tuple[str, ...]:
    return tuple(re.split(r"(?<=[.!?])\s+(?=[A-Z{])", " ".join(text.split()))) if text.strip() else ()


def _parsed(text: str) -> _Policy:
    text = re.sub("[\u2018\u2019]", "'", re.sub("[\u201c\u201d]", '"', text))
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    under = list(takewhile(bool, lines[1:]))
    header = (lines[0], *_sentences("\n".join(under)))
    clauses = re.split(r"(?m)^\d+\.\s+", "\n".join(lines[1 + len(under) :]))
    return _Policy(
        header=tuple(_ISO_DATE.sub("<date>", _CODE.sub("<id>", each)) for each in header),
        sentences=tuple(each for clause in clauses for each in _sentences(clause)),
    )


def _stated(sentence: str, workflow: Workflow) -> Read:
    """What the sentence states, when it fits one of the forms from its first word to its last."""
    marked = _marked(sentence)
    if any(mark.value is None for mark in marked.marks):
        return {}
    return next((read(marked) for form, read in _FORMS[workflow] if form.fullmatch(marked.text)), {})


def _values(served: _Policy, reviewed: _Policy, workflow: Workflow) -> Read | None:
    """What the policy states. None: some other sentence of it is not the one that was reviewed."""
    read, others = Read(), list[str]()
    for sentence in served.sentences:
        found = _stated(sentence, workflow)
        if any(value in read and read[value] != stated for value, stated in found.items()):
            return None
        read |= found
        if not found:
            others.append(sentence)
    known = [each for each in reviewed.sentences if not _VALUES_HERE.fullmatch(each)]
    return read if served.header == reviewed.header and others == known else None


# ---------- which policies count ----------
# A sentence nobody reviewed, in any other policy, may change a value when it speaks of any of these. The
# lists are wide on purpose: a workflow left alone costs less than a wrong value.
_SUBJECT: Mapping[Workflow, re.Pattern[str]] = {
    "timesheet": re.compile(
        r"\b(?:timesheets?|time|hours|charg\w+|codes?|training|courses?|learning|admin\w*|internal|int)\b",
        re.IGNORECASE,
    ),
    "travel": re.compile(
        r"\b(?:travel\w*|trips?|journeys?|fly|flies|flying|flights?|fares?|airfares?|hotels?|lodging|nights"
        r"|(?:a|per|each) night"
        r"|stays?|stay overnight|visit\w*|meetings?|events?|clients?|destinations?|tiers?|limits?|caps?"
        r"|thresholds?|approv\w+|exceptions?|estimates?|itinerar\w+|depart\w*|arriv\w+|return\w*|abroad)\b",
        re.IGNORECASE,
    ),
    "it": re.compile(
        r"\b(?:access\w*|tickets?|incidents?|queues?|service desk|permissions?|resources?|log ?ins?"
        r"|identity)\b",
        re.IGNORECASE,
    ),
}


def read_policies(texts: Mapping[Id, str], on: date, reviewed: Mapping[Id, str]) -> PolicyReading:
    """Pure: the served texts, the day the run works for, and the reviewed copy. A policy is known by what it
    says and not by its ID."""
    served = {policy_id: _parsed(text) for policy_id, text in texts.items()}
    known = [_parsed(text) for text in reviewed.values()]
    in_force = {i for i, header in policy_headers(texts, on).items() if header.status == "in_force"}
    seen = {sentence for policy in known for sentence in (*policy.header, *policy.sentences)}
    read, own, unread = Read(), dict[Workflow, Id](), dict[Workflow, tuple[Value, ...]]()
    for workflow, wanted in VALUES.items():
        [copy] = [each for each in known if f"{{{wanted[0]}" in " ".join(each.sentences)]
        found = {i: values for i in in_force if (values := _values(served[i], copy, workflow))}
        policy_id, values = next(iter(found.items()), ("", Read()))
        unreviewed = (
            sentence
            for other, policy in served.items()
            if other not in found
            for sentence in {*policy.header, *policy.sentences} - seen
            if not any(_stated(sentence, another) for another in VALUES if another != workflow)
        )
        if len(found) != 1 or any(_SUBJECT[workflow].search(each) for each in unreviewed):
            values = {}
        if missing := tuple(value for value in wanted if value not in values):
            unread[workflow] = missing
            continue
        own[workflow] = policy_id
        read |= values
    general = policies_for_every_request(texts, on)
    governing = {workflow: tuple(sorted({*general, policy_id})) for workflow, policy_id in own.items()}
    return PolicyReading(_params(read), _internal(read), governing, unread)


_EVERY_REQUEST = re.compile(r"applies to (?:every|all|any|each) requests?\b", re.IGNORECASE)


# ---------- a request that the pilot does not cover ----------
def policies_for_every_request(texts: Mapping[Id, str], on: date) -> tuple[Id, ...]:
    """Those in force that say they apply to every request, covered or not."""
    in_force = (i for i, header in policy_headers(texts, on).items() if header.status == "in_force")
    return tuple(sorted(i for i in in_force if any(map(_EVERY_REQUEST.match, _parsed(texts[i]).header))))


_A_WORD = re.compile(r"(?<![<\w])[^\W\d_]+")  # not the word in a mark such as `<date>`
# Where a sentence stops naming its subject and starts to say what happens to it.
_SUBJECT_ENDS = re.compile(
    r"\b(?:am|is|are|was|were|be|has|have|had|do|does|did|can|cannot|could|may|might|must|should|shall|will"
    r"|would|need|needs|go|goes|not|to|through|with|in|by|via|from|at|on|under|before|after)\b",
    re.IGNORECASE,
)
# They stand beside a subject and name none. The first is the end of "the manager's".
_SMALL = (
    "s i me my we us our you your he she it its they their this that these those a an the all any each every"
    " some no new other and or of for"
)
_SMALL_WORDS = frozenset(_SMALL.split())


def _words(text: str) -> set[str]:
    """In lower case, and a word that names one thing is the same as the word for many of them."""
    said = {word.lower() for word in _A_WORD.findall(text)}
    return {word.removesuffix("s") for word in said - _SMALL_WORDS}


def _subject(policy: _Policy) -> set[str]:
    """Its title and what its sentences are about: "Parking permits are given out by the front desk." """
    return _words(" ".join((policy.header[0], *(_SUBJECT_ENDS.split(each)[0] for each in policy.sentences))))


def policy_ruling_out(request: str, texts: Mapping[Id, str], on: date) -> Id | None:
    """The policy that puts the subject of the request out of scope. None unless exactly one does.

    A word that another policy uses too, such as "request", does not set a subject apart.
    """
    headers = policy_headers(texts, on)
    outside = [policy_id for policy_id, header in headers.items() if header.status == "out_of_scope"]
    elsewhere = _words("\n".join(text for policy_id, text in texts.items() if policy_id not in outside))
    asked = _words(request) - elsewhere
    begun = [policy_id for policy_id in outside if (headers[policy_id].effective or date.max) <= on]
    found = [policy_id for policy_id in begun if asked & _subject(_parsed(texts[policy_id]))]
    return found[0] if len(found) == 1 else None  # with two, it is not clear which one


def _params(read: Read) -> PolicyParams:
    return PolicyParams.model_validate(
        {
            "limit_usd_by_tier": read.get("limits by tier", ()),
            "same_day_departure_from": read.get("departure cut-off", time.max),
            "same_day_return_until": read.get("return cut-off", time.min),
            "arrival_buffer_minutes": read.get("arrival buffer", 0),
            "departure_buffer_minutes": read.get("departure buffer", 0),
            "service_desk_queue": read.get("service desk queue", "unread"),
        }
    )


def _internal(read: Read) -> InternalCharge:
    codes = (str(read.get(each, "unread")) for each in VALUES["timesheet"])
    return InternalCharge(*codes)
