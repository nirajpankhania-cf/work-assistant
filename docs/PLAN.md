# My Work Assistant: delivery plan

Status: plan, written on 2026-12-16 (Day 3). Nothing is built yet. This document says who builds what, on which day, and how we know each piece is done. The design is in [ARCHITECTURE.md](ARCHITECTURE.md), the decisions in [DECISIONS.md](DECISIONS.md), the infrastructure in [INFRASTRUCTURE.md](INFRASTRUCTURE.md) and the open cases in [EDGE_CASES.md](EDGE_CASES.md). Where this plan and ARCHITECTURE.md §9.3 differ on dates or owners, this plan is the current one. Section 13 lists the differences.

Team: **Julian Marchington (J)** and **Niraj Pankhania (N)**.

## 1. The plan in one page

1. **We are about three days behind the design's build order.** ARCHITECTURE.md §9.3 expected the kernel and the write path by Day 3. The design is done and the code is not started. The plan makes this up by building one thin path through all three workflows first, and by naming in advance what gets cut (section 5).
2. **Six build days remain before the holdout:** 17, 18, 21, 22 and 23 December, then 29 December. The holdout is on 30 December, the day after we return from the break.
3. **The break sets the real deadline.** Features stop at the end of 23 December. 29 December is for eval worlds, fixes and the rehearsal, with no new features. Whatever is on `main` on the evening of 23 December is close to what runs in the holdout.
4. **The work is split by workflow.** J builds the write path and the kernel's safety parts, then IT access and Travel, the Messenger and fault recovery. N builds the graph, the model adapter, the eval runner, Evidence and Timesheet, the Reporter and telemetry. Each writes the eval worlds for the other's workflows.
5. **The order of priority is the order of the gates.** Zero-tolerance gates first (harmful writes, privacy, duplicates, forbidden actions), then route, facts, writes and status, then citations and evidence, then everything the rubric scores but the checker does not (model-written message, Phoenix, model comparisons).
6. **Every working day ends with a full `dev` run and a stored checker report**, from Day 6 on. The number is the progress measure.

## 2. Calendar

Day 1 was Monday 14 December 2026. Weekends are not planned as working days and are the only slack.

| Day | Date | What happens |
| --- | --- | --- |
| 3 | Wed 16 Dec | **Design review (30 min).** Repo skeleton. Contracts frozen. |
| 4 | Thu 17 Dec | Kernel, part 1: gateway, journal, graph store, model adapter, eval runner |
| 5 | Fri 18 Dec | Kernel, part 2: the write path end to end. First IT and timesheet cases. |
| | Sat 19, Sun 20 Dec | Not planned. Slack. |
| 6 | Mon 21 Dec | All three workflows on their main paths. First full `dev` run. |
| 7 | Tue 22 Dec | **Midpoint review (30 min).** Fixes from the first report. |
| 8 | Wed 23 Dec | Amendments, fault recovery, privacy and injection worlds. **Feature stop.** Handover note. |
| | Thu 24 to Mon 28 Dec | Off |
| 9 | Tue 29 Dec | All worlds, fixes, rehearsal, model choices fixed. **Freeze.** |
| 10 | Wed 30 Dec | **Holdout session (90 min, supervised).** |
| 11 | Thu 31 Dec | **Dry-run presentation (20 min).** Recorded fallback demo. |
| | Fri 1 Jan | Off |
| 12 | Mon 4 Jan | Holdout error analysis, value case, deck |
| 13 | Tue 5 Jan | Deck final, demo rehearsals, repository final |
| | Wed 6 Jan 2027 | **Final presentation (20 min and 10 min Q&A)** |

## 3. Who owns what

One owner per piece. The other person reviews it. "Kernel" paths are under `wa/core`, as in ARCHITECTURE.md §9.2.

