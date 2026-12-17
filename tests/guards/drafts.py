import json
import random
from dataclasses import dataclass
from typing import Any

from core import contracts as c
from core.contracts import WriteKind

SEED = 20261217
COUNT = 2000
ODD_COUNT = 500
WORKFLOWS = ("timesheet", "travel", "it")
TEXT_FIELDS = {
    "timesheet": ("employee_id", "week_start"),
    "travel": ("employee_id", "option_id", "charge_code"),
    "it": ("employee_id", "ticket_type", "resource_id", "access_level", "queue"),
}
OR_EMPTY_FIELDS = {"timesheet": (), "travel": ("request_id",), "it": ("existing_ticket",)}
DAYS = tuple(f"2031-03-{d:02d}" for d in range(3, 10))
CODES = ("C-1", "C-2", "C-3")
UNUSUAL_TEXT = {
    "non_ascii": ("Zoë Ørsted", "東京-7", "Ελλάδα"),
    "combining_mark": ("Zoe\u0308", "e\u0301-1", "n\u0303o"),
    "astral": ("\U0001f6eb-1", "\U0001d49c", "\U00020000"),
    "lone_surrogate": ("X\ud83d", "\udc00-1", "a\ud800b"),
    "control": ("a\x00b", " padded ", "tab\tC-1", "line\nbreak"),
}
INPUT_CLASSES = frozenset(
    {
        "not_a_dict",
        "unknown_workflow",
        "missing_field",
        "empty_string",
        "falsy_optional",
        "extra_field",
        "wrong_type_none",
        "wrong_type_bool",
        "wrong_type_float",
        "wrong_type_nan",
        "wrong_type_str_number",
        "wrong_type_list",
        "wrong_type_object",
        "wrong_type_int",
        "wrong_type_big_int",
        "wrong_type_text",
        "bool_as_int",
        "negative_estimate",
        "entries_not_a_list",
        "bad_entry",
        "entry_slot_wrong_type",
        "unusual_entry_day",
        "negative_minutes",
        "zero_minutes",
        "repeated_entry",
        "split_entry",
        "unsorted_entries",
        "empty_entries",
        *UNUSUAL_TEXT,
    }
)

DRAFTS: dict[str, dict[str, Any]] = {
    "timesheet": {
        "workflow": "timesheet",
        "employee_id": "E-1",
        "week_start": "2031-03-03",
        "entries": [{"day": "2031-03-03", "code": "C-1", "minutes": 60}],
    },
    "travel": {
        "workflow": "travel",
        "employee_id": "E-1",
        "request_id": "",
        "option_id": "O-1",
        "estimate_usd": 700,
        "charge_code": "C-1",
        "exception": False,
    },
    "it": {
        "workflow": "it",
        "employee_id": "E-1",
        "ticket_type": "access_request",
        "resource_id": "R-1",
        "access_level": "read",
        "queue": "Q-1",
        "existing_ticket": "",
    },
}

KINDS: dict[tuple[str, str], WriteKind] = {
    ("timesheet", "create"): "timesheet_create",
    ("travel", "create"): "travel_create",
    ("travel", "amend"): "travel_amend",
    ("it", "create"): "ticket_create",
    ("it", "comment"): "ticket_comment",
}
EXTRAS: dict[WriteKind, c.WriteExtras] = {
    "timesheet_create": c.TimesheetExtras(),
    "travel_create": c.TripExtras.model_validate_json(
        '{"origin_city": "A", "destination_city": "B", "depart_date": "2031-03-03",'
        ' "return_date": "2031-03-04", "justification": "Client meeting"}'
    ),
    "travel_amend": c.AmendmentExtras(justification="New price"),
    "ticket_create": c.TicketExtras(summary="Access request"),
    "ticket_comment": c.CommentExtras(text="Follow-up on this request"),
}


@dataclass(frozen=True)
class Generated:
    draft: Any
    classes: frozenset[str]


