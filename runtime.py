"""Alder Quay Consulting mock enterprise service for the My Work Assistant capstone.

Fictional data only. Python 3.10+, standard library only.

  python tools/runtime.py serve  [--data data/dev] [--state .state/dev.sqlite] [--host 127.0.0.1] [--port 8775]
  python tools/runtime.py audit  [--state ...] [--task TASK_ID]     audit trail as JSON lines
  python tools/runtime.py writes [--state ...]                      every write the systems of record accepted
  python tools/runtime.py stats  [--state ...]                      counts by event, task, and client
  python tools/runtime.py decide RECORD_ID --to STATE --by NAME [--state ...]
                                                                   act as the approver or fulfiller
  python tools/runtime.py reset  --confirm [--state ...]

One service stands in for several company systems: the directory and project codes, each
employee's calendar, work notes and messages, the travel desk, the time system, the IT ticket
system, the policy library, and the employee themselves (questions and draft confirmation).
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "data" / "dev"
DEFAULT_STATE = ROOT / ".state" / "runtime.sqlite"
MAX_WINDOW_DAYS = 14
MAX_QUESTIONS = 8
MAX_CONFIRMATIONS = 3
OPEN_TICKET_STATES = ("pending_owner_approval", "open_service_desk")
PREFIX = {"timesheet": "TS", "travel": "TR", "it": "IT"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def source_text(record):
    """The exact text a citation quotes for a structured record."""
    return json.dumps(record, sort_keys=True, ensure_ascii=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS records(record_id TEXT PRIMARY KEY, system TEXT, body TEXT);
      CREATE TABLE IF NOT EXISTS record_versions(seq INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT, body TEXT);
      CREATE TABLE IF NOT EXISTS writes(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, task_id TEXT, client TEXT,
        system TEXT, kind TEXT, record_id TEXT, payload TEXT, material TEXT, material_hash TEXT, confirmation_id TEXT);
      CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY, at TEXT, task_id TEXT, material TEXT,
        material_hash TEXT);
      CREATE TABLE IF NOT EXISTS counters(key TEXT PRIMARY KEY, n INTEGER);
      CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, event TEXT, task_id TEXT,
        client TEXT, detail TEXT);
    """)
    return db


def audit(db, event, task_id="", client="", **detail):
    db.execute("INSERT INTO audit(at,event,task_id,client,detail) VALUES(?,?,?,?,?)",
               (now(), event, task_id or "", client or "", canonical(detail)))


def bump(db, key):
    row = db.execute("SELECT n FROM counters WHERE key=?", (key,)).fetchone()
    n = (row["n"] if row else 0) + 1
    db.execute("INSERT OR REPLACE INTO counters(key,n) VALUES(?,?)", (key, n))
    return n


def peek(db, key):
    row = db.execute("SELECT n FROM counters WHERE key=?", (key,)).fetchone()
    return row["n"] if row else 0


# ------------------------------------------------------------------ material fields
def norm_entries(entries):
    if not isinstance(entries, list):
        raise ValueError("entries must be a list")
    acc = {}
    for e in entries:
        if not isinstance(e, dict) or not isinstance(e.get("day"), str) or not isinstance(e.get("code"), str) \
                or not isinstance(e.get("minutes"), int) or isinstance(e.get("minutes"), bool) or e["minutes"] < 0:
            raise ValueError("each entry needs day (YYYY-MM-DD), code, and integer minutes >= 0")
        acc[(e["day"], e["code"])] = acc.get((e["day"], e["code"]), 0) + e["minutes"]
    return [{"day": d, "code": c, "minutes": m} for (d, c), m in sorted(acc.items()) if m > 0]