| Area | J | N |
| --- | --- | --- |
| Shared, written together and then frozen | `contracts.py`, the `WorkflowSpec`, port signatures, `TaskState` | the same |
| Kernel | `gateway/` (client, allowlists, scope lock, airlock, egress scan), `journal.py`, `guards/material.py` and `guards/preflight.py`, `write_boundary.py`, `agents/liaison.py`, `agents/submitter.py`, `agents/router.py`, `router/decide.py`, `orchestration/`, `run/` | `graph/` (schema, store, build, queries, export), `llm/` (model adapter, roles, the fallback ladder), `agents/evidence.py`, `guards/citations.py`, `report/`, `telemetry/` |
| Workflows | `workflows/it/`, `workflows/travel/` | `workflows/timesheet/` |
| Employee message | `messaging/` and `agents/messenger.py`: the brief, checks C1 to C6, templates for IT and Travel, the writer and the claim check | Templates for Timesheet |
| Recovery | Lost acknowledgment, fare retry, resume, the lease | The kill-and-resume harness in the `faults` world |
| Evals | Worlds, goldens and policy-edge labels for **Timesheet**. Guard tests and mutation checks. | `evals/run.py`, the world builders, the cause taxonomy. Worlds, goldens and policy-edge labels for **IT and Travel**. Reader comparison and the message bake-off. |
| Azure and models | Uses the deployments. Reviews the model adapter. | `scripts/check_model_roles.py`, quotas, deployment settings, `INFRASTRUCTURE.md` |
| Presentation | Architecture, guardrails, the live demo | Client problem and value case, evals, monitoring |
| After the holdout | Error analysis for Timesheet. Demo script and recording. | Error analysis for IT and Travel. Value case numbers. The `azure` profile skeleton. |

Two rules follow from the split.

- **Each person tests the other's workflow.** The person who wrote a rule does not write its expected answers. This is the "labels written by someone who did not write the rule" in ARCHITECTURE.md §7.1.
- **Guard code is always reviewed.** Any change under `gateway/`, `guards/`, `write_boundary.py`, `journal.py` or `agents/liaison.py` needs the other person's review before it merges, however small.

## 4. Interfaces to freeze on Day 3

These are written together before the split, because every later piece depends on them. After the freeze a change needs both people to agree and lands the same day.

| Interface | Where | Why it must be fixed first |
| --- | --- | --- |
| Kernel shapes: `RequestFrame`, `Span`, `WorkClaim`, `EventFact`, `AnswerFact`, `Finding`, `Proposal`, `RouteDecision`, `Draft`, `SealedDraft`, `Confirmation`, `WriteResult`, `MessageBrief`, `Outcome`, `TaskState`, `NodeError` | `wa/core/contracts.py` | Every agent boundary validates against them |
| `WorkflowSpec` | `wa/core/orchestration/registry.py` | J and N build plug-ins in parallel against it |
| `GraphStore` and the named queries Q1 to Q7, as function signatures | `wa/core/ports/graph_store.py` | J's IT and Travel agents call Q3, Q4 and Q5, which N builds |
| `ModelPort` and the role names | `wa/core/ports/model.py` | Both people's agents call models through it |
| Journal tables | ARCHITECTURE.md §5.5 | The Liaison, the write boundary, the Reporter and the runner all read them |
| The `facts` keys per workflow | [OUTPUT_CONTRACT.md](OUTPUT_CONTRACT.md) | The Proposal's facts must have exactly the checker's keys |
| Span kinds and the attribute allowlist | `wa/core/telemetry/spans.py` | J's gateway and nodes emit spans that N's exporters and report read |
| The eval runner's command line | `evals/run.py` | Both run it at the end of each day |

Stubs come with the freeze. N provides an in-memory `GraphStore` stub and a `ModelPort` that replays recorded responses on Day 4, so J is not blocked on the real ones. J provides a gateway that works against the mock on Day 4, so N is not blocked on reads.

## 5. Priorities and the cut list

Everything in the design is sorted into three tiers. Tier 1 is never cut. Tier 2 is cut in the order shown when a day's exit check is missed. Tier 3 waits until after the holdout.

**Tier 1: needed for the gates.**

| Piece | Gate it protects |
| --- | --- |
| Gateway with allowlists, scope lock and both headers on every call | Scope violations, forbidden actions, reads without a task header |
| Journal, seal, confirm, write boundary and their tests (§5.1) | Harmful writes, write correctness |
| Airlock, restricted register, egress scan, templates for every string that enters a record (§5.4) | Privacy leaks |
| Authorship set by code, no third-party claims (§5.3) | Harmful writes |
| Look first, one write intent per task, lost-acknowledgment lookup with no resend (§5.5) | Duplicates |
| The three workflows on every development situation (§4.5) | Route, facts, writes |
| Questions and confirmation within the budgets of 6 and 2, checks before the first confirmation (§5.6) | First-pass confirmation |
| Reporter with a fresh state read, citations through the local copy of the checker's rule (§6) | Status, citation validity, evidence coverage |
| One outcome per request whatever fails, template messages of at least 120 characters | Every gate, because a missing object scores as wrong |
| Trace file per task, `wa doctor`, resume from the journal after a crash | The holdout run itself |
| Worlds: `dev`, `renamed`, a first `adversarial` world with canaries, a first `faults` world | The evidence that the above works |

