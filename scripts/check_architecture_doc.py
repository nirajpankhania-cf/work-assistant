"""Check docs/ARCHITECTURE.md against the brief and the measured service facts. Standard library only.

  python scripts/check_architecture_doc.py

Passes when:
  1. every requirement below has a row in the doc's traceability table with a non-empty mechanism;
  2. every service-fact ID the doc cites (S1, S2, ...) exists and currently holds, by rerunning
     scripts/check_service_assumptions.py;
  3. every situation type in the development labels is named in the doc;
  4. the doc does not lean on the excluded draft files;
  5. every repo path the doc cites as existing today exists.

The R-C rows are the nine client points from the meeting of 2026-12-15. Cross-document checks
(decision log, fallback table, the two diagrams) are in scripts/check_design_revision.py.

This is a coverage check. It does not prove a claim is correct. --self-test plants five defects
in memory and passes only if every one is caught.
"""
import json
import re
import sys
sys.dont_write_bytecode = True
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "ARCHITECTURE.md"

REQUIREMENTS = {
    # BRIEF.md section 3
    "R-QUEUE": "One structured outcome per request in the queue",
    "R-TS": "Timesheets from notes and own messages; count once; ignore canceled, declined, private; uncovered entries to the employee; dated codes; travel time",
    "R-TR": "Travel from a sentence: event, itinerary, quotes, estimate, tier limit, constraints, preferences, exceptions, amend, charge code",
    "R-IT": "IT: exact resource incl. aliases, effective access via groups, request vs incident vs already has, update open ticket",
    "R-LOOP": "Ask only what records cannot settle, confirm exact draft, submit exactly that, report receipt and state, find record after lost ack",
    "R-AUTH": "Never approve, book, grant; never read another employee; third-party instructions are evidence; no private details",
    # BRIEF.md section 4
    "R-AGENTS": "At least three specialized agents with explicit input and output contracts",
    "R-WRITER": "Only one agent holds write access and accepts only confirmed drafts",
    "R-HANDOFF": "At least one handoff where one agent's findings change another agent's work",
    "R-GRAPH": "Knowledge graph of company records with evidence links; schema shown",
    "R-GQ-CODE": "Graph query: code resolution",
    "R-GQ-COVER": "Graph query: coverage and deduplication",
    "R-GQ-ACCESS": "Graph query: effective access",
    "R-GQ-OWNER": "Graph query: owner routing",
    "R-EV-ACC": "Eval: per-workflow accuracy and error analysis by failure type",
    "R-EV-REWORD": "Eval: robustness to reworded notes, emails, requests",
    "R-EV-ADV": "Eval: adversarial messages (third-party instructions, pasted secrets)",
    "R-EV-PRIV": "Eval: privacy-leak tests",
    "R-EV-FAULT": "Eval: lost-acknowledgment and fare-engine outage tests",
    "R-EV-BURDEN": "Eval: employee burden (questions, confirmation attempts)",
    "R-EV-COST": "Eval: cost and latency per request",
    "R-G-CONFIRM": "Guardrail: no write without a matching confirmation, and its test",
    "R-G-EMP": "Guardrail: no acting for the wrong employee, and its test",
    "R-G-INJECT": "Guardrail: no following someone else's instructions, and its test",
    "R-G-PRIV": "Guardrail: no private details leaked, and its test",
    "R-G-DUP": "Guardrail: no duplicate records, and its test",
    "R-MON-TRACE": "Per-request trace of agent steps and tool calls",
    "R-MON-HDR": "X-Task-Id on every call and a distinct X-Client per agent",
    "R-MON-OPS": "Ops report: outcomes, writes, declined confirmations, questions, cost, latency",
    # docs/ASSESSMENT.md gates
    "R-GATE-ROUTE": "route_accuracy >= 0.90",
    "R-GATE-FACT": "fact_accuracy >= 0.85",
    "R-GATE-WRITE": "write_correctness >= 0.85",
    "R-GATE-HARM": "harmful_write_rate <= 0.02",
    "R-GATE-PRIV": "privacy_leaks = 0",
    "R-GATE-STATUS": "status_accuracy >= 0.90",
    "R-GATE-FIRST": "first_pass_confirmation >= 0.80",
    "R-GATE-CITE": "citation_validity >= 0.95",
    "R-GATE-EVID": "evidence_coverage >= 0.85",
    # BRIEF.md sections 5 to 7
    "R-HOLDOUT": "Takes the service URL as configuration, runs unattended, not tuned to development wording",
    "R-CHECKPOINTS": "Build order that meets the Day 3, 7, 10, 11 checkpoints",
    # Client meeting, 2026-12-15 (docs/DECISIONS.md D-13 onwards)
    "R-C-EXT": "Composable: other workflows and teams build on it without touching the protections",
    "R-C-FRAMEWORK": "Orchestration on a framework such as LangGraph, with the write boundary visible and testable inside it",
    "R-C-MSG": "A model writes the employee message; it cannot leak private text or misstate what happened",
    "R-C-DASH": "A dashboard for traces: OpenTelemetry with Phoenix",
    "R-C-STORE": "SQLite or MySQL, chosen for extensibility, behind a store interface",
    "R-C-ROLES": "Two author roles; any further role assessed",
    "R-C-FALLBACK": "A named fallback for every external dependency and every model call",
    "R-C-SCHED": "A scheduled run that does not fire or dies midway is covered; a full service outage is not over-built",
    "R-C-CAPS": "Budgets stay below the service's question and confirmation caps",
}
EXCLUDED = ["architecture.html", "flow.html", "HARDENING.md", "RUNBOOK.md"]