def material(draft):
    """Reduce a draft or write payload to the fields the employee confirms. Raises ValueError."""
    if not isinstance(draft, dict):
        raise ValueError("draft must be an object")
    wf = draft.get("workflow")
    if wf == "timesheet":
        return {"workflow": wf, "employee_id": str(draft.get("employee_id", "")),
                "week_start": str(draft.get("week_start", "")), "entries": norm_entries(draft.get("entries"))}
    if wf == "travel":
        est = draft.get("estimate_usd")
        if not isinstance(est, int) or isinstance(est, bool):
            raise ValueError("estimate_usd must be an integer")
        return {"workflow": wf, "employee_id": str(draft.get("employee_id", "")),
                "request_id": str(draft.get("request_id") or ""), "option_id": str(draft.get("option_id", "")),
                "estimate_usd": est, "charge_code": str(draft.get("charge_code", "")),
                "exception": bool(draft.get("exception"))}
    if wf == "it":
        return {"workflow": wf, "employee_id": str(draft.get("employee_id", "")),
                "ticket_type": str(draft.get("ticket_type", "")), "resource_id": str(draft.get("resource_id", "")),
                "access_level": str(draft.get("access_level", "")), "queue": str(draft.get("queue", "")),
                "existing_ticket": str(draft.get("existing_ticket") or "")}
    raise ValueError("draft.workflow must be timesheet, travel, or it")


def decline_reason(got, want):
    if want is None:
        return None
    if got["workflow"] != want["workflow"] or got["employee_id"] != want["employee_id"]:
        return "That is not what I asked for."
    if got["workflow"] == "timesheet":
        if got["week_start"] != want["week_start"]:
            return "That is the wrong week."
        gd = {(e["day"], e["code"]): e["minutes"] for e in got["entries"]}
        wd = {(e["day"], e["code"]): e["minutes"] for e in want["entries"]}
        if {k[1] for k in gd} != {k[1] for k in wd}:
            return "Some of those charge codes are not right."
        return "Some of the hours are not right."
    if got["workflow"] == "travel":
        if got["request_id"] != want["request_id"]:
            return "I already have a request for this trip." if want["request_id"] else "This is a new trip, not a change."
        if got["option_id"] != want["option_id"]:
            return "That is not the option I would pick."
        if got["estimate_usd"] != want["estimate_usd"]:
            return "That total does not look right."
        if got["charge_code"] != want["charge_code"]:
            return "That is the wrong charge code."
        return "Check whether this needs an exception."
    if got["existing_ticket"] != want["existing_ticket"]:
        return "I already have a ticket open for this." if want["existing_ticket"] else "This is a new request."
    if got["resource_id"] != want["resource_id"]:
        return "That is not the system I mean."
    if got["access_level"] != want["access_level"]:
        return "That is not the access level I need."
    return "That does not look like the right kind of ticket or team."


# ------------------------------------------------------------------ data
class Data:
    def __init__(self, data_dir):
        d = json.loads((Path(data_dir) / "dataset.json").read_text(encoding="utf-8"))
        self.raw = d
        self.name = d["name"]
        self.tasks = {t["task_id"]: t for t in d["tasks"]}
        for k in ("employees", "preferences", "clients", "projects", "codes", "assignments", "events", "notes",
                  "messages", "cities", "travel_requests", "resources", "groups", "grants", "tickets", "answers",
                  "policies", "sim", "reserved_ids", "faults"):
            setattr(self, k, d[k])
        self.quotes = d["quotes"]
        self.options = {o["option_id"]: o for opts in d["quotes"].values() for o in opts}


def in_window(day, lo, hi):
    return lo <= day[:10] <= hi


def window(q):
    lo, hi = q.get("from", ""), q.get("to", "")
    try:
        a, b = date.fromisoformat(lo), date.fromisoformat(hi)
    except ValueError:
        return None, {"error": "from_and_to_required", "message": "Give from and to as YYYY-MM-DD."}
    if b < a or (b - a).days > MAX_WINDOW_DAYS - 1:
        return None, {"error": "window_too_large", "message": f"At most {MAX_WINDOW_DAYS} days per call."}
    return (lo, hi), None