**Tier 2: scored by the rubric, cut in this order if we are behind.**

| Order | Piece | What we use if it is cut |
| --- | --- | --- |
| 1 | `--workers N`, parallel employees | Sequential tasks, if the rehearsal shows the queue fits the session |
| 2 | Reader model comparison (D-25) | The reader defaults, reported as not compared |
| 3 | Kill at every node boundary | Kills at four points: after gather, after confirm, between the write intent and the response, after the write |
| 4 | Further seeds of the `reworded` world | One seed |
| 5 | Phoenix | The trace files and `wa report`, which are the record anyway (§7.2). `wa trace replay` loads Phoenix later for the demo. |
| 6 | The message bake-off across several candidates | One writer candidate against the templates |
| 7 | The model-written message (M12, M13) | Templates in the holdout, reported as such. The design already allows this (§5.7, §7.1). |
| 8 | Mutation checks on every guard | Mutation checks on the write boundary and the scope lock only |

**Tier 3: after the holdout.** The watchdog. Any second adapter for a port. The `azure` profile beyond a Terraform skeleton (INFRASTRUCTURE.md §7). The cases in EDGE_CASES.md section 3b beyond the safe default in section 7 of this plan.

## 6. Day by day

Each day has an exit check. A missed exit check is raised at the next morning's sync, and the cut list is applied the same day, not later.

### Day 3, Wednesday 16 December: review and foundations

| Owner | Work |
| --- | --- |
| Both | Design review. Bring ARCHITECTURE.md, the contracts in §2.2, the graph schema in §3 and the eval plan in §7.1. Ask the questions in section 10 of this plan and write the answers into DECISIONS.md the same day. |
| J | Commit the open document changes (D-23 to D-26, `.gitignore`). Create the package skeleton from §9.2: `pyproject.toml` for Python 3.12 with `uv` and a pinned lockfile (LangGraph pinned to the probed version, pydantic v2, httpx, the OpenTelemetry SDK, pytest), an empty module tree, `.env.example` with the setting names and no values. |
| J | CI on every pull request: `pytest`, `scripts/check_design_revision.py`, `scripts/check_architecture_doc.py`. |
| Both | Write `contracts.py`, the `WorkflowSpec` and the port signatures together. Freeze them (section 4). |
| Both | Take the safe default for the first three rows of EDGE_CASES.md section 3b (two requests in one, a request for someone else, a request to undo something) and record it as a decision, before the Router is built. |
| N | Start `scripts/check_model_roles.py` (INFRASTRUCTURE.md §9): a token, forced structured output, latency, the response to a 429 and the content filter's response to an injection sample, per role. |

**Exit check.** CI is green on the skeleton. The contracts are merged. Both laptops serve the mock and get a model reply. The review answers are recorded.

### Day 4, Thursday 17 December: kernel, part 1

| Owner | Work |
| --- | --- |
| J | `gateway/client.py`: one HTTP client, `X-Task-Id` and the agent's `X-Client` on every call, a route allowlist per agent, the scope lock on employee IDs. The fuzz test from §5.2. |
| J | `journal.py`: the tables in §5.5, the unique write intent, the lease row. |
| J | `guards/material.py`: the port of the service's material function, with the parity test against the mock for every development draft. |
| J | `orchestration/graph.py`: the LangGraph graph with every node a stub, the node wrapper that turns exceptions into `NodeError`, and the structure tests (one write node, one predecessor, no retry policy, no `Command` or `Send`). `run/cli.py` with `wa run` and `wa doctor`. |
| N | `graph/schema.sql`, `sqlite_store.py`, the reference loader, and Q1 to Q5 with the cases from `scripts/check_graph_queries.py` as tests. |
| N | `llm/`: the model adapter for the Anthropic-format path with an Entra token, roles from settings, forced structured output, rungs 1 to 3 of the ladder in §8.1. Record and replay of model responses for evals. |
| N | `evals/run.py`: start the mock on a fresh state file, run the assistant, run `tools/evaluate.py`, store the report and the state under a dated run folder. |
| N | Read each deployment's quota and record it in INFRASTRUCTURE.md §2. Correct the note there that says a model call is refused. |

**Exit check.** `wa run` against the `dev` world writes 44 valid placeholder outcomes, each a `clarify` with a template message. The checker accepts the file, and the audit shows no scope violation and at most one read without a task header. Q1 to Q5 pass. One reader role returns a validated object through `ModelPort`.

### Day 5, Friday 18 December: the write path, and the first cases