class _Draw:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.classes: set[str] = set()

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def text(self) -> str:
        if self.chance(0.06):
            self.classes.add("empty_string")
            return ""
        if self.chance(0.16):
            kind = self.rng.choice(sorted(UNUSUAL_TEXT))
            self.classes.add(kind)
            return self.rng.choice(UNUSUAL_TEXT[kind])
        return f"ID-{self.rng.randrange(1000)}"

    def wrong(self) -> Any:
        kinds = ("none", "bool", "float", "nan", "str_number", "list", "object", "int", "big_int", "text")
        kind = self.rng.choice(kinds)
        self.classes.add(f"wrong_type_{kind}")
        return {
            "none": None,
            "bool": self.rng.random() < 0.5,
            "float": self.rng.choice((0.0, 1.0, 712.5, -3.25)),
            "nan": self.rng.choice((float("nan"), float("inf"))),
            "str_number": self.rng.choice(("712", "0", "-1", "1e3")),
            "list": self.rng.choice(([], ["a"], [1, 2])),
            "object": self.rng.choice(({}, {"k": "v"})),
            "int": self.rng.choice((0, 7, -1)),
            "big_int": self.rng.choice((2**63, -(2**64) - 1)),
            "text": self.text() if kind == "text" else "",
        }[kind]

    def field(self, out: dict[str, Any], name: str, value: Any) -> None:
        if self.chance(0.06):
            self.classes.add("missing_field")
        elif self.chance(0.1):
            out[name] = self.wrong()
        else:
            out[name] = value

    def or_empty(self, out: dict[str, Any], name: str) -> None:
        if self.chance(0.3):
            self.classes.add("falsy_optional")
            out[name] = self.rng.choice(("", None, 0, False, [], {}))
        else:
            self.field(out, name, self.text())

    def entry(self) -> Any:
        if self.chance(0.03):
            self.classes.add("bad_entry")
            return self.rng.choice(
                (
                    "not an entry",
                    {"day": DAYS[0], "code": CODES[0]},
                    {"day": 3, "code": CODES[0], "minutes": 60},
                    {"day": DAYS[0], "code": None, "minutes": 60},
                    {"day": DAYS[0], "code": CODES[0], "minutes": "60"},
                    {"day": DAYS[0], "code": CODES[0], "minutes": 60.0},
                )
            )
        if self.chance(0.04):
            self.classes.add("entry_slot_wrong_type")
            if self.chance(0.3):
                return self.wrong()
            broken: dict[str, Any] = {
                "day": self.rng.choice(DAYS),
                "code": self.rng.choice(CODES),
                "minutes": 60,
            }
            broken[self.rng.choice(sorted(broken))] = self.wrong()
            return broken
        minutes = self.rng.choice((15, 30, 60, 90, 240, 480))
        if self.chance(0.08):
            self.classes.add("zero_minutes")
            minutes = 0
        elif self.chance(0.02):
            self.classes.add("negative_minutes")
            minutes = -30
        elif self.chance(0.02):
            self.classes.add("bool_as_int")
            minutes = True
        code = self.text() if self.chance(0.1) else self.rng.choice(CODES)
        day = self.rng.choice(DAYS)
        if self.chance(0.05):
            self.classes.add("unusual_entry_day")
            day = self.text()
        found: dict[str, Any] = {"day": day, "code": code, "minutes": minutes}
        if self.chance(0.05):
            self.classes.add("extra_field")
            found["note"] = self.text()
        return found

    def entries(self) -> list[Any]:
        found = [self.entry() for _ in range(self.rng.randrange(7))]
        whole = [
            e for e in found if isinstance(e, dict) and isinstance(e.get("minutes"), int) and e["minutes"] > 1
        ]
        if whole and self.chance(0.3):
            self.classes.add("split_entry")
            first = self.rng.choice(whole)
            part = self.rng.randrange(1, first["minutes"])
            found += [{**first, "minutes": part}]
            first["minutes"] -= part
        self.rng.shuffle(found)
        keys = [(e["day"], e["code"]) for e in found if isinstance(e, dict) and {"day", "code"} <= e.keys()]
        if len(set(map(repr, keys))) < len(keys):
            self.classes.add("repeated_entry")
        if all(isinstance(k[0], str) and isinstance(k[1], str) for k in keys) and keys != sorted(keys):
            self.classes.add("unsorted_entries")
        if not found:
            self.classes.add("empty_entries")
        return found

    def draft(self, workflow: str) -> dict[str, Any]:
        out: dict[str, Any] = {"workflow": workflow}
        for name in TEXT_FIELDS[workflow]:
            self.field(out, name, self.text())
        for name in OR_EMPTY_FIELDS[workflow]:
            self.or_empty(out, name)
        if workflow == "timesheet":
            if self.chance(0.05):
                self.classes.add("entries_not_a_list")
                out["entries"] = self.rng.choice((None, {}, "entries", 3, True))
            else:
                self.field(out, "entries", self.entries())
        if workflow == "travel":
            estimate = self.rng.choice((0, 712, 1250, 10**12))
            if self.chance(0.05):
                self.classes.add("negative_estimate")
                estimate = -5
            elif self.chance(0.03):
                self.classes.add("bool_as_int")
                estimate = True
            self.field(out, "estimate_usd", estimate)
            self.field(out, "exception", self.chance(0.5))
        if self.chance(0.05):
            self.classes.add("extra_field")
            out["note"] = self.text()
        keys = list(out)
        self.rng.shuffle(keys)
        return {key: out[key] for key in keys}

    def odd(self) -> Any:
        if self.chance(0.4):
            self.classes.add("not_a_dict")
            return self.rng.choice((None, True, 0, 1.5, "draft", [], [{"workflow": "it"}]))
        self.classes.add("unknown_workflow")
        found = self.draft(self.rng.choice(WORKFLOWS))
        workflow = self.rng.choice(
            ("", "Timesheet", "TRAVEL", "expenses", None, 1, ["it"], "missing", "other")
        )
        if workflow == "missing":
            del found["workflow"]
        else:
            found["workflow"] = (
                (self.wrong() if self.chance(0.5) else self.text()) if workflow == "other" else workflow
            )
        return found


def _wire(value: Any) -> Any:
    """What the service holds after json.loads: lists, not tuples. A lone surrogate survives."""
    return json.loads(json.dumps(value))


def _generated(rng: random.Random, make: str) -> Generated:
    draw = _Draw(rng)
    draft = draw.odd() if make == "odd" else draw.draft(make)
    return Generated(_wire(draft), frozenset(draw.classes))


def generated_drafts(make: str, count: int, seed: int = SEED) -> list[Generated]:
    """`make` is a workflow, or "odd" for drafts that are not an object or name no known workflow."""
    rng = random.Random(f"{seed}:{make}")
    return [_generated(rng, make) for _ in range(count)]


STORED_FIELDS = {
    "travel_amend": ("employee_id", "charge_code"),
    "ticket_comment": ("employee_id", "ticket_type", "resource_id", "access_level", "queue"),
}


def generated_stored(kind: str, count: int, seed: int = SEED) -> list[tuple[str, dict[str, Any]]]:
    rng = random.Random(f"{seed}:{kind}")
    found = []
    for _ in range(count):
        draw = _Draw(rng)
        body = {name: draw.wrong() if draw.chance(0.1) else draw.text() for name in STORED_FIELDS[kind]}
        found.append((draw.text() or "R-1", _wire(body)))
    return found
