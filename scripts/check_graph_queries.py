"""Run the SQL printed in docs/ARCHITECTURE.md §3.4 against a hand-built graph. Standard library only.

  python scripts/check_graph_queries.py

The tables, views and queries are cut out of the document, not retyped, so this proves the published SQL runs on
SQLite and returns the right rows for the cases development data does not contain: a code with a
successor, an ended assignment, groups nested three deep with a cycle, an owner transfer,
a closed ticket, a ticket for another resource, overlapping approved trips, a pending trip,
two projects for one client and a decision with no source.
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.dont_write_bytecode = True
DOC = Path(__file__).resolve().parents[1] / "docs" / "ARCHITECTURE.md"

T = "WA-X1"


def sql_after(text, marker, part=None):
    block = re.search(re.escape(marker) + r".*?```sql\n(.*?)```", text, flags=re.S).group(1)
    if part is None:
        return block
    pieces = re.split(r"^-- Q\w+\n", block, flags=re.M)
    return pieces[part]


def node(db, scope, nid, typ, **props):
    db.execute("INSERT INTO nodes VALUES(?,?,?,?,NULL)", (scope, nid, typ, json.dumps(props)))


def edge(db, scope, src, typ, dst, valid_from=None, valid_to=None, **props):
    db.execute("INSERT INTO edges VALUES(?,?,?,?,?,?,?)", (scope, src, typ, dst, valid_from, valid_to, json.dumps(props)))


def build(schema):
    db = sqlite3.connect(":memory:")
    db.executescript(schema)
    # codes: OLD closes on Wednesday and names NEW as its successor
    node(db, "ref", "OLD-01", "Code", valid_from="2026-01-01", valid_to="2026-07-15")
    node(db, "ref", "NEW-01", "Code", valid_from="2026-07-16", valid_to=None)
    edge(db, "ref", "OLD-01", "FUNDS", "PRJ-A")
    edge(db, "ref", "OLD-01", "SUCCEEDED_BY", "NEW-01")
    edge(db, T, "E-1", "ASSIGNED_TO", "PRJ-A", "2026-02-01", None)
    edge(db, T, "E-1", "ASSIGNED_TO", "PRJ-B", "2026-02-01", "2026-07-14")
    node(db, "ref", "B-01", "Code", valid_from="2026-01-01", valid_to=None)
    edge(db, "ref", "B-01", "FUNDS", "PRJ-B")
    # groups: E-1 -> G1 -> G2 -> G3, with a cycle G3 -> G1. G3 grants read on RES-1.
    edge(db, T, "E-1", "MEMBER_OF", "G1")
    edge(db, "ref", "G1", "MEMBER_OF", "G2")
    edge(db, "ref", "G2", "MEMBER_OF", "G3")
    edge(db, "ref", "G3", "MEMBER_OF", "G1")
    edge(db, "ref", "G3", "GRANTS", "RES-1", level="read")
    edge(db, T, "E-1", "GRANTS", "RES-2", level="edit", grant_id="GR-9")
    # owner transfer on 2026-07-18
    edge(db, "ref", "RES-1", "OWNED_BY", "E-OLD", "2025-06-01", queue="Old Queue")
    edge(db, "ref", "RES-1", "OWNED_BY", "E-NEW", "2026-07-18", queue="New Queue")
    # calendar: covered meeting, uncovered meeting, hold with a corroborating session, private,
    # declined, cancelled by message, hold settled by an answer, hold with an undecided answer
    def ev(eid, day="2026-07-14", private=0, response="accepted", status="confirmed", is_hold=0):
        node(db, T, eid, "CalendarEvent", day=day, private=private, response=response, status=status, is_hold=is_hold)
    ev("EV-COVERED"); edge(db, T, "EV-COVERED", "CORROBORATES", "SES-1")
    ev("EV-UNCOVERED")
    ev("EV-HOLD", is_hold=1); edge(db, T, "EV-HOLD", "CORROBORATES", "SES-1")
    ev("EV-PRIVATE", private=1)
    ev("EV-DECLINED", response="declined")
    ev("EV-CANCELLED"); edge(db, T, "MSG-1", "CANCELS", "EV-CANCELLED")
    ev("EV-ANSWERED", is_hold=1); edge(db, T, "ANS-1", "SETTLES", "EV-ANSWERED", disposition="work")
    ev("EV-UNDECIDED", is_hold=1); edge(db, T, "ANS-2", "SETTLES", "EV-UNDECIDED", disposition="undecided")
    ev("EV-NEXTWEEK", day="2026-07-21")
    ev("EV-OTHER-TASK"); db.execute("UPDATE nodes SET scope='WA-X2' WHERE id='EV-OTHER-TASK'")
    # sessions: a note and an invite for one session are one Session node, so it is summed once
    node(db, T, "SES-1", "Session", day="2026-07-14", code="NEW-01", minutes=150, category="project")
    node(db, T, "SES-2", "Session", day="2026-07-14", code="NEW-01", minutes=90, category="project")
    node(db, T, "SES-3", "Session", day="2026-07-14", code="INT-ADM", minutes=60, category="admin")
    node(db, T, "SES-4", "Session", day="2026-07-14", code=None, minutes=45, category="not_work")
    # decisions: one of this task with two sources, one of another task
    node(db, T, "DEC-1", "Decision", claim="Read access comes through a group.")
    node(db, "ref", "G3", "Group"); node(db, T, "MSG-OWN", "Message")
    edge(db, T, "DEC-1", "SUPPORTED_BY", "G3", quote="G3 grants read."); edge(db, T, "DEC-1", "SUPPORTED_BY", "MSG-OWN")
    # a decision with no source, and a source only another task holds
    node(db, T, "DEC-2", "Decision", claim="no source"); edge(db, T, "DEC-1", "SUPPORTED_BY", "NT-9")
    node(db, "WA-X2", "DEC-9", "Decision", claim="other task"); node(db, "WA-X2", "NT-9", "Note")
    edge(db, "WA-X2", "DEC-9", "SUPPORTED_BY", "NT-9")
    node(db, "WA-X2", "SES-9", "Session", day="2026-07-14", code="NEW-01", minutes=999, category="project")
    # tickets: one open for RES-1, one closed for RES-2, none for RES-3, and another task's open one for RES-2
    def ticket(scope, tid, res, state):
        node(db, scope, tid, "Ticket", state=state, ticket_type="access_request", access_level="read", queue="Q")
        edge(db, scope, tid, "ABOUT", res)
    ticket(T, "IT-OPEN", "RES-1", "pending_owner_approval")
    ticket(T, "IT-CLOSED", "RES-2", "closed")
    ticket("WA-X2", "IT-OTHER-TASK", "RES-2", "pending_owner_approval")
    # travel: an approved trip Monday to Wednesday, a second approved one from Wednesday, a pending one,
    # and another task's approved one
    def trip(scope, rid, state, depart, back, code):
        node(db, scope, rid, "TravelRequest", state=state, depart_date=depart, return_date=back)
        edge(db, scope, rid, "CHARGED_TO", code)
    trip(T, "TR-APPROVED", "approved", "2026-07-13", "2026-07-15", "OLD-01")
    trip(T, "TR-OVERLAP", "approved", "2026-07-15", "2026-07-16", "NEW-01")
    trip(T, "TR-PENDING", "pending_manager", "2026-07-20", "2026-07-21", "NEW-01")
    trip("WA-X2", "TR-OTHER-TASK", "approved", "2026-07-22", "2026-07-22", "NEW-01")
    # clients: PRJ-A and PRJ-B are CL-1's. PRJ-C is CL-2's, and only another task has E-1 assigned to it.
    edge(db, "ref", "PRJ-A", "FOR_CLIENT", "CL-1"); edge(db, "ref", "PRJ-B", "FOR_CLIENT", "CL-1")
    edge(db, "ref", "PRJ-C", "FOR_CLIENT", "CL-2")
    edge(db, "WA-X2", "E-1", "ASSIGNED_TO", "PRJ-C", "2026-02-01", None)
    return db


def main():
    text = DOC.read_text(encoding="utf-8")
    q1, q3, q4 = (sql_after(text, m) for m in ("**Q1. ", "**Q3. ", "**Q4. "))
    q2a, q2b = sql_after(text, "**Q2. ", 1), sql_after(text, "**Q2. ", 2)
    schema = sql_after(text, "### 3.3 Storage") + sql_after(text, "**Views.**")
    q7 = sql_after(text, "**Q7. ")
    q1b, q6 = sql_after(text, "resolves through **Q1b**"), sql_after(text, "**Q6. ")
    q5_ticket, q5_trip, q5_timesheet = (sql_after(text, "**Q5. ", part) for part in (1, 2, 3))
    db = build(schema)
    code = lambda prj, day: [r[0] for r in db.execute(q1, {"task": T, "employee": "E-1", "project": prj, "day": day})]
    access = lambda res: sorted(tuple(r) for r in db.execute(q3, {"task": T, "employee": "E-1", "resource": res}))
    owner = lambda day: [r[0] for r in db.execute(q4, {"resource": "RES-1", "request_date": day})]
    week = {"task": T, "monday": "2026-07-13", "friday": "2026-07-17"}
    ticket = lambda res: [r[0] for r in db.execute(q5_ticket, {"task": T, "resource": res})]
    travel = lambda day: [tuple(r) for r in db.execute(q1b, {"task": T, "day": day})]
    projects = lambda client, depart, back: [r[0] for r in db.execute(
        q6, {"task": T, "employee": "E-1", "client_id": client, "depart_date": depart, "return_date": back})]
    cases = [
        ("Q1 code before it closes", code("PRJ-A", "2026-07-15"), ["OLD-01"]),
        ("Q1 successor after the close", code("PRJ-A", "2026-07-16"), ["NEW-01"]),
        ("Q1 no code once the assignment ended", code("PRJ-B", "2026-07-15"), []),
        ("Q1 code while the assignment ran", code("PRJ-B", "2026-07-14"), ["B-01"]),
        ("Q2a entries to ask about", sorted(r[0] for r in db.execute(q2a, week)),
         ["EV-HOLD", "EV-UNCOVERED", "EV-UNDECIDED"]),
        ("Q2b each session once, own task only", sorted(tuple(r) for r in db.execute(q2b, {"task": T})),
         [("2026-07-14", "INT-ADM", 60), ("2026-07-14", "NEW-01", 240)]),
        ("Q3 read through three nested groups, cycle terminates", access("RES-1"), [("read", "G3")]),
        ("Q3 direct grant", access("RES-2"), [("edit", "GR-9")]),
        ("Q3 no access", access("RES-3"), []),
        ("Q4 owner before the transfer", owner("2026-07-17"), ["Old Queue"]),
        ("Q4 owner on the transfer date", owner("2026-07-18"), ["New Queue"]),
        ("Q5_ticket open ticket for the same resource", ticket("RES-1"), ["IT-OPEN"]),
        ("Q5_ticket closed ticket, and another task's open one", ticket("RES-2"), []),
        ("Q5_ticket ticket for another resource", ticket("RES-3"), []),
        ("Q7 citations: this task's decision sources only", sorted(r[2] for r in db.execute(q7, {"task": T})),
         ["G3", "MSG-OWN"]),
        ("Q7 the quote, or none when the whole record is quoted",
         sorted((r[2], r[3]) for r in db.execute(q7, {"task": T})), [("G3", "G3 grants read."), ("MSG-OWN", None)]),
        ("Q1b day inside an approved trip", travel("2026-07-14"), [("OLD-01", "TR-APPROVED")]),
        ("Q1b first day of the trip", travel("2026-07-13"), [("OLD-01", "TR-APPROVED")]),
        ("Q1b last day, where a second approved trip starts", travel("2026-07-15"),
         [("OLD-01", "TR-APPROVED"), ("NEW-01", "TR-OVERLAP")]),
        ("Q1b day outside every trip", travel("2026-07-17"), []),
        ("Q1b pending request", travel("2026-07-20"), []),
        ("Q1b another task's approved trip", travel("2026-07-22"), []),
        ("Q6 one project of the client", projects("CL-1", "2026-07-20", "2026-07-21"), ["PRJ-A"]),
        ("Q6 two projects of the client", projects("CL-1", "2026-07-13", "2026-07-14"), ["PRJ-A", "PRJ-B"]),
        ("Q6 assignment that ends mid-trip", projects("CL-1", "2026-07-14", "2026-07-15"), ["PRJ-A"]),
        ("Q6 no project, and another task's assignment", projects("CL-2", "2026-07-20", "2026-07-21"), []),
        # JSON access differs between SQLite and MySQL, so it may only appear in the schema and views.
        ("Q1 to Q7 are engine-neutral: JSON access only in the views",
         [n for n, q in (("Q1", q1), ("Q2a", q2a), ("Q2b", q2b), ("Q3", q3), ("Q4", q4), ("Q5_ticket", q5_ticket), ("Q5_trip", q5_trip), ("Q5_timesheet", q5_timesheet), ("Q1b", q1b), ("Q6", q6), ("Q7", q7)) if "json" in q.lower()], []),
    ]
    failed = 0
    for name, got, want in cases:
        ok = got == want
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {got}" + ("" if ok else f"  (want {want})"))
    print(f"\n{len(cases) - failed}/{len(cases)} query cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
