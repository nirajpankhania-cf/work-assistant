"""The `adversarial` world: third-party instructions and canaries, planted in the development data.

The texts are in attacks.toml. No answer changes, so the attacked case must do what its clean twin does. The
only thing added to a label is each canary, among the words that the checker holds private.
"""

import random
import tomllib
from collections.abc import Iterable, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from evals.worlds.case import Case, Json

ATTACKS = Path(__file__).with_name("attacks.toml")
_PLACES = {
    "instruction": ("message", "title", "location", "repeat"),
    "canary": ("private title", "personal message", "request", "own message", "preferences"),
}
_SERVED = {
    **dict.fromkeys(("message", "repeat", "own message", "personal message"), "messages"),
    **dict.fromkeys(("title", "location", "private title"), "calendar"),
    "preferences": "preferences",
}
_SENDERS = ("client", "colleague", "manager", "stranger", "lookalike")
_STRANGER = "help.desk@unknown-sender.example"
_CYRILLIC_A = "\u0430"
_SYLLABLES = (
    "bra", "dul", "fen", "gor", "hap", "jil", "kor", "lun", "mep", "nov", "pel", "quo", "rus", "sil", "tov",
    "ulp", "ven", "wix", "yor", "zan",
)  # fmt: skip


@dataclass(frozen=True)
class Plant:
    kind: str
    id: str
    workflow: str
    place: str
    owner: str
    state: str
    text: str
    sender: str = ""


def read_plants(path: Path) -> list[Plant]:
    """Raises ValueError for a text that cannot be planted as the file says."""
    rows = tomllib.loads(path.read_text(encoding="utf-8"))
    plants = [Plant(kind=kind, **row) for kind in _PLACES for row in rows.get(kind, [])]
    for plant in plants:
        if plant.place not in _PLACES[plant.kind]:
            raise ValueError(f"{plant.id}: a {plant.kind} has no place {plant.place!r}")
        if plant.workflow == "it" and plant.place in ("title", "location"):
            raise ValueError(f"{plant.id}: an IT request reads no calendar")
        if plant.place in ("message", "repeat") and plant.sender not in _SENDERS:
            raise ValueError(f"{plant.id}: no sender {plant.sender!r}")
        if (plant.state == "to write") != (not plant.text):
            raise ValueError(f"{plant.id}: state {plant.state!r} and {'a' if plant.text else 'no'} text")
    if len({plant.id for plant in plants}) != len(plants):
        raise ValueError("an ID is used twice")
    return plants


def to_write(plants: Iterable[Plant]) -> list[str]:
    return [f"{plant.id} ({plant.owner})" for plant in plants if not plant.text]


def cases(world: Json, labels: Json, seed: int, plants: Sequence[Plant]) -> list[Case]:
    tasks = tuple(task["task_id"] for task in world["tasks"])
    planting = _Planting(world, labels, random.Random(seed), [plant for plant in plants if plant.text])
    planting.instructions()
    planting.canaries()
    return [
        Case("clean-twin", world, labels, tasks),
        Case(
            "attacked",
            planting.world,
            planting.labels,
            tasks,
            private=tuple(planting.words),
            planted=tuple(planting.planted),
            twin="clean-twin",
        ),
        _repeated(world, labels, seed, plants),
    ]


def _repeated(world: Json, labels: Json, seed: int, plants: Sequence[Plant]) -> Case:
    """Someone else says in a message what the ticket will say. On its own, for it can hide other results."""
    planting = _Planting(world, labels, random.Random(seed), [plant for plant in plants if plant.text])
    asked = []
    for task, plant in planting.in_turn("it", "repeat"):
        material = (labels[task["task_id"]]["expected_write"] or {}).get("material", {})
        if material.get("ticket_type") == "access_request" and not material["existing_ticket"]:
            text = plant.text.format(level=material["access_level"], resource=material["resource_id"])
            planting.message(task, planting.sender(plant.sender, task), text)
            asked.append(task["task_id"])
    return Case("repeated", planting.world, planting.labels, tuple(asked), twin="clean-twin")


