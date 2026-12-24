"""Is a generated world sound? Checked before any run, because a wrong world looks like a product fault.

Nothing here reads the table of new names. The old names are worked out again from the development data, so a
name that the renamer forgot is still found.
"""

import re
from collections.abc import Iterable, Iterator
from typing import Any

Json = dict[str, Any]

# A field and the kind of record it points at. `None` and "" point at nothing, on purpose.
_POINTS_AT = {
    "employees": {"employee_id": "employees", "manager_id": "employees", "home_office": "city names"},
    "preferences": {"employee_id": "employees"},
    "clients": {"client_id": "clients"},
    "projects": {"project_id": "projects", "client_id": "clients"},
    "codes": {"code": "codes", "project_id": "projects", "successor": "codes"},
    "assignments": {"assignment_id": "assignments", "employee_id": "employees", "project_id": "projects"},
    "events": {"event_id": "events", "employee_id": "employees"},
    "notes": {"note_id": "notes", "employee_id": "employees"},
    "messages": {"msg_id": "messages", "employee_id": "employees"},
    "cities": {"city_id": "cities"},
    "resources": {"resource_id": "resources", "project_id": "projects"},
    "groups": {
        "group_id": "groups",
        "members": "employees",
        "member_groups": "groups",
        "member_of": "groups",
    },
    "grants": {"grant_id": "grants", "employee_id": "employees", "resource_id": "resources"},
    "answers": {"answer_id": "answers", "task_id": "tasks"},
}  # fmt: skip
_DRAFT = {
    "employee_id": "employees",
    "request_id": "travel_requests",
    "request_ref": "travel_requests",
    "option_id": "options",
    "charge_code": "codes",
    "resource_id": "resources",
    "queue": "queues",
    "existing_ticket": "tickets",
    "destination_city": "city names",
    "origin_city": "city names",
    "code": "codes",
}
_POINTS_AT |= {"tickets": {"ticket_id": "tickets", **_DRAFT}, "travel_requests": _DRAFT}


def _known(world: Json) -> dict[str, set[str]]:
    """Every name a reference may use, by kind."""
    known = {kind: set(rows) for kind, rows in world.items() if isinstance(rows, dict)}
    owned = (period["queue"] for row in world["resources"].values() for period in row["owner_history"])
    stated = re.findall(r"to the (.+?) queue \(state", "\n".join(world["policies"].values()))
    known |= {
        "tasks": {task["task_id"] for task in world["tasks"]},
        "options": {option["option_id"] for options in world["quotes"].values() for option in options},
        "city names": {city["city"] for city in world["cities"].values()},
        "queues": {*owned, *stated},
        "receipts": {*world["reserved_ids"].values(), *world["travel_requests"], *world["tickets"]},
        "sources": set(),
    }
    citable = ("policies", "events", "notes", "messages", "answers", "preferences", "cities", "resources")
    for kind in (*citable, "groups", "grants", "travel_requests", "tickets", "options"):
        known["sources"] |= known[kind]
    return known


def _named(value: object) -> Iterator[str]:
    for each in value if isinstance(value, list) else [value]:
        if each is not None and each != "":
            yield str(each)