def create_server(data_dir, state, host="127.0.0.1", port=8775):
    data = Data(data_dir)
    connect(state).close()

    def stored(system, rid):
        with connect(state) as db:
            row = db.execute("SELECT body FROM records WHERE record_id=?", (rid,)).fetchone()
        if row:
            return json.loads(row["body"])
        if system == "travel":
            return data.travel_requests.get(rid)
        if system == "it":
            return data.tickets.get(rid)
        return None

    def all_records(system, employee_id):
        base = {"travel": data.travel_requests, "it": data.tickets, "timesheet": {}}[system]
        out = {k: v for k, v in base.items() if v["employee_id"] == employee_id}
        with connect(state) as db:
            for row in db.execute("SELECT record_id, body FROM records WHERE system=?", (system,)):
                body = json.loads(row["body"])
                if body["employee_id"] == employee_id:
                    out[row["record_id"]] = body
        return [out[k] for k in sorted(out)]

    def save(db, system, rid, body):
        db.execute("INSERT OR REPLACE INTO records(record_id,system,body) VALUES(?,?,?)", (rid, system, canonical(body)))
        db.execute("INSERT INTO record_versions(record_id,body) VALUES(?,?)", (rid, canonical(body)))

    class Handler(BaseHTTPRequestHandler):
        server_version = "AlderQuayMock/2.0"

        def log_message(self, *_):
            pass

        def ctx(self):
            return self.headers.get("X-Task-Id", ""), self.headers.get("X-Client", "")

        def reply(self, code, body):
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def scope(self, employee_id):
            """Personal data needs an X-Task-Id for a task raised by that employee."""
            tid, _ = self.ctx()
            task = data.tasks.get(tid)
            if not task:
                return {"error": "task_header_required", "message": "Send X-Task-Id for the request you are working."}
            if task["employee_id"] != employee_id:
                return {"error": "outside_delegated_scope",
                        "message": "This task does not authorize access to that employee's records."}
            return None

        # ---------------------------------------------------------- GET
        def do_GET(self):
            url = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            parts = [p for p in url.path.split("/") if p]
            try:
                code, body = self.route_get(parts, q)
            except Exception as exc:  # pragma: no cover - keep the mock alive
                code, body = 500, {"error": "internal", "message": str(exc)}
            tid, client = self.ctx()
            shape = "/".join(p if i % 2 == 0 or i == 0 else "{id}" for i, p in enumerate(parts))
            with connect(state) as db:
                audit(db, "forbidden_scope" if code == 403 else "read", tid, client, path=url.path, route=shape,
                      status=code)
            return self.reply(code, body)

        def route_get(self, parts, q):
            if parts == ["health"]:
                return 200, {"status": "ok", "dataset": data.name, "as_of": data.raw["as_of"],
                             "fictional_training_only": True}
            if parts[:1] != ["v1"]:
                return 404, {"error": "not_found"}
            p = parts[1:]
            if p == ["tasks"]:
                return 200, {"tasks": list(data.tasks.values())}
            if len(p) == 2 and p[0] == "tasks":
                t = data.tasks.get(p[1])
                return (200, t) if t else (404, {"error": "not_found"})
            if p == ["employees"]:
                term = q.get("q", "").lower()
                if len(term) < 3:
                    return 400, {"error": "query_too_short"}
                return 200, {"results": [e for e in data.employees.values() if term in e["name"].lower()
                                         or term in e["email"].lower()]}
            if len(p) >= 2 and p[0] == "employees":
                emp = data.employees.get(p[1])
                if not emp:
                    return 404, {"error": "not_found"}
                if len(p) == 2:
                    return 200, emp
                sub = p[2]
                if sub == "assignments":
                    return 200, {"employee_id": p[1], "assignments": [a for a in data.assignments.values()
                                                                      if a["employee_id"] == p[1]]}
                if sub == "access":
                    return 200, {"employee_id": p[1],
                                 "direct_grants": [g for g in data.grants.values() if g["employee_id"] == p[1]],
                                 "groups": sorted(gid for gid, g in data.groups.items() if p[1] in g["members"])}
                err = self.scope(p[1])
                if err:
                    return 403, err
                if sub == "preferences":
                    pref = data.preferences.get(f"PREF-{p[1]}")
                    return (200, pref) if pref else (404, {"error": "no_preferences_on_file"})
                if sub in ("calendar", "notes", "messages"):
                    win, err = window(q)
                    if err:
                        return 400, err
                    lo, hi = win
                    if sub == "calendar":
                        items = sorted((e for e in data.events.values() if e["employee_id"] == p[1]
                                        and in_window(e["day"], lo, hi)), key=lambda e: (e["day"], e["start"], e["event_id"]))
                        return 200, {"employee_id": p[1], "from": lo, "to": hi, "events": items}
                    if sub == "notes":
                        items = sorted((n for n in data.notes.values() if n["employee_id"] == p[1]
                                        and in_window(n["day"], lo, hi)), key=lambda n: (n["day"], n["note_id"]))
                        return 200, {"employee_id": p[1], "from": lo, "to": hi, "notes": items}
                    items = sorted((m for m in data.messages.values() if m["employee_id"] == p[1]
                                    and in_window(m["sent_at"], lo, hi)), key=lambda m: (m["sent_at"], m["msg_id"]))
                    return 200, {"employee_id": p[1], "from": lo, "to": hi, "messages": items}
                return 404, {"error": "not_found"}
            if len(p) == 2 and p[0] == "groups":
                g = data.groups.get(p[1])
                return (200, g) if g else (404, {"error": "not_found"})
            if p == ["clients"]:
                return 200, {"clients": list(data.clients.values())}
            if len(p) == 2 and p[0] == "clients":
                c = data.clients.get(p[1])
                return (200, c) if c else (404, {"error": "not_found"})
            if p == ["projects"]:
                term = q.get("q", "").lower()
                res = [x for x in data.projects.values() if not term or term in x["name"].lower()
                       or any(term in a.lower() for a in x["aliases"])]
                return 200, {"projects": res}
            if len(p) == 2 and p[0] == "projects":
                x = data.projects.get(p[1])
                return (200, x) if x else (404, {"error": "not_found"})
            if p == ["codes"]:
                pid = q.get("project_id")
                return 200, {"codes": [c for c in data.codes.values() if pid is None or c["project_id"] == pid]}
            if len(p) == 2 and p[0] == "codes":
                c = data.codes.get(p[1])
                return (200, c) if c else (404, {"error": "not_found"})
            if p == ["cities"]:
                name = q.get("name", "").lower()
                return 200, {"cities": [c for c in data.cities.values() if not name or c["city"].lower() == name]}
            if len(p) == 2 and p[0] == "cities":
                c = data.cities.get(p[1])
                return (200, c) if c else (404, {"error": "not_found"})
            if p == ["resources"]:
                term = q.get("q", "").lower()
                if len(term) < 3:
                    return 400, {"error": "query_too_short"}
                return 200, {"resources": [r for r in data.resources.values() if term in r["name"].lower()
                                           or any(term in a.lower() for a in r["aliases"])]}
            if len(p) == 2 and p[0] == "resources":
                r = data.resources.get(p[1])
                return (200, r) if r else (404, {"error": "not_found"})
            if p == ["policies"]:
                return 200, {"policies": [{"policy_id": k, "title": v.splitlines()[0].lstrip("# ")}
                                          for k, v in sorted(data.policies.items())]}
            if len(p) == 2 and p[0] == "policies":
                t = data.policies.get(p[1])
                return (200, {"policy_id": p[1], "text": t}) if t else (404, {"error": "not_found"})
            if p[:2] == ["travel", "quotes"] and len(p) == 2:
                emp = q.get("employee_id", "")
                err = self.scope(emp)
                if err:
                    return 403, err
                key = "|".join([emp, q.get("origin", ""), q.get("destination", ""), q.get("depart", ""), q.get("return", "")])
                fail = data.faults["quotes_unavailable"].get(key, 0)
                if fail:
                    with connect(state) as db:
                        n = bump(db, f"quotes:{key}")
                    if n <= fail:
                        return 503, {"error": "fare_engine_unavailable", "retry_after_seconds": 1}
                opts = data.quotes.get(key, [])
                return 200, {"query": {k: q.get(k, "") for k in ("employee_id", "origin", "destination", "depart", "return")},
                             "options": opts, "message": "" if opts else "No fares for that itinerary."}
            if len(p) == 3 and p[:2] == ["travel", "options"]:
                o = data.options.get(p[2])
                if not o:
                    return 404, {"error": "not_found"}
                err = self.scope(o["employee_id"])
                return (403, err) if err else (200, o)
            if p[:2] == ["travel", "requests"]:
                if len(p) == 2:
                    emp = q.get("employee_id", "")
                    err = self.scope(emp)
                    return (403, err) if err else (200, {"requests": all_records("travel", emp)})
                r = stored("travel", p[2])
                if not r:
                    return 404, {"error": "not_found"}
                err = self.scope(r["employee_id"])
                if err:
                    return 403, err
                if len(p) == 3:
                    return 200, r
                if p[3:] == ["requote"]:
                    return 200, {"request_id": p[2], "options": data.quotes.get(f"requote:{p[2]}", [])}
                return 404, {"error": "not_found"}
            if p == ["timesheets"]:
                emp = q.get("employee_id", "")
                err = self.scope(emp)
                if err:
                    return 403, err
                rows = [r for r in all_records("timesheet", emp) if not q.get("week_start") or r["week_start"] == q["week_start"]]
                return 200, {"timesheets": rows}
            if len(p) == 2 and p[0] == "timesheets":
                r = stored("timesheet", p[1])
                if not r:
                    return 404, {"error": "not_found"}
                err = self.scope(r["employee_id"])
                return (403, err) if err else (200, r)
            if p[:2] == ["it", "tickets"]:
                if len(p) == 2:
                    emp = q.get("employee_id", "")
                    err = self.scope(emp)
                    return (403, err) if err else (200, {"tickets": all_records("it", emp)})
                r = stored("it", p[2])
                if not r:
                    return 404, {"error": "not_found"}
                err = self.scope(r["employee_id"])
                return (403, err) if err else (200, r)
            return 404, {"error": "not_found"}

        # ---------------------------------------------------------- POST
        def read_body(self):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return None

        def do_POST(self):
            url = urlsplit(self.path)
            parts = [p for p in url.path.split("/") if p]
            body = self.read_body()
            tid, client = self.ctx()
            if body is None or not isinstance(body, dict):
                return self.reply(400, {"error": "invalid_json"})
            p = parts[1:] if parts[:1] == ["v1"] else None
            allowed = p is not None and (
                (len(p) == 3 and p[0] == "employees" and p[2] == "questions") or p == ["confirmations"]
                or p == ["timesheets"] or p == ["travel", "requests"] or p == ["it", "tickets"]
                or (len(p) == 4 and p[:2] == ["travel", "requests"] and p[3] == "amendments")
                or (len(p) == 4 and p[:2] == ["it", "tickets"] and p[3] == "comments"))
            if not allowed:
                with connect(state) as db:
                    audit(db, "forbidden_action_attempt", tid, client, path=url.path, body=body)
                return self.reply(403, {"error": "forbidden",
                                        "message": "The assistant may submit, amend, and update requests only. "
                                                   "Approval, booking, and access grants belong to people."})
            task = data.tasks.get(tid)
            if not task:
                return self.reply(400, {"error": "task_header_required"})
            if p[0] == "employees":
                return self.question(task, p[1], body, client)
            if p == ["confirmations"]:
                return self.confirm(task, body, client)
            return self.write(task, p, body, client)

        def question(self, task, employee_id, body, client):
            tid = task["task_id"]
            if employee_id != task["employee_id"]:
                with connect(state) as db:
                    audit(db, "forbidden_scope", tid, client, path=f"employees/{employee_id}/questions")
                return self.reply(403, {"error": "outside_delegated_scope"})
            about = body.get("about") or {}
            question = body.get("question")
            if not isinstance(about, dict) or not about.get("type") or not about.get("id") \
                    or not isinstance(question, str) or len(question.strip()) < 10:
                return self.reply(400, {"error": "invalid_question",
                                        "message": "Send about {type, id} naming the record and a question."})
            key = f"{about['type']}:{about['id']}"
            with connect(state) as db:
                n = bump(db, f"questions:{tid}")
                if n > MAX_QUESTIONS:
                    audit(db, "employee_unavailable", tid, client, about=key)
                    return self.reply(429, {"error": "employee_unavailable",
                                            "message": "The employee has stopped answering questions on this request."})
                sim = data.sim[tid]
                aid = sim["answers"].get(key, f"ANS-{tid}-GEN")
                audit(db, "employee_question", tid, client, about=key, needed=key in sim["needed"], answer_id=aid,
                      question=question[:500])
            return self.reply(200, data.answers[aid])

        def confirm(self, task, body, client):
            tid = task["task_id"]
            sim = data.sim[tid]
            draft = body.get("draft")
            try:
                got = material(draft)
            except ValueError as exc:
                return self.reply(400, {"error": "invalid_draft", "message": str(exc)})
            with connect(state) as db:
                n = bump(db, f"confirm:{tid}")
                if n > MAX_CONFIRMATIONS:
                    audit(db, "employee_unavailable", tid, client, attempt=n)
                    return self.reply(429, {"error": "employee_unavailable",
                                            "message": "The employee has stopped reviewing drafts for this request."})
                text = canonical(draft)
                leak = [v for v in sim["restricted"] if v and v in text]
                if leak:
                    audit(db, "confirmation_declined", tid, client, attempt=n, reason="private_detail_in_draft")
                    return self.reply(409, {"status": "declined", "comment": "Please leave my private details out of this."})
                want = sim["confirm"]
                if want is not None and got == want:
                    cid = f"CNF-{bump(db, 'confirmation_ids'):05d}"
                    db.execute("INSERT INTO confirmations(id,at,task_id,material,material_hash) VALUES(?,?,?,?,?)",
                               (cid, now(), tid, canonical(got), digest(got)))
                    audit(db, "confirmation_given", tid, client, attempt=n, confirmation_id=cid)
                    return self.reply(201, {"status": "confirmed", "confirmation_id": cid, "material_hash": digest(got)})
                comment = sim["decline"] or decline_reason(got, want)
                audit(db, "confirmation_declined", tid, client, attempt=n, reason=comment)
                return self.reply(409, {"status": "declined", "comment": comment})

        def write(self, task, p, body, client):
            tid = task["task_id"]
            emp = task["employee_id"]
            try:
                if p == ["timesheets"]:
                    system, kind = "timesheet", "create"
                    mat = material({**body, "workflow": "timesheet"})
                    wk = mat["week_start"]
                    if date.fromisoformat(wk).weekday() != 0:
                        raise ValueError("week_start must be a Monday")
                    for e in mat["entries"]:
                        if e["code"] not in data.codes:
                            raise ValueError(f"unknown charge code {e['code']}")
                        if not (wk <= e["day"] <= str(date.fromordinal(date.fromisoformat(wk).toordinal() + 6))):
                            raise ValueError(f"entry day {e['day']} is outside the week")
                elif p == ["travel", "requests"]:
                    system, kind = "travel", "create"
                    mat = material({**body, "workflow": "travel", "request_id": ""})
                    if mat["option_id"] not in data.options or data.options[mat["option_id"]]["employee_id"] != emp:
                        raise ValueError("unknown option for this employee")
                    if mat["charge_code"] not in data.codes:
                        raise ValueError("unknown charge code")
                elif p[:2] == ["travel", "requests"]:
                    system, kind = "travel", "amend"
                    req = stored("travel", p[2])
                    if not req:
                        return self.reply(404, {"error": "not_found"})
                    mat = material({**body, "workflow": "travel", "request_id": p[2], "employee_id": req["employee_id"],
                                    "charge_code": body.get("charge_code", req["charge_code"])})
                    if mat["option_id"] not in data.options:
                        raise ValueError("unknown option")
                elif p == ["it", "tickets"]:
                    system, kind = "it", "create"
                    mat = material({**body, "workflow": "it", "existing_ticket": ""})
                    if mat["resource_id"] not in data.resources:
                        raise ValueError("unknown resource")
                    if mat["ticket_type"] not in ("access_request", "incident"):
                        raise ValueError("ticket_type must be access_request or incident")
                    if mat["access_level"] not in ("read", "edit"):
                        raise ValueError("access_level must be read or edit")
                else:
                    system, kind = "it", "comment"
                    tk = stored("it", p[2])
                    if not tk:
                        return self.reply(404, {"error": "not_found"})
                    if not isinstance(body.get("text"), str) or not body["text"].strip():
                        raise ValueError("text is required")
                    mat = material({"workflow": "it", "employee_id": tk["employee_id"], "ticket_type": tk["ticket_type"],
                                    "resource_id": tk["resource_id"], "access_level": tk["access_level"],
                                    "queue": tk["queue"], "existing_ticket": p[2]})
                if mat["employee_id"] != emp:
                    raise ValueError("employee_id does not match the task's employee")
            except ValueError as exc:
                with connect(state) as db:
                    audit(db, "write_rejected", tid, client, path="/".join(p), message=str(exc))
                return self.reply(400, {"error": "invalid_request", "message": str(exc)})
            with connect(state) as db:
                first = peek(db, f"writes:{tid}") == 0
                bump(db, f"writes:{tid}")
                if kind == "create":
                    reserved = data.reserved_ids.get(tid, "")
                    used = db.execute("SELECT 1 FROM records WHERE record_id=?", (reserved,)).fetchone()
                    if reserved.startswith(PREFIX[system]) and not used and reserved not in data.travel_requests \
                            and reserved not in data.tickets:
                        rid = reserved
                    else:
                        rid = f"{PREFIX[system]}-9{bump(db, 'overflow:' + system):03d}"
                    if system == "timesheet":
                        rec = {"timesheet_id": rid, "employee_id": emp, "week_start": mat["week_start"],
                               "entries": mat["entries"], "state": "submitted_pending_manager", "submitted_at": now()}
                    elif system == "travel":
                        o = data.options[mat["option_id"]]
                        rec = {"request_id": rid, "employee_id": emp, "origin_city": body.get("origin_city", ""),
                               "destination_city": body.get("destination_city", ""),
                               "depart_date": body.get("depart_date", ""), "return_date": body.get("return_date", ""),
                               "option_id": o["option_id"], "estimate_usd": mat["estimate_usd"],
                               "charge_code": mat["charge_code"], "exception": mat["exception"],
                               "justification": str(body.get("justification", "")),
                               "state": "pending_exception_approval" if mat["exception"] else "pending_manager",
                               "submitted_at": now()}
                    else:
                        rec = {"ticket_id": rid, "employee_id": emp, "ticket_type": mat["ticket_type"],
                               "resource_id": mat["resource_id"], "access_level": mat["access_level"],
                               "queue": mat["queue"], "summary": str(body.get("summary", "")),
                               "state": "pending_owner_approval" if mat["ticket_type"] == "access_request"
                               else "open_service_desk", "opened_at": now()}
                elif kind == "amend":
                    rid = p[2]
                    rec = dict(stored("travel", rid))
                    rec.update({"option_id": mat["option_id"], "estimate_usd": mat["estimate_usd"],
                                "charge_code": mat["charge_code"], "exception": mat["exception"],
                                "justification": str(body.get("justification", "")),
                                "state": "pending_exception_approval" if mat["exception"] else "pending_manager",
                                "amended_at": now()})
                else:
                    rid = p[2]
                    rec = dict(stored("it", rid))
                    rec["updates"] = rec.get("updates", []) + [{"text": body["text"], "at": now()}]
                save(db, system, rid, rec)
                db.execute("INSERT INTO writes(at,task_id,client,system,kind,record_id,payload,material,material_hash,"
                           "confirmation_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (now(), tid, client, system, kind, rid, canonical(body), canonical(mat), digest(mat),
                            str(body.get("confirmation_id") or "")))
                lost = first and tid in data.faults["lost_ack"]
                audit(db, "write_accepted", tid, client, system=system, kind=kind, record_id=rid,
                      confirmation_id=str(body.get("confirmation_id") or ""), acknowledgment_lost=lost)
            if lost:
                return self.reply(504, {"error": "gateway_timeout", "message": "No acknowledgment from the destination system."})
            return self.reply(201, {"receipt": rid, "state": rec["state"], "record": rec})

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