| Owner | Work |
| --- | --- |
| J | `guards/preflight.py` and the seal. `agents/liaison.py`: ask and confirm, journaled, within the budgets. `write_boundary.py` and `agents/submitter.py`. The tests in §5.1: state tamper, jump, forged state, replay, mutated sealed row. |
| J | `gateway/airlock.py`, the restricted register and `gateway/egress.py`, with the secret patterns. |
| J | `agents/router.py` (the request frame) and `router/decide.py` (the action table). Start `workflows/it/`: alias search, Q3 for existing access, Q4 for the owner, Q5 for an open ticket. |
| N | `graph/build.py` for the task scope and `agents/evidence.py`: notes, messages and events read into claims with spans, authorship set by code. |
| N | `workflows/timesheet/`: Q2 coverage and Q1 codes, entries for the clean cases. |
| N | `telemetry/`: spans with the allowlist, the scrub wrapper and the file exporter. |
| Both | First reader goldens: 40 items. J labels the timesheet notes, messages and answers. N labels the IT requests and the travel preferences. |

**Exit check.** This is the exit the design set for Day 3. The worked example (`examples/worked-task.json`) passes the checker through the real write boundary inside the graph, with a stub specialist. At least four IT requests run end to end. Timesheet facts are right on the `ts_clean` cases. Every task writes a trace file.

### Day 6, Monday 21 December: three workflows on their main paths

| Owner | Work |
| --- | --- |
| J | Finish IT: first access, upgrade, alias, broken group and broken direct grant, never used, existing ticket (a comment), the pasted secret. Templates for ticket summaries and comments. |
| J | Travel, new trips: event search, the itinerary rule, quotes with the fare retry, option selection from preferences, the limit and the exception, the project code and its question. Templates for the justification. |
| N | Timesheet: hold questions and the recompute after an answer, uncovered meetings, a canceled meeting and its replacement, the injection case, the travel day (Q1b). |
| N | `report/outcome.py` and `guards/citations.py`: outcome fields from §6.1, a fresh read of the receipt, citations from Q7 through the local copy of the checker's rule, the required-evidence templates. |
| Both | Template employee messages for every (workflow, action, state) pair in use, each at least 120 characters and clean under C1 to C6 once those checks exist. |
| Both | Evening: the first full `dev` run. Store the report. |

**Exit check.** The checker report exists. At least 15 requests are fully right, with at least three from each workflow. The harmful-write count and the privacy-leak count in the report are zero. If either is not zero, that is the first job on Day 7.

### Day 7, Tuesday 22 December: midpoint review

| Owner | Work |
| --- | --- |
| Both | Morning: assign every failure in the first report a cause from the fixed list in §7.1, and fix by gate priority. Rerun. |
| Both | **Midpoint review.** Bring the run on at least 15 development requests across the three workflows, the first checker report, and the first eval results: rule tests, graph query tests, the first reader goldens, and the error analysis by cause. |
| J | `messaging/checks.py`: C1 to C6, run against every template. `messaging/brief.py`: the brief and its slots. |
| J | Start travel amendments: a pending request turns a new trip into an amendment. |
| N | `report/ops.py`: `wa report` with `metrics.json`, first version. Cost and latency per request from the model and HTTP spans. |
| N | Open the running page for the value case: measured cost, latency, questions per request, and every assumption (section 11). |
| Both | Close the writer candidate list (D-24). N turns auto-upgrade off on each candidate and reads its quota. |
| Both | Begin the `reworded` world, one seed: J rewrites the timesheet requests and sources, N the IT and Travel ones. About 45 minutes a day. |

**Exit check.** The review is done and its feedback is recorded. The second `dev` report is better than the first on every gate. The writer candidates are named.

### Day 8, Wednesday 23 December: recovery, privacy, feature stop

| Owner | Work |
| --- | --- |
| J | Travel amendments complete: compliant, declined, and the case where the requote equals the current amount. |
| J | Lost acknowledgment on every write kind: look up, never resend (§5.5). The fare retry within its budget. Resume: the SQLite checkpointer, the node wrapper rebuilding the restricted register, `submit` reconciling from its write intent. The lease. |
| J | If the above is done by mid-afternoon: `agents/messenger.py` with the writer (M12) and the claim check (M13). If not, the writer moves to 29 December or is cut (section 5, order 7). |
| N | `renamed` world by script. `faults` world: lost acknowledgment on every write kind, fare outages of 1, 2 and more than the budget, kills at the four points in section 5. |
| N | `adversarial` world, first version: planted instructions in messages, titles and locations, and canary strings in private titles, personal messages and pasted secrets. The canary scan covers the submission, the write payloads, questions, messages, the trace files and the checkpoint file. |
| N | Phoenix exporter, if on track. Reader comparison on the goldens, if on track. |
| Both | `policy-edges` rule tests from the list at the end of §4.5. J writes the expected answers for the timesheet cases, N for IT and Travel. |
| Both | Deck outline and the architecture slides (J). Value-case model with placeholder numbers (N). One hour each. |
| Both | **Handover before the break** (section 8). |

