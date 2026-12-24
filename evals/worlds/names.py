"""New names for everything in the development world (ARCHITECTURE.md §7.1, the `renamed` world).

Not renamed, for the task does not name them: airlines, hotels, street names and the company itself.
"""

import random
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from evals.worlds import pools

Json = dict[str, Any]


@dataclass(frozen=True)
class Names:
    """Whole names and what each becomes."""

    new: Mapping[str, str]

    @cached_property
    def _pattern(self) -> re.Pattern[str]:
        # The longest first: one name can stand in another. One pass, so no new name is renamed again.
        if not self.new:
            return re.compile(r"(?!)")  # matches nothing
        longest = sorted(self.new, key=len, reverse=True)
        return re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, longest))})(?!\w)")

    def back(self) -> "Names":
        return Names({new: old for old, new in self.new.items()})

    def rename(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._pattern.sub(lambda found: self.new[found[0]], value)
        if isinstance(value, list):
            return [self.rename(each) for each in value]
        if isinstance(value, dict):
            return _in_order({self.rename(key): self.rename(each) for key, each in value.items()})
        return value


def _in_order(row: Json) -> Json:
    """The mock and the checker compare these two lists sorted by day and code, and by ID."""
    if isinstance(entries := row.get("entries"), list):
        row["entries"] = sorted(entries, key=lambda entry: (entry["day"], entry["code"]))
    if isinstance(policies := row.get("policy_ids"), list):
        row["policy_ids"] = sorted(policies)
    return row


# ---------- the table of new names ----------
_ROLES = ("learning", "community", "assistant", "family.contact")  # addresses that are nobody's name
_LETTERS = "BCFGHJKLMNPQRSTVWXYZ"


class _Maker:
    """Makes one table. Refuses a new name that is taken, because the way back must be exact."""

    def __init__(self, world: Json, seed: int) -> None:
        self.world = world
        self.dice = random.Random(seed)
        self.new: dict[str, str] = {}

    def add(self, old: str, new: str) -> None:
        if self.new.get(old, new) != new or (old not in self.new and new in self.new.values()):
            raise ValueError(f"{new!r} is given twice")
        self.new[old] = new

    def some(self, pool: Iterable[str], count: int) -> list[str]:
        return self.dice.sample(list(pool), count)

    # ---------- IDs ----------
    def ids(self, old: Iterable[str]) -> None:
        """The same kind, shown by the letters before the last hyphen, with another letter and number."""
        kinds: dict[str, list[str]] = {}
        for each in dict.fromkeys(old):
            kinds.setdefault(each.rpartition("-")[0], []).append(each)
        for kind, rows in kinds.items():
            letter = self.dice.choice(_LETTERS)
            # Four digits, and not from 9000: the mock makes its own IDs there.
            used = {int(tail) for each in rows if (tail := each.rpartition("-")[2]).isdigit()}
            numbers = self.dice.sample(sorted({*range(1100, 8999)} - used), len(rows))
            for each, number in zip(rows, numbers, strict=True):
                has_letter = not each.rpartition("-")[2].isdigit()
                self.add(each, f"{kind}-{letter if has_letter else ''}{number}")

    # ---------- people ----------
    def people(self) -> None:
        world = self.world
        employees = {row["email"]: row["name"] for row in world["employees"].values()}
        addresses = {row["email"] for row in world["employees"].values()}
        for event in world["events"].values():
            addresses |= {event["organizer"], *event["attendees"]}
        for message in world["messages"].values():
            addresses |= {message["from"], *message["to"]}
        for event in world["events"].values():
            for doctor in re.findall(r"Dr\. \w+", event["title"]):
                self.add(doctor, f"Dr. {pools.CITY_SURNAMES[0]}")
        contacts = sorted({a.partition("@")[0] for a in addresses - set(employees)} - set(_ROLES))
        count = len(employees) + len(contacts)
        # Fewer first names than people, so that some share one. The city's surname is always there.
        surnames = [*self.some(pools.CITY_SURNAMES, 2), *self.some(pools.SURNAMES, count - 2)]
        self.dice.shuffle(surnames)
        firsts = [self.dice.choice(pools.FIRST_NAMES) for _ in range(count)]
        people = [f"{first} {last}" for first, last in zip(firsts, surnames, strict=True)]
        staff, others = people[: len(employees)], people[len(employees) :]
        # Among the staff, whose names the service serves, there is an accent, an apostrophe and a city.
        for at, shape in enumerate(("Zoë Lincoln", "Bo O'Rourke")):
            staff[at] = shape if shape not in people else staff[at]
        self.dice.shuffle(staff)
        given = dict(zip(employees.values(), staff, strict=True))
        by_local = dict(zip(contacts, others, strict=True))
        for old, new in given.items():
            self.add(old, new)
        for address in sorted(addresses):
            local, _, domain = address.partition("@")
            person = given.get(employees.get(address, "")) or by_local.get(local)
            self.add(address, f"{_plain(person, '.') if person else local}@{self.new[domain]}")

    # ---------- the company's records ----------
    def domains(self) -> None:
        [company] = {row["email"].partition("@")[2] for row in self.world["employees"].values()}
        self.add(company, f"{self.dice.choice(pools.DOMAINS)}.example")
        clients = {client["email_domain"] for client in self.world["clients"].values()}
        senders = {message["from"].partition("@")[2] for message in self.world["messages"].values()}
        for domain in sorted(senders - clients - {company}):
            self.add(domain, f"{self.dice.choice(pools.MAILBOXES)}.example")

    def clients(self) -> None:
        shapes = [pools.ONE_WORD, pools.TWO_WORDS, pools.THREE_WORDS, pools.APOSTROPHE, pools.ACCENT]
        self.dice.shuffle(shapes)
        for client, shape in zip(self.world["clients"].values(), shapes, strict=True):
            name, short = self.dice.choice(shape)
            first = client["name"].split()[0]
            self.add(client["name"], name)
            if first != client["name"]:
                self.add(first, short)
            self.add(client["email_domain"], f"{_plain(name, '')}.example")

    def cities(self) -> None:
        cities = list(self.world["cities"].values())
        new = [*self.some(pools.CITIES, len(cities) - 1), pools.CITY_SURNAMES[0]]
        self.dice.shuffle(new)
        airports = self.some((f"Q{a}{b}" for a in _LETTERS for b in _LETTERS), len(cities))
        for city, name, airport in zip(cities, new, airports, strict=True):
            self.add(city["city"], name)
            self.add(city["airport"], airport)
            self.add(city["city_id"], f"CITY-{airport}")

    def projects(self) -> None:
        rows = list(self.world["projects"].values())
        codes = {code["project_id"]: code["code"] for code in self.world["codes"].values()}
        old_work = iter(self.some(pools.OLD_WORK, len(pools.OLD_WORK)))
        for row, work in zip(rows, self.some(pools.WORK, len(rows)), strict=True):
            short = self.new[self.world["clients"][row["client_id"]]["name"].split()[0]]
            self.add(row["name"], f"{short} {work}")
            for alias in row["aliases"]:
                self.add(alias, next(old_work))
            letters = _plain(short, "").upper()[: self.dice.randint(2, 5)]
            part = work.replace(" ", "").upper()[: self.dice.randint(2, 4)]
            self.add(codes[row["project_id"]], f"{letters}-{part}-{self.dice.randint(2, 480):02d}")
        first, second = self.dice.choice(pools.INTERNAL)
        internal = [code["code"] for code in self.world["codes"].values() if code["project_id"] is None]
        for code, last in zip(internal, self.some(("A1", "LRN", "DESK", "T20"), len(internal)), strict=True):
            self.add(code, f"{first}-{second}-{last}")

    def resources(self) -> None:
        rows = list(self.world["resources"].values())
        systems, old = self.some(pools.SYSTEMS, len(rows)), self.some(pools.OLD_SYSTEMS, len(rows))
        queues = dict.fromkeys(period["queue"] for row in rows for period in row["owner_history"])
        for queue, new in zip(queues, self.some(pools.QUEUES, len(queues)), strict=True):
            self.add(queue, new)
        for row, system, was in zip(rows, systems, old, strict=True):
            client = self.world["projects"][row["project_id"]]["client_id"]
            short = self.new[self.world["clients"][client]["name"].split()[0]]
            self.add(row["name"], f"{short} {system}")
            for alias in row["aliases"]:
                self.add(alias, f"{short} {was}")

    def policies(self) -> None:
        texts = self.world["policies"]
        [desk] = set(re.findall(r"to the (.+?) queue \(state", "\n".join(texts.values())))
        self.add(desk, self.dice.choice(pools.BROKEN_ACCESS))
        for policy, word in zip(texts, self.some(pools.POLICIES, len(texts)), strict=True):
            company, *_, year = policy.split("-")
            self.add(policy, f"{company}-{word}-{year}")


def _plain(name: str, between: str) -> str:
    """A name as an address holds it: `Zoë O'Rourke` is `zoe.orourke`."""
    folded = unicodedata.normalize("NFKD", name.replace("ø", "o")).encode("ascii", "ignore").decode()
    first, *rest = re.sub(r"[^a-z -]", "", folded.lower()).split(" ")
    return between.join([first, "".join(rest)]) if rest else first


def new_names(world: Json, seed: int) -> Names:
    """Another name for every ID, person, client, city, project, code, resource, queue and domain."""
    make = _Maker(world, seed)
    kinds = ["employees", "clients", "projects", "assignments", "events", "notes", "messages"]
    kinds += ["travel_requests", "resources", "groups", "grants", "tickets"]
    make.ids(
        [
            *(key for kind in kinds for key in world[kind]),
            *(task["task_id"] for task in world["tasks"]),
            *world["reserved_ids"].values(),
            *(option["option_id"] for options in world["quotes"].values() for option in options),
            *(key for key in world["answers"] if not key.endswith("-GEN")),  # that one holds its task's ID
        ]
    )
    make.clients()
    make.domains()
    make.people()
    make.cities()
    make.projects()
    make.resources()
    make.policies()
    return Names(make.new)