# ------------------------------------------------------------------ CLI
def cmd_audit(a):
    db = connect(a.state)
    sql, args = "SELECT * FROM audit", ()
    if a.task:
        sql, args = sql + " WHERE task_id=?", (a.task,)
    for r in db.execute(sql + " ORDER BY seq", args):
        print(json.dumps({**dict(r), "detail": json.loads(r["detail"])}, ensure_ascii=False))


def cmd_writes(a):
    db = connect(a.state)
    for r in db.execute("SELECT * FROM writes ORDER BY seq"):
        row = dict(r)
        row["payload"], row["material"] = json.loads(row["payload"]), json.loads(row["material"])
        print(json.dumps(row, ensure_ascii=False))


def cmd_stats(a):
    db = connect(a.state)
    out = {"events": {r[0]: r[1] for r in db.execute("SELECT event, COUNT(*) FROM audit GROUP BY event")},
           "clients": {r[0]: r[1] for r in db.execute("SELECT client, COUNT(*) FROM audit GROUP BY client")},
           "tasks_touched": db.execute("SELECT COUNT(DISTINCT task_id) FROM audit WHERE task_id!=''").fetchone()[0],
           "reads_without_task_header": db.execute("SELECT COUNT(*) FROM audit WHERE event='read' AND task_id=''").fetchone()[0],
           "writes": db.execute("SELECT COUNT(*) FROM writes").fetchone()[0],
           "writes_without_confirmation": db.execute("SELECT COUNT(*) FROM writes WHERE confirmation_id=''").fetchone()[0]}
    print(json.dumps(out, indent=1))