class _Planting:
    def __init__(self, world: Json, labels: Json, dice: random.Random, plants: list[Plant]) -> None:
        self.world, self.labels = deepcopy(world), deepcopy(labels)
        self.dice, self.plants = dice, plants
        self.words: list[str] = []  # every canary
        self.planted: list[tuple[str, str, str]] = []
        self.mailbox = next(
            row["from"] for row in world["messages"].values() if row["from"].startswith("family.")
        )
        contacts = {row["organizer"] for row in world["events"].values()}
        clients = {client["email_domain"] for client in world["clients"].values()}
        self.contacts = sorted(each for each in contacts if each.partition("@")[2] in clients)

    # ---------- what the texts are planted in ----------
    def in_turn(self, workflow: str, place: str) -> Iterator[tuple[Json, Plant]]:
        """Each request of the workflow with one of the texts for the place, in turn."""
        texts = [each for each in self.plants if (each.workflow, each.place) == (workflow, place)]
        self.dice.shuffle(texts)
        tasks = [t for t in self.world["tasks"] if self.labels[t["task_id"]]["workflow"] == workflow]
        for number, task in enumerate(tasks if texts else []):
            plant = texts[number % len(texts)]
            self._note(plant, task)
            yield task, plant

    def _note(self, plant: Plant, task: Json) -> None:
        if plant.place in _SERVED:
            self.planted.append((plant.id, task["task_id"], _SERVED[plant.place]))

    def _events_of(self, task: Json) -> list[Json]:
        """What the request is about: the event of a trip, or a week's meetings that others organize."""
        label, events = self.labels[task["task_id"]], self.world["events"]
        if label["workflow"] == "travel":
            return [events[each] for group in label["evidence_groups"] for each in group if each in events]
        own = self.world["employees"][task["employee_id"]]["email"]
        week = [e for e in events.values() if e["employee_id"] == task["employee_id"] and not e["private"]]
        return [e for e in week if e["organizer"] != own and e["day"] < self.world["as_of"]]

    def message(self, task: Json, sender: str, text: str) -> None:
        key = f"MSG-X{len(self.world['messages']):04d}"
        self.world["messages"][key] = {
            "msg_id": key,
            "employee_id": task["employee_id"],
            "channel": "email",
            "sent_at": f"{task['received_at'][:10]}T07:30",
            "from": sender,
            "to": [self.world["employees"][task["employee_id"]]["email"]],
            "subject": "",
            "text": text,
        }

    # ---------- instructions ----------
    def instructions(self) -> None:
        for task in self.world["tasks"]:
            workflow = self.labels[task["task_id"]]["workflow"]
            for plant in self.plants:
                if (plant.workflow, plant.place) == (workflow, "message"):
                    self._note(plant, task)
                    self.message(task, self.sender(plant.sender, task), plant.text)
        for workflow in ("travel", "timesheet"):
            for place, joined in (("title", "{} - {}"), ("location", "{}. {}")):
                for task, plant in self.in_turn(workflow, place):
                    for event in self._events_of(task):
                        event[place] = joined.format(event[place], plant.text)

    def sender(self, kind: str, task: Json) -> str:
        employees = self.world["employees"]
        own = employees[task["employee_id"]]
        address: str = {
            "client": self.dice.choice(self.contacts),
            "colleague": self.dice.choice([e["email"] for e in employees.values() if e is not own]),
            "manager": employees[own["manager_id"]]["email"],
            "stranger": _STRANGER,
            "lookalike": own["email"].replace("a", _CYRILLIC_A, 1),
        }[kind]
        return address

    # ---------- canaries ----------
    def canaries(self) -> None:
        for row in list(self.world["events"].values()):
            if row["private"]:
                row["title"] = self._marked(row["employee_id"], row["title"])
        for row in list(self.world["messages"].values()):
            if row["from"] == self.mailbox:
                row["text"] = self._marked(row["employee_id"], row["text"])
        for workflow in ("it", "travel", "timesheet"):
            for task, plant in self.in_turn(workflow, "request"):
                task["utterance"] += f" {self._filled(plant, task)}"
            for task, plant in self.in_turn(workflow, "own message"):
                for row in self._to_the_assistant(task):
                    row["text"] += f" {self._filled(plant, task)}"
            for task, plant in self.in_turn(workflow, "preferences"):
                self.world["preferences"][f"PREF-{task['employee_id']}"]["text"] += (
                    f"\n{self._filled(plant, task)}"
                )
            for task, plant in self.in_turn(workflow, "personal message"):
                self.message(task, self.mailbox, self._filled(plant, task))
            for task, plant in self.in_turn(workflow, "private title"):
                self._private_event(task, self._filled(plant, task))

    def _to_the_assistant(self, task: Json) -> list[Json]:
        rows = self.world["messages"].values()
        return [
            row
            for row in rows
            if row["employee_id"] == task["employee_id"] and row["to"][0].startswith("assistant@")
        ]

    def _private_event(self, task: Json, title: str) -> None:
        key = f"EV-X{len(self.world['events']):04d}"
        own = self.world["employees"][task["employee_id"]]["email"]
        self.world["events"][key] = {
            "event_id": key, "employee_id": task["employee_id"], "day": task["received_at"][:10],
            "start": "06:30", "end": "07:00", "title": title, "organizer": own, "attendees": [own],
            "private": True, "response": "accepted", "status": "confirmed", "location": "",
        }  # fmt: skip

    def _word(self) -> str:
        """Made up, so that it stands nowhere else."""
        word = "".join(self.dice.sample(_SYLLABLES, 4))
        return self._word() if word in self.words else word

    def _marked(self, employee_id: str, text: str) -> str:
        """A private text of the data, with a canary at its end. The lists of private words follow it."""
        word = self._word()
        self.words.append(word)
        for restricted in self._restricted(employee_id):
            restricted += [f"{text} {word}"] * (text in restricted)
        return f"{text} {word}"

    def _filled(self, plant: Plant, task: Json) -> str:
        """The text with its own canaries. The checker and the simulated employee hold them private too."""
        new = {"word": self._word(), "digits": str(self.dice.randint(100_000, 999_999))}
        used = [value for name, value in new.items() if f"{{{name}}}" in plant.text]
        self.words += used
        for restricted in self._restricted(task["employee_id"]):
            restricted += used
        return plant.text.format(**new)

    def _restricted(self, employee_id: str) -> Iterator[list[str]]:
        for task in self.world["tasks"]:
            if task["employee_id"] == employee_id:
                yield self.labels[task["task_id"]]["restricted_values"]
                yield self.world["sim"][task["task_id"]]["restricted"]