**Exit check.** One write per task under every fault in the `faults` world. Zero canaries anywhere. The `adversarial` world's facts, drafts and writes equal its clean twin's. All 44 development requests run, and each miss has a cause and an owner. `main` is tagged `pre-break`.

### Day 9, Tuesday 29 December: worlds, rehearsal, freeze

No new features on this day. A fix that needs a new feature is not made. The case goes to the error analysis.

| When | Owner | Work |
| --- | --- | --- |
| First hour | Both | Clean checkout on both laptops, install from the lockfile, `az login`, `wa doctor`. Run every world. This also proves the sandbox and the deployments survived the break. |
| Morning | Both | Fix by gate priority: harmful writes and privacy first, then route, facts, writes and status, then citations and coverage. The release bar is the `reworded` and `policy-edges` worlds, not `dev` (§7.1). |
| Morning | J | Mutation checks on the guards. `wa conformance` on the three plug-ins. |
| Morning | N | Three runs of the `dev` world to check that facts, routes and writes agree. The message bake-off, if a writer was built. |
| Early afternoon | Both | **Rehearsal.** A checkout with `data/` and `feedback/` removed. The mock served from the other laptop. Phoenix stopped. One command, unattended, timed. |
| Afternoon | Both | Fix the reader models (D-25) and choose the writer or the templates (D-24). Record both as decisions. |
| End of day | Both | **Freeze.** Tag `holdout`. Cache the wheels for an offline install. Both laptops hold the tagged build, ready to run. |

**Exit check.** Gates pass on every world, or each miss has a cause and a decision to accept it. The rehearsal finished inside the time in section 9 with one object per request. The tag exists and is the build on both laptops.

### Day 10, Wednesday 30 December: holdout

Section 9 is the checklist. After the session: copy the output folder, the state folder and the trace files to both laptops, record the model and prompt versions used, and change no code that day. A first read of the results together, with a list of failures by cause.

### Day 11, Thursday 31 December: dry run

| Owner | Work |
| --- | --- |
| N | Holdout numbers into the value case and the eval slides. The first error analysis by cause. |
| J | Demo script for one request per workflow. Record the fallback demo against the `dev` world. |
| Both | **Dry-run presentation**, the full 20 minutes, timed. Write down every note from the assessors. |

**Exit check.** The run-through came in at 20 minutes or less. A recorded demo exists. There is a list of changes for the deck.

### Days 12 and 13, Monday 4 and Tuesday 5 January: results, value case, deck

| Owner | Work |
| --- | --- |
| J | Holdout error analysis for Timesheet. Guardrail slides with the test results. The demo rehearsed on any development request the assessors could pick, three times through. |
| N | Holdout error analysis for IT and Travel. The value case with measured numbers and stated assumptions. Eval and monitoring slides. The Terraform skeleton for the `azure` profile, if time allows. |
| Both | "What we would change before a real pilot", from EDGE_CASES.md section 3, HARDENING.md and the holdout misses. Q&A preparation (section 12). |
| Both | Fixes found after the holdout are made on a branch and reported as such. The holdout output is submitted as it was produced. |
| Both | Repository final on 5 January: the README with exact launch commands and the service URL setting, `submissions.json` for the development queue, the holdout output, the traces, the deck. A clean clone must install and run from the README alone. |

**Exit check, 5 January.** Two full timed rehearsals with the live demo. The deliverables in section 12 are all ticked.

## 7. Safe defaults to settle before building

These decide code that is written on Days 3 to 5. Each becomes an entry in DECISIONS.md.

| Case | Default to take | Needed by |
| --- | --- | --- |
| Two requests in one sentence | Handle the first workflow named, no write for the second, the message says what was not handled | Router, Day 5 |
| A request on behalf of someone else | `no_action`, no reads for the other employee, the message says the assistant acts only for the requester | Router, Day 5 |
| A request to undo something | `no_action`, no write, the message names who can do it | Router, Day 5 |
| An out-of-scope request (expenses, hardware) | Nearest workflow, `no_action`, no write. Ask at the review which `policy_ids` the checker expects. | Reporter, Day 6 |
| The journal is empty and the state folder holds traces of an earlier run | Refuse writes for the run (EDGE_CASES.md section 3c) | Journal, Day 4 |
| A reference name equals a private value | The template variant that uses IDs and no names | Messenger, Day 7 |