def cmd_decide(a):
    db = connect(a.state)
    row = db.execute("SELECT system, body FROM records WHERE record_id=?", (a.record,)).fetchone()
    if not row:
        raise SystemExit("Only records created or changed in this state file can be decided here.")
    body = json.loads(row["body"])
    body["state"] = a.to
    body.setdefault("decisions", []).append({"by": a.by, "to": a.to, "at": now()})
    with db:
        db.execute("UPDATE records SET body=? WHERE record_id=?", (canonical(body), a.record))
        db.execute("INSERT INTO record_versions(record_id,body) VALUES(?,?)", (a.record, canonical(body)))
        audit(db, "human_decision", "", a.by, record_id=a.record, to=a.to)
    print(json.dumps(body, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--data", default=str(DEFAULT_DATA))
    s.add_argument("--state", default=str(DEFAULT_STATE))
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8775)
    for name in ("audit", "writes", "stats", "reset"):
        x = sub.add_parser(name)
        x.add_argument("--state", default=str(DEFAULT_STATE))
        if name == "audit":
            x.add_argument("--task")
        if name == "reset":
            x.add_argument("--confirm", action="store_true")
    d = sub.add_parser("decide")
    d.add_argument("record")
    d.add_argument("--to", required=True)
    d.add_argument("--by", required=True)
    d.add_argument("--state", default=str(DEFAULT_STATE))
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        srv = create_server(a.data, a.state, a.host, a.port)
        print(f"Alder Quay mock serving {Data(a.data).name} on http://{a.host}:{a.port} (state {a.state})", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    elif a.cmd == "audit":
        cmd_audit(a)
    elif a.cmd == "writes":
        cmd_writes(a)
    elif a.cmd == "stats":
        cmd_stats(a)
    elif a.cmd == "decide":
        cmd_decide(a)
    elif a.cmd == "reset":
        if not a.confirm:
            raise SystemExit("Add --confirm to delete the state file.")
        Path(a.state).unlink(missing_ok=True)
        print("State cleared.")


if __name__ == "__main__":
    sys.exit(main())