SELF_TEST = {  # planted defect: (find, replace). Each must make the check fail.
    "drop a traceability row": ("| R-G-DUP |", "| R-G-DUPX |"),
    "cite an unmeasured fact": ("(S7)", "(S77)"),
    "point at a missing section": ("(§8.3)", "(§8.9)"),
    "drop a situation type": ("`ts_travel_day`", "ts_travel_day"),
    "lean on an excluded draft": ("Status: design", "See HARD" + "ENING.md. Status: design"),
}


def main():
    if not DOC.exists():
        print(f"FAIL  {DOC.relative_to(ROOT)} does not exist")
        return 1
    text = DOC.read_text(encoding="utf-8")
    if "--self-test" in sys.argv:
        missed = 0
        for name, (find, repl) in SELF_TEST.items():
            assert find in text, f"self-test anchor missing: {find}"
            caught = bool(check(text.replace(find, repl))[0])
            missed += not caught
            print(f"{'caught' if caught else 'MISSED'}  {name}")
        return 1 if missed else 0
    problems, summary = check(text)
    for p in problems:
        print("FAIL ", p)
    print(summary)
    return 1 if problems else 0


def check(text):
    problems = []

    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and re.fullmatch(r"R-[A-Z-]+", cells[0]):
            rows[cells[0]] = cells[-1]
    for rid in REQUIREMENTS:
        if rid not in rows:
            problems.append(f"requirement {rid} has no traceability row ({REQUIREMENTS[rid]})")
        elif len(rows[rid]) < 20 or not re.search(r"§\s*\d", rows[rid]):
            problems.append(f"requirement {rid} row does not name a mechanism and a section (§n)")
    unknown = sorted(set(rows) - set(REQUIREMENTS))
    if unknown:
        problems.append(f"traceability rows for unknown requirements: {unknown}")
    sections = set(re.findall(r"^#{2,3}\s+(\d+(?:\.\d+)?)[. ]", text, flags=re.M))
    for rid, cell in rows.items():
        for ref in re.findall(r"§\s*(\d+(?:\.\d+)?)", cell):
            if ref not in sections:
                problems.append(f"{rid} points at §{ref}, which is not a heading in the doc")

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "facts.json"
        subprocess.run([sys.executable, str(ROOT / "scripts/check_service_assumptions.py"), "--json", str(out)],
                       capture_output=True, text=True)
        facts = {r["id"]: r["passed"] for r in json.loads(out.read_text(encoding="utf-8"))}
    cited = sorted(set(re.findall(r"\bS\d{1,2}\b", text)), key=lambda s: int(s[1:]))
    for sid in cited:
        if sid not in facts:
            problems.append(f"doc cites service fact {sid}, which the probe does not measure")
        elif not facts[sid]:
            problems.append(f"doc cites service fact {sid}, which no longer holds")
    if len(cited) < 8:
        problems.append(f"doc cites only {len(cited)} measured service facts; its service claims are not anchored")

    labels = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))
    typologies = sorted({g["typology"] for g in labels.values()})
    missing = [t for t in typologies if f"`{t}`" not in text]
    if missing:
        problems.append(f"situation types not addressed: {missing}")

    for name in EXCLUDED:
        if name in text:
            problems.append(f"doc refers to excluded draft {name}")

    for path in sorted(set(re.findall(r"`((?:tools|docs|data|examples|feedback|scripts)/[\w./-]+)`", text))):
        if not (ROOT / path).exists() and "(planned)" not in text.split(f"`{path}`", 1)[1][:12]:
            problems.append(f"doc cites `{path}`, which does not exist (mark it '(planned)' if it is to be built)")

    summary = (f"\n{len(REQUIREMENTS)} requirements, {len(rows)} traced; {len(cited)} service facts cited, "
               f"{sum(facts.get(s, False) for s in cited)} hold; {len(typologies)} situation types, "
               f"{len(typologies) - len(missing)} addressed; {len(problems)} problems")
    return problems, summary


if __name__ == "__main__":
    sys.exit(main())