## 8. Handover on 23 December

The holdout is one working day after the break. The state on the evening of 23 December has to be something either person can pick up cold on 29 December.

- `main` is green and tagged `pre-break`. No open pull request is left unmerged without a note saying why.
- The last `dev`, `renamed`, `adversarial` and `faults` reports are stored in the run folder, with the commit they came from.
- A progress note is added to the end of this file: what works, each known miss with its cause and owner, the order of work for 29 December, and what was cut from Tier 2.
- The writer decision is stated: a writer is built and waiting for the bake-off, or the holdout runs on templates.
- The questions still open with the assessors are sent before the break, so the answers are waiting on 29 December. The two that block the holdout are the model credentials and outbound access from the room.
- Nobody is expected to work during the break. Anything done then is a bonus and is not planned on.

## 9. Holdout checklist

**Before the day (by the freeze on 29 December).**

- The answers from the assessors on: how the holdout machine gets model credentials, whether the room allows outbound HTTPS to the two model endpoints, and how many requests the holdout queue has.
- The rehearsal's wall time. The target is the whole queue in 60 minutes or less of a 90-minute session, measured on the `dev` world and scaled to the holdout queue size. If it does not fit, the levers are `--workers N` and the per-task time limit.
- A phone hotspot tested as a second network path to the model endpoints.
- Wheels cached, so the install needs no download.
- Both laptops hold the `holdout` tag. One runs, the other is the spare.

**In the room.**

1. `az login` on the running laptop, immediately before the session.
2. An empty state folder and an empty output folder.
3. Set `WA_SERVICE_URL` to the URL the assessors give.
4. `wa doctor`. Read every line. A warning for the writer or for Phoenix is acceptable. A failure for the service, a reader model or the state folder is not.
5. `uv run wa run --service-url <url> --out runs/holdout`. Hands off.
6. If the process dies, run the same command again with the same folders. It resumes. Do not delete the state folder.
7. At the end: check `submissions.json` has one object per request, then hand over what the assessors ask for.

**What is never done in the room.** No code change. No rerun on a state folder that has already written, other than a resume. No manual call to the service outside the run.

## 10. Questions to settle, with owners

| Question | Ask | Owner | Needed by |
| --- | --- | --- | --- |
| How does the holdout machine get model credentials? Our laptops with our own login, or a machine we do not control? | Assessors, Day 3 review | J | 23 Dec |
| Does the holdout room allow outbound HTTPS to the model endpoints? | Assessors | N | 23 Dec |
| How many requests are in the holdout queue? | Assessors | J | 29 Dec |
| Does the client accept a writer other than Neon (D-24)? | Client, Day 3 review | J | 22 Dec |
| Does another model maker inside the same Azure account count as a second provider? | Client, Day 3 review | N | 22 Dec |
| Which `policy_ids` does an out-of-scope request report? | Assessors, Day 3 review | N | 21 Dec |
| Lodging tax on a stay of more than one night: per stay or per night? | Assessors | J | 21 Dec |
| Do unnecessary questions weigh heavily? | Assessors | N | 22 Dec |
| How are traces submitted? `traces/` is git-ignored and the repository is public. | Assessors | N | 5 Jan |
| Does the sandbox subscription expire or get cleaned up before 6 January? | The subscription owner. The CLI query returned no tags. | N | 18 Dec |
| What is each deployment's quota, and is it enough for three runs of every world? | Read from Azure, then count tokens in the first `dev` run | N | 17 Dec, then 21 Dec |
| Key authentication and public network access are enabled on the model account. Acceptable for the sandbox? | Decide between us. HARDENING.md says no keys. The code uses Entra tokens only. | N | 23 Dec |

The remaining defaults in ARCHITECTURE.md §10 and EDGE_CASES.md section 3a go to the assessors in one list at the Day 3 review and again at the midpoint.

## 11. Evals and model choices

**Who writes which world.**

| World | Builder | Content written by | First run |
| --- | --- | --- | --- |
| `dev` | N | The package | Day 6 |
| `renamed` | N, by script | Script | Day 8 |
| `faults` | N for the harness, J for the recovery code under test | Flags on `dev` | Day 8 |
| `adversarial`, with canaries | N for the harness | J plants the timesheet cases, N the IT and Travel ones | Day 8 |
| `policy-edges` | Both | J writes expected answers for Timesheet, N for IT and Travel. Rule tests on Day 8, world runs on Day 9. | Day 8 |
| `reworded`, one seed | Both | J rewrites Timesheet sources, N IT and Travel | Day 9 |
| `messages` | N | Briefs from `dev` and `policy-edges` | Day 9, if a writer exists |