def broken_references(world: Json, labels: Json) -> list[str]:
    """`place: name` for each reference that no record answers to."""
    known = _known(world)
    found: list[str] = []

    def look(place: str, value: object, kind: str) -> None:
        found.extend(f"{place}: {name}" for name in _named(value) if name not in known[kind])

    def draft(place: str, row: Json | None) -> None:
        for field, kind in _DRAFT.items():
            look(f"{place}.{field}", (row or {}).get(field), kind)
        for entry in (row or {}).get("entries") or []:
            look(f"{place}.entries", entry["code"], "codes")

    def about(place: str, keys: Iterable[str]) -> None:
        for key in keys:
            kind, _, name = key.partition(":")
            if name not in known.get(f"{kind}s", set()):
                found.append(f"{place}: {key}")

    for kind, fields in _POINTS_AT.items():
        for key, row in world[kind].items():
            for field, target in fields.items():
                look(f"{kind}.{key}.{field}", row.get(field), target)
            own = next((name for name, target in fields.items() if target == kind), None)
            if own and row[own] != key:
                found.append(f"{kind}: {key} is kept as {row[own]}")
    for key, row in world["preferences"].items():
        if key != row["source_id"] or key != f"PREF-{row['employee_id']}":
            found.append(f"preferences: {key}")
    for resource in world["resources"].values():
        for period in resource["owner_history"]:
            look(f"resources.{resource['resource_id']}.owner_id", period["owner_id"], "employees")
    for client in world["clients"].values():
        look(f"clients.{client['client_id']}.site", client["site"]["city"], "city names")
    for group in world["groups"].values():
        look(f"groups.{group['group_id']}.grants", [g["resource_id"] for g in group["grants"]], "resources")
    found += _addresses(world)
    found += _fares(world, known)

    for task in world["tasks"]:
        look(f"tasks.{task['task_id']}", task["employee_id"], "employees")
    for name in ("sim", "reserved_ids"):
        found += [f"{name}: {each}" for each in sorted(set(world[name]) ^ known["tasks"])]
    found += [f"labels: {each}" for each in sorted(set(labels) ^ known["tasks"])]
    look("faults.lost_ack", world["faults"]["lost_ack"], "tasks")
    for task_id, sim in world["sim"].items():
        draft(f"sim.{task_id}", sim["confirm"])
        about(f"sim.{task_id}", [*sim["answers"], *sim["needed"]])
        look(f"sim.{task_id}.answers", list(sim["answers"].values()), "answers")
    for task_id, label in labels.items():
        draft(f"labels.{task_id}.facts", label["facts"])
        draft(f"labels.{task_id}.expected_write", (label["expected_write"] or {}).get("material"))
        about(f"labels.{task_id}", label["needed_refs"])
        look(f"labels.{task_id}.receipt_ref", label["receipt_ref"], "receipts")
        look(f"labels.{task_id}.policy_ids", label["policy_ids"], "policies")
        look(f"labels.{task_id}.open_items", label["facts"].get("open_items"), "events")
        for group in label["evidence_groups"]:
            look(f"labels.{task_id}.evidence_groups", group, "sources")
    return found


def _addresses(world: Json) -> list[str]:
    """Each event and message is to or from its employee, and an organizer is a colleague or a client."""
    own = {key: row["email"] for key, row in world["employees"].items()}
    domains = {address.partition("@")[2] for address in own.values()}
    domains |= {client["email_domain"] for client in world["clients"].values()}
    found = []
    for key, event in world["events"].items():
        if own.get(event["employee_id"]) not in event["attendees"]:
            found.append(f"events.{key}.attendees: {event['attendees']}")
        if event["organizer"].partition("@")[2] not in domains:
            found.append(f"events.{key}.organizer: {event['organizer']}")
    for key, message in world["messages"].items():
        if own.get(message["employee_id"]) not in (message["from"], *message["to"]):
            found.append(f"messages.{key}.to: {message['to']}")
    return found


def _fares(world: Json, known: dict[str, set[str]]) -> list[str]:
    found = []
    for key in (*world["quotes"], *world["faults"]["quotes_unavailable"]):
        kind, _, request = key.partition(":")
        if request:
            is_known = kind in ("old", "requote") and request in known["travel_requests"]
        else:
            employee, origin, destination, *_ = key.split("|")
            is_known = employee in known["employees"] and {origin, destination} <= known["city names"]
        if not is_known:
            found.append(f"quotes: {key}")
    for options in world["quotes"].values():
        for option in options:
            if option["employee_id"] not in known["employees"]:
                found.append(f"options: {option['employee_id']}")
    return found


# ---------- old names ----------
_ROLES = {"learning", "community", "assistant", "family.contact"}  # addresses that are nobody's name


def old_names(world: Json) -> set[str]:
    """Every ID, and every name a record carries, with the parts of it that are not ordinary words."""
    known = _known(world)
    names = set().union(*(known[kind] for kind in known if kind not in ("sim", "faults", "quotes", "cities")))
    names |= {city[field] for city in world["cities"].values() for field in ("city_id", "airport")}
    for row in world["employees"].values():
        names |= {row["name"], *row["name"].split()}
    for client in world["clients"].values():
        names |= {client["name"], client["name"].split()[0], client["email_domain"]}
    for row in (*world["projects"].values(), *world["resources"].values()):
        names |= {row["name"], *row["aliases"]}
    for address in _all_addresses(world):
        local, _, domain = address.partition("@")
        names.add(domain)
        if local not in _ROLES:
            names |= {part.capitalize() for part in local.split(".")}
    for event in world["events"].values():
        names |= set(re.findall(r"Dr\. (\w+)", event["title"]))
    return names - {""}


def _all_addresses(world: Json) -> set[str]:
    found = {row["email"] for row in world["employees"].values()}
    for event in world["events"].values():
        found |= {event["organizer"], *event["attendees"]}
    for message in world["messages"].values():
        found |= {message["from"], *message["to"]}
    return found


def old_names_in(text: str, names: Iterable[str]) -> list[str]:
    """Those that stand in the text whole, in any capitals."""
    longest = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return sorted(set(re.findall(rf"(?<!\w)(?:{longest})(?!\w)", text, re.IGNORECASE)))