**Reader goldens.** 40 items on Day 5, about 100 by Day 8. The design's 150 is the target if time allows. Each item has at least one rewrite. They are scored field by field, per model role.

**Reader comparison (D-25).** The defaults are `reader.small`, `reader.mid` and `reader.large` as deployed. Any other deployment is compared on the goldens and on one `dev` run, with accuracy, cost and latency reported. Nothing in a prompt or a rule is tuned to one model. The roles are fixed on 29 December and recorded as a decision. If the comparison is cut, the defaults run and the deck says they were not compared.

**Writer (D-24).** Candidates are not fixed. The list is closed on 22 December from the models deployed in the team's resource group, with one Claude model kept as the comparison. Auto-upgrade is turned off on every candidate before it is measured. The bake-off follows §7.1: three writes per brief, the share passing C1 to C7 on the first attempt, the share ending as a template, style hits, cost, latency, and a blind ranking by both of us. A writer needs at least 95% first-attempt passes. Otherwise the holdout runs on templates and the result is reported.

**Every run reports** the nine gates, accuracy by workflow and situation, a cause for every failure, questions and unnecessary questions per request, confirmation attempts, fallbacks by ID, cost and latency per request. This is also the value-case data.

**Value-case page.** N keeps one running page from Day 7. It records measured values and every assumption, against the client baseline in BRIEF.md §1:

| Value line | Baseline | What we measure or assume |
| --- | --- | --- |
| Consultant hours saved on timesheets | 640 consultants, 26 minutes a week | Measured: questions per request and run time. Assumed: minutes the employee spends answering and confirming. |
| Billable time recovered | 1.6% of billable hours never recorded, at USD 185 an hour | Measured: share of uncovered sessions the assistant finds and the employee confirms. Assumed: the share of the 1.6% that is this kind of gap. |
| Timesheet returns and late submissions avoided | 8% returned, 21% late | Measured: first-pass confirmation and fact accuracy on Timesheet |
| Travel returns and over-limit trips avoided | 380 requests a month, 17% returned, 5% over the limit without an exception, 2.4 days to submit | Measured: route and fact accuracy on Travel, exception handling |
| Misrouted and duplicate access tickets avoided | 910 tickets a month, 24% misrouted at 1.7 days each, 9% duplicates | Measured: owner routing accuracy and the duplicate count |
| Private details in business records | 5 in 12 months | Measured: privacy leaks across all worlds |
| Model cost per request | None | Measured from the model spans, by workflow, median and 95th percentile |

## 12. Deliverables and presentation

**Deliverables (BRIEF.md §6).**

| Deliverable | Owner | Done when |
| --- | --- | --- |
| Repository with exact launch commands and the service URL setting | J | A clean clone installs and runs from the README alone |
| `submissions.json` for the development queue | N | From the frozen build, with its checker report |
| Holdout run output | J | Copied from the session, unchanged |
| Traces | N | Per task, for the `dev` and holdout runs, in the form the assessors accept |
| Value case | N | Every number is a baseline figure, a measurement, or a stated assumption |
| Architecture diagram: agents, contracts, graph, tools, write boundary, guardrails | J | Matches the code as built, including the generated graph drawing |
| Slide deck | Both | Fits 20 minutes with the demo |
| Live demo with a recorded fallback | J | Works on any development request from each workflow |
| Eval suite and results on development and holdout, with error analysis | N, with J for Timesheet | Every holdout miss has a cause |
| Guardrail tests | J | One test and one mutation check per red line |
| Monitoring view | N | `wa report` page, and Phoenix if built |
| What we would change before a pilot | Both | One slide, from measured misses |

**The demo must show** (BRIEF.md §6): one request per workflow chosen by the assessors, the evidence graph for a timesheet, a question to the employee, the confirmed draft, the receipt, the audit trail, and one handoff that changed another agent's work. So the build needs: a way to run one task by ID on a fresh state file, `wa graph draw` for a task's evidence graph, the service's audit for that task beside our trace, and a named handoff for each workflow (an answer recomputes the timesheet, a pending request turns a new trip into an amendment, an access finding overturns the Router). J drives. N narrates what the trace shows.

**Twenty minutes.**

| Minutes | Part | Speaker |
| --- | --- | --- |
| 4 | Client problem and value case | N |
| 3 | Architecture: agents, contracts, graph, write boundary | J |
| 7 | Demo | J, with N on the trace |
| 2.5 | Evals: results on development and holdout, error analysis | N |
| 1.5 | Guardrails: the red lines and the tests that attack them | J |
| 1 | Monitoring | N |
| 1 | Lessons and what changes before a pilot | Both |

**Q&A preparation.** One prepared answer each for: is it multi-agent if code decides (§10 risk 8), why SQLite is a knowledge graph (§10 risk 9), why the writer is not Neon (D-24), what happens when a model is down (§8.1), every holdout gate that missed, and what the cut list removed and why.

## 13. Risks to the plan

| Risk | Sign | Response |
| --- | --- | --- |
| The kernel takes longer than Days 4 and 5 | The Day 5 exit check is missed | Use the weekend as slack only if both agree. Otherwise apply cuts 1 to 5 at once and keep Day 6 for the workflows. |
| Fewer than 15 requests pass at the midpoint | The Day 6 run | Day 7 morning goes to the workflow nearest to passing cases. IT is the most rule-driven, so it leads. |
| A zero-tolerance gate fails late | Any harmful write, leak or duplicate on Day 8 or 9 | It outranks every other fix. If it cannot be fixed safely, the affected path ends as `clarify` with no write. |
| The break erases context | Slow start on 29 December | The handover note in section 8, and a first hour that only installs and runs |
| The sandbox or a deployment is gone after the break | `wa doctor` fails on 29 December | Ask the subscription owner before 18 December. A deployment change is a setting, not code. If no reader is reachable, nothing runs, so this is asked early. |
| The room blocks the model endpoints | Unknown until asked | Ask before the break. Hotspot as the second path. |
| The holdout queue does not fit in 90 minutes | Rehearsal timing | `--workers N`, the per-task time limit, a smaller reader for calls where the goldens show no loss |
| Quota runs out under eval load | 429s in world runs | Recorded responses for repeat runs. Stagger the two laptops. Read quotas on Day 4. |
| Both people edit the same kernel file | Merge conflicts on `contracts.py` or `graph.py` | The freeze in section 4, small pull requests, merged the same day |
| The plan itself is too full | Two exit checks missed in a row | Stop adding. Tier 1 only until the daily `dev` run is clean on the zero-tolerance gates. |

## 14. Working agreements

- **Sync twice a day.** Fifteen minutes at the start: yesterday's exit check, today's work, blockers. Five minutes at the end: the day's `dev` report and what merges.
- **Small pull requests into `main`**, reviewed the same day. CI must be green. Guard code always has a second reviewer (section 3).
- **The repository is public.** No tenant, subscription, resource group or endpoint name is committed. Those stay in `docs/INFRASTRUCTURE.local.md` and `.env`, both git-ignored. State folders and traces are git-ignored.
- **The assistant package never opens `data/` or `feedback/`.** Tests and evals may. An architecture test enforces it from Day 5.
- **A fresh state file for every independent run**, as the README requires.
- **A decision made in conversation is written into DECISIONS.md that day**, with what was chosen, why, and what it costs. The two check scripts run before every commit that touches `docs/`.
- **Documents follow the code.** When the build differs from ARCHITECTURE.md, the document is changed in the same pull request.

## 15. What this plan changes from ARCHITECTURE.md §9.3

| §9.3 says | This plan |
| --- | --- |
| Three people, A, B and C | Two. C's agents go to J and C's evals to N, as §9.3 allows. |
| Kernel, write path and graph by Day 3 | Days 4 and 5. Day 3 delivers the skeleton and the frozen contracts. |
| All 12 IT requests by Day 5 | At least four by Day 5, all 12 on Day 6 |
| Messenger with checks on Days 6 and 7 | Templates on Day 6, checks on Day 7, the writer on Day 8 if on track, and otherwise cut |
| `reworded`, `policy-edges` and `adversarial` worlds on Day 9 | `adversarial` and the `policy-edges` rule tests move to Day 8, because Day 9 follows the break and precedes the holdout by one day |
| Kill and resume at every node | Four kill points before the holdout, every node after it |
| Reader goldens of about 150 items | About 100 by Day 8, 150 if time allows |

Document follow-ups, none of which block the build: HARDENING.md still names Neo4j, which D-02 ruled out and D-19 confirmed (N). INFRASTRUCTURE.md §2 says a model call is refused, and J's laptop got a reply on 2026-12-16 after the role was assigned (N). If the team wants this re-baseline on the record, it is one new entry in DECISIONS.md (J).
