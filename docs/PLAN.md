# My Work Assistant: delivery plan

This plan was written on 2026-12-16 (Day 3). No assistant code is written yet. The project configuration, the lockfile, CI and the test isolation guard are on `main`. This document says who builds what, on which day, and how we know each piece is done. The design is in [ARCHITECTURE.md](ARCHITECTURE.md), the decisions in [DECISIONS.md](DECISIONS.md), the infrastructure in [INFRASTRUCTURE.md](INFRASTRUCTURE.md) and the open cases in [EDGE_CASES.md](EDGE_CASES.md). Where this plan and ARCHITECTURE.md §9.3 differ on dates or owners, this plan is the current one. Section 15 lists the differences.

Team: **Julian Marchington (J)** and **Niraj Pankhania (N)**.

## 1. The plan in one page

1. **We are about three days behind the design's build order.** ARCHITECTURE.md §9.3 expected the kernel and the write path by Day 3. The design is done and the code is not started. To catch up, we first build one minimal path through all three workflows. Section 5 names in advance what gets cut.
2. **Six build days remain before the holdout:** 17, 18, 21, 22 and 23 December, then 29 December. The holdout is on 30 December, the day after we return from the break.
3. **Features stop at the end of 23 December, before the break.** 29 December is for eval worlds, fixes and the rehearsal. The holdout runs what is on `main` on the evening of 23 December, plus the fixes made on 29 December.
4. **The work is split by workflow, with the kernel on one person.** After half a day together on the shared contracts, N builds the kernel (gateway, graph, journal, the write path, the Reporter, the task graph) and then Timesheet. J builds the Travel and IT rules, which need no kernel, then the model adapter, the Router, the airlock, the reader prompts, the eval runner and the Messenger. Each writes the expected answers for the other's workflows. Section 3 has the split and the pieces still to confirm.
5. **We work in the order of the gates.** The zero-tolerance gates come first (harmful writes, privacy, duplicates, forbidden actions). Route, facts, writes and status come next, then citations and evidence. Last is everything the rubric scores but the checker does not (model-written message, Phoenix, model comparisons).
6. **Every working day ends with a full `dev` run and a stored checker report**, from Day 6 on. We measure progress by the gate results in that report.

## 2. Calendar

Day 1 was Monday 14 December 2026. No work is planned for weekends. They are the only spare time in the schedule.

| Day | Date | What happens |
| --- | --- | --- |
| 3 | Wed 16 Dec | **Design review (30 min).** Repo skeleton. Contracts frozen. |
| 4 | Thu 17 Dec | Kernel foundations: gateway, graph store, journal. Travel rules. Eval runner. Personal machines tested. |
| 5 | Fri 18 Dec | The write path and the Reporter. IT rules. Model adapter. First airlock. **Work laptops handed in.** |
| | Sat 19, Sun 20 Dec | Not planned. Slack. |
| 6 | Mon 21 Dec | The task graph, WA-D002 end to end, then all three workflows on it. First full `dev` run. |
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

One owner per piece. The other person reviews it. "Kernel" paths are under `src/core`, as in ARCHITECTURE.md §9.2. The split was changed on 2026-12-16, after the first version of this plan: **N takes the kernel and Timesheet. J takes Travel and IT, which need no kernel to start, and the model adapter.**

**Step 0, together, about half a day.** The shared contracts are written as code stubs and merged before anything else: the typed records from ARCHITECTURE.md §2.2, the graph schema and the store interface, the plug-in interface from §2.5, and the model port. After the merge, a change to any of them needs both people (section 4).

**Step 1, in parallel, in this order.**

| Order | N: the kernel, then Timesheet | J: Travel and IT, then the model adapter |
| --- | --- | --- |
| First | The gateway (headers, scope lock), the SQLite graph store and builder, the journal | Travel rules as pure functions over the typed records: itinerary, option filter, estimate, tier limit, exception |
| Then | The Employee Liaison (ask, confirm), the Submitter (hash recheck, lookup after a lost acknowledgment), the Reporter and citations | IT rules the same way: effective access, the §4.4 decision table, owner routing, the open-ticket update |
| Then | The task graph in LangGraph, with WA-D002 passing the checker end to end | The model adapter, then reader prompts and hand-labelled examples for Travel and IT |
| Then | Timesheet | Travel and IT wired into the task graph as plug-ins |

**By area.** Rows marked *proposed* are pieces that the agreed split above does not name. This plan assigns them by workload, and N has not agreed to them yet (the list below the table).

| Area | J | N |
| --- | --- | --- |
| Shared, written together and then frozen | `contracts.py`, the `WorkflowSpec`, port signatures, `TaskState` | the same |
| Kernel | `llm/` (model adapter, roles, the fallback ladder). Nothing else in `src/core` except the rows below. | `gateway/` (client, allowlists, scope lock), `journal.py`, `graph/` (schema, store, build, queries), `guards/` (material, preflight, citations), `write_boundary.py`, `agents/liaison.py`, `agents/submitter.py`, `report/outcome.py`, `orchestration/`, `run/` |
| Kernel, *proposed* | `gateway/airlock.py` and `gateway/egress.py`, `agents/router.py` and `router/decide.py`, `telemetry/` (spans, scrub wrapper, file exporter, Phoenix), `report/ops.py` and `assistant report` | `agents/evidence.py`, `graph/export.py` |
| Workflows | `workflows/travel/`, `workflows/it/`: rules, agents, reader prompts, templates | `workflows/timesheet/`: the same |
| Employee message, *proposed* | `messaging/` and `agents/messenger.py`: the brief, checks C1 to C6, templates for IT and Travel, the writer and the claim check | Templates for Timesheet |
| Recovery | The fare retry (Travel) | Lost acknowledgment (in the Submitter). *Proposed:* resume, the lease, the time limit per task and per run. Moved to J on 2026-12-23, see below. |
| Evals, *proposed* | `evals/run.py`, the world builders and harnesses (`renamed`, `faults`, `adversarial`), the cause taxonomy. Reader comparison and the message bake-off. Expected answers and policy-edge labels for **Timesheet**. | Expected answers and policy-edge labels for **IT and Travel**. Guard tests and mutation checks, with the guards. |
| Reader examples | Hand-labelled examples for Travel and IT | Hand-labelled examples for Timesheet and the Evidence reader |
| Azure and models | `scripts/check_model_roles.py`, quotas read and recorded | Deployment settings in the resource group, `INFRASTRUCTURE.md` |
| Presentation, *proposed* | Client problem and value case, evals, monitoring. Drives the live demo. | Architecture, guardrails. Narrates the trace in the demo. |
| After the holdout | Error analysis for Timesheet. Value case numbers. Demo script and recording. | Error analysis for IT and Travel. The `azure` profile skeleton. |

**To confirm with N.** The agreed split names the pieces in the Step 1 table and no others. These are the placements this plan assumes until N says otherwise:

1. **The Messenger stays with J**, as in the first split, although it sits under `src/core`.
2. **The eval runner, the world harnesses, telemetry, the Router, the airlock and the egress scan are with J.** N's column already holds the whole write path, the graph and a workflow of 18 requests, and N's Day 6 cannot also take the Router. J's rules do not need the kernel, so J has room on Days 4 and 5. The person who did not write the recovery code builds the harness that kills it. The airlock is guard code, so N reviews every change to it.
3. **The Evidence agent, resume, the lease and the time limit go to N** as kernel. If N is behind at the Day 5 exit check, the Reporter and citations pass to J (section 13).
4. **The presentation follows the build.** N built the write boundary and the guards, so N presents architecture and guardrails. J presents the value case, evals and monitoring. This swaps the first split.
5. **Reader examples for Travel and IT are labelled by J**, who also writes those prompts. That is a weaker check than labels from the other person, so N reviews a sample of ten before they are used to compare models.

Two rules follow from the split.

- **Each person tests the other's workflow.** The person who wrote a rule does not write its expected answers. This is the "labels written by someone who did not write the rule" in ARCHITECTURE.md §7.1. J writes the rules for IT and Travel, so N writes their expected answers. N writes the rules for Timesheet, so J writes its expected answers.
- **Guard code is always reviewed.** Any change under `gateway/`, `guards/`, `write_boundary.py`, `journal.py` or `agents/liaison.py` needs the other person's review before it merges, however small. Most of it is N's, so J is usually the reviewer and must understand it well enough to present it. The airlock and the egress scan are J's and N reviews them.

## 4. Interfaces to freeze on Day 3

This is Step 0. We write these together before the split, because every later piece depends on them. After the freeze a change needs both people to agree and lands the same day.

| Interface | Where | Why it must be fixed first |
| --- | --- | --- |
| Kernel shapes: `RequestFrame`, `Span`, `WorkClaim`, `EventFact`, `AnswerFact`, `Finding`, `Proposal`, `RouteDecision`, `Draft`, `SealedDraft`, `Confirmation`, `WriteResult`, `MessageBrief`, `Outcome`, `TaskState`, `NodeError` | `src/core/contracts.py` | Every agent boundary validates against them. J's rules take and return these records with no kernel present. |
| `WorkflowSpec` | `src/core/orchestration/registry.py` | J and N build plug-ins in parallel against it |
| The graph schema, `GraphStore` and the named queries Q1 to Q7, as function signatures | `src/core/ports/graph_store.py` | J's IT and Travel agents call Q3, Q4, Q5 and Q6, which N builds |
| `ModelPort` and the role names | `src/core/ports/model.py` | N's Evidence agent and Timesheet readers call models through the adapter J builds |
| Journal tables | ARCHITECTURE.md §5.5 | The Liaison, the write boundary, the Reporter and the runner all read them |
| The `facts` keys per workflow | [OUTPUT_CONTRACT.md](OUTPUT_CONTRACT.md) | The Proposal's facts must have exactly the checker's keys |
| Span kinds and the attribute allowlist | `src/core/telemetry/spans.py` | N's gateway and nodes emit spans that J's exporters and report read |
| The eval runner's command line | `evals/run.py` | Both run it at the end of each day |

We write two stubs as part of the freeze. The `GraphStore` stub is in-memory and the `ModelPort` stub replays recorded responses, so J's rules and N's kernel are both testable on Day 4 before the real store and the real adapter exist. J's rules are tested on typed records built by hand from the development data until N's graph can supply them.

## 5. Priorities and the cut list

The design is sorted into three tiers. We never cut Tier 1. When we miss a day's exit check, we cut Tier 2 in the order shown. Tier 3 waits until after the holdout.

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
| Trace file per task, the start-of-run checks, a time limit per task and per run, resume from the journal after a crash | The holdout run itself |
| Worlds: `dev`, `renamed`, a partial `reworded` world, a first `adversarial` world with canaries, a first `faults` world | The evidence that the above works |

**Tier 2: scored by the rubric, cut in this order if we are behind.**

| Order | Piece | What we use if it is cut |
| --- | --- | --- |
| 1 | `--workers N`, parallel employees | Sequential tasks. This is cut only if the timing of the Day 6 run shows the queue fits the session (section 9). If it does not fit, this moves to Tier 1 and is built on Day 7. |
| 2 | Reader model comparison (D-25) | The reader defaults, reported as not compared |
| 3 | Kill at every node boundary | Kills at four points: after gather, after confirm, between the write intent and the response, after the write |
| 4 | Further seeds of the `reworded` world | One seed |
| 5 | Phoenix | The trace files and `assistant report`, which are the record anyway (§7.2). `assistant trace replay` loads Phoenix later for the demo. |
| 6 | The message bake-off across several candidates | One writer candidate against the templates |
| 7 | The model-written message (M12, M13) | Templates in the holdout, reported as such. The design already allows this (§5.7, §7.1). |
| 8 | Mutation checks on every guard | Mutation checks on the write boundary and the scope lock only |
| 9 | `assistant conformance` as its own command | **Cut on 2026-12-16.** The same guard tests, run by `pytest` against each of the three plug-ins (N writes them on Day 5 with the plug-in as a parameter). |

**Tier 3: after the holdout.** The watchdog. Any second adapter for a port. The `azure` profile beyond a Terraform skeleton (INFRASTRUCTURE.md §7). The cases in EDGE_CASES.md section 3b beyond the safe default in section 7 of this plan.

## 6. Day by day

Each day has an exit check. If we miss one, we raise it at the next morning's sync and apply the cut list that day.

### Day 3, Wednesday 16 December: review and foundations

| Owner | Work |
| --- | --- |
| Both | Design review. Bring ARCHITECTURE.md, the contracts in §2.2, the graph schema in §3 and the eval plan in §7.1. Ask the questions in section 10 of this plan and write the answers into DECISIONS.md the same day. |
| J | Commit the open document changes (D-23 to D-26, `.gitignore`, this plan). Create the package skeleton from §9.2: `pyproject.toml` for Python 3.12 with `uv` and a pinned lockfile (LangGraph pinned to the probed version, pydantic v2, httpx, the OpenTelemetry SDK, pytest), an empty `src/` whose modules are added as they are written, `.env.example` with the setting names and no values. |
| J | CI on every pull request: the hygiene check, the four document checks (`scripts/check_service_assumptions.py`, `check_design_revision.py`, `check_architecture_doc.py`, `check_graph_queries.py`), lint, format, types and `pytest`. |
| Both | **Step 0.** Write the typed records, the graph schema and store interface, the `WorkflowSpec` and the model port together, as code stubs. Merge and freeze them (section 4). |
| Both | Take the safe default for the first three rows of EDGE_CASES.md section 3b (two requests in one, a request for someone else, a request to undo something) and record it as a decision, before the Router is built. |
| J | Start `scripts/check_model_roles.py` (INFRASTRUCTURE.md §9): a token, forced structured output, latency, the response to a 429 and the content filter's response to an injection sample, per role. |

**Exit check.** CI is green on the skeleton. The contracts are merged. Both laptops serve the mock. J's laptop gets a model reply, and N's is confirmed or has a date. The review answers are recorded.

### Day 4, Thursday 17 December: kernel foundations, and the Travel rules

| Owner | Work |
| --- | --- |
| N | `gateway/client.py`: one HTTP client, `X-Task-Id` and the agent's `X-Client` on every call, a route allowlist per agent, the scope lock on employee IDs. The fuzz test from §5.2. |
| N | `graph/schema.sql`, `sqlite_store.py`, the reference loader and `graph/build.py` for the task scope, with Q1 to Q5 and tests. `scripts/check_graph_queries.py` has cases for Q1 to Q4 and Q7 and none for Q5 or Q6, so N writes those: an open ticket for the same resource, a closed one, and a ticket for another resource. |
| N | `journal.py`: the tables in §5.5, the unique write intent, the lease row. |
| N | Confirm a model call from N's work laptop. |
| J | Travel rules as pure functions over the typed records, in `workflows/travel/`: the itinerary rule, the option filter, the estimate, the tier limit, the exception. A test for each of the 14 development travel requests' facts, from records built by hand. |
| J | `evals/run.py`: start the mock on a fresh state file, run the assistant, run `tools/evaluate.py`, store the report and the state under a dated run folder. Until `assistant run` exists it is tested on `examples/worked-task.json`. |
| J | Read each deployment's quota and record it in INFRASTRUCTURE.md §2. The architecture test that fails if the assistant package opens `data/`, `feedback/`, `dev/` or `policies/` (section 14), added to CI. |
| Both | **One hour each, set aside: the personal machines** (section 16). Install, sign in, one model call, clone, serve the mock, run the tests. Ask for permission to use personal machines before any git-ignored file is copied to one. Laptops are handed in tomorrow, so a problem found today can still be fixed. |

**Exit check.** The gateway's fuzz test passes, and a scripted read of the queue and one employee's sources shows no scope violation in the service's audit. Q1 to Q5 pass on the real store. The journal refuses a second write intent for one task. The Travel rules give the labelled facts for the development travel requests that need no employee answer. The eval runner stores a checker report. Both personal machines have been tested, and each result is written into section 16.

### Day 5, Friday 18 December: the write path, the IT rules, the model adapter and the first airlock

| Owner | Work |
| --- | --- |
| N | `guards/material.py`: the port of the service's material function, with the parity test against the mock for every development draft. `guards/preflight.py` and the seal. |
| N | `agents/liaison.py`: ask and confirm, journaled, within the budgets. `write_boundary.py` and `agents/submitter.py`, with the hash recheck and the lookup after a lost acknowledgment. The tests in §5.1: state tamper, jump, forged state, replay, mutated sealed row. |
| N | `report/outcome.py` and `guards/citations.py`: outcome fields from §6.1, a fresh read of the receipt, Q7 with tests, citations through the local copy of the checker's rule. |
| N | Q6 (trip charge code) with tests. J's Travel plug-in needs it on Day 6. |
| Both | **Hand-in, one hour each, set aside** (section 16). Push every branch. Copy the git-ignored files across, once permission is given. The write path is N's work for this day, so N's hand-in is done first thing or last thing, not in the middle of it. |
| J | IT rules as pure functions, in `workflows/it/`: effective access, the §4.4 decision table, owner routing, the open-ticket update. A test for each of the 12 development IT requests' facts. `router/decide.py`, the action table, written the same way. |
| J | `llm/`: the model adapter for the Anthropic-format path with an Entra token, roles from settings, forced structured output, rungs 1 to 3 of the ladder in §8.1. Record and replay of model responses for evals. The holdout runs on our own machine (section 9), so no key-based credential path is built. |
| J | The first airlock, in `gateway/airlock.py`, with the restricted register: private event titles, third-party text and the secret patterns are held back at the gateway before any agent or model sees them. It must be merged before the Evidence agent reads anything on Day 6. N reviews it. |
| Both | First reader examples: 40 items. J labels the IT requests and the travel preferences. N labels the timesheet notes, messages and answers. N reviews ten of J's. |
| Both | Begin the `reworded` world, one seed. J rewrites the timesheet requests and sources, N the IT and Travel ones. About 45 minutes a day through Day 8. The rewrites written for the reader examples are reused. |

**Exit check.** The write-path tests of §5.1 pass against the mock: a confirmed sealed draft is written once, and each of the five attacks is refused. The IT rules give the labelled facts for the development IT requests that need no employee answer. One reader role returns a validated object through `ModelPort` on the real adapter. The airlock holds back a private title, a third-party message and a pasted secret read through the gateway. Q1 to Q7 pass. Both work laptops are handed in with nothing left only on them. If N's list is not done, J takes the Reporter and citations on Monday morning, before the plug-ins.

### Day 6, Monday 21 December: the task graph, and three workflows on it

| Owner | Work |
| --- | --- |
| N | Morning: `orchestration/graph.py`, the LangGraph graph, with the node wrapper that turns exceptions into `NodeError` and the structure tests (one write node, one predecessor, no retry policy, no `Command` or `Send`). `run/cli.py` with `assistant run`, `assistant run --task <id>` for one task on a fresh state file (development and the demo), and `assistant doctor`. The run makes the doctor's checks itself at its start, after the one queue read (§7.2). **WA-D002 passes the checker end to end, through the real write boundary, with a stub specialist** that returns the proposal from `examples/worked-task.json`. WA-D002 is a timesheet, and the Evidence agent and the Timesheet plug-in do not exist yet. This is the exit the design set for Day 3. |
| N | Midday: `agents/evidence.py`: notes, messages and events read into claims with spans, authorship set by code. It reads only through the airlock merged on Day 5. |
| N | Afternoon: `workflows/timesheet/`: Q2 coverage and Q1 codes, entries for the clean cases. The travel day (Q1b) moves to Day 7. |
| J | Morning: `agents/router.py`, the request frame and its prompt, on top of the action table from Day 5. Reader prompts for IT and Travel. The plug-in agents around the rules, tested against the `GraphStore` and `ModelPort` stubs: alias search, Q3, Q4 and Q5 for IT, event search, quotes with the fare retry, option selection from preferences, and Q6 for Travel. |
| J | Afternoon, once the graph runs WA-D002: wire IT and Travel in as plug-ins. IT first: first access, upgrade, alias, broken group and broken direct grant, never used, existing ticket (a comment). Then Travel, new trips, with the project code and its question. Templates for ticket summaries, comments and the justification. |
| Both | Template employee messages for every (workflow, action, state) pair in use, each at least 120 characters. |
| Both | Evening: the first full `dev` run. Store the report. **Time it.** The eval runner records the wall time per task and for the queue, because the trace files do not exist until Day 7. Project it to the holdout queue size (section 9). |

**Exit check.** The checker report exists. At least 15 requests are fully right, with at least three from each workflow. Timesheet starts last, so its three are the `ts_clean` cases. If the graph is not running WA-D002 by midday, the evening run is IT and Travel only and the timesheet cases join on Day 7 morning. The harmful-write count and the privacy-leak count in the report are zero. If either is not zero, that is the first job on Day 7. The projected holdout run time is written down, and the decision on `--workers N` is made from it.

### Day 7, Tuesday 22 December: midpoint review

| Owner | Work |
| --- | --- |
| Both | Morning: assign every failure in the first report a cause from the fixed list in §7.1, and fix by gate priority. Rerun. |
| Both | **Midpoint review.** Bring the run on at least 15 development requests across the three workflows, the first checker report, and the first eval results: rule tests, graph query tests, the first reader examples, and the error analysis by cause. |
| N | Timesheet: hold questions and the recompute after an answer, uncovered meetings, a canceled meeting and its replacement, the injection case, the travel day (Q1b). |
| J | `gateway/egress.py`: the egress scan on everything that leaves (write payloads, questions, messages, the submission, spans). The airlock completed for every source type. N reviews both. |
| J | M9, the model check for secrets the patterns miss (D-42), in `gateway/`, through the model adapter from Day 5. Code checks that each piece the model names is in the text, then cuts it. A text with no valid answer is not quoted. Tests use a fake `ModelPort`. Scored once on the unread list `heldout_d.json`, where the patterns alone missed 33 of 63. N reviews it. |
| J | `telemetry/`: spans with the allowlist, the scrub wrapper and the file exporter. This moved from Day 5 to make room for the Router and the airlock. |
| N | The time limit per task and per run (§8.3): a task over its limit ends as `clarify` with no write. `--workers N`, only if the Day 6 timing says the queue does not fit. One employee's tasks stay in order on one worker (§5.5). |
| J | `messaging/checks.py`: C1 to C6, run against every template. `messaging/brief.py`: the brief and its slots. |
| J | Start travel amendments: a pending request turns a new trip into an amendment. |
| J | `renamed` world by script, moved from Day 8. |
| J | `report/ops.py`: `assistant report` with `metrics.json`, first version, if the rows above are done. Otherwise it is the first job on Day 8 and the writer gives way to it. Open the running page for the value case (section 11). |
| N | `graph/export.py` and `assistant graph draw`, if the timesheet work above is done. Otherwise on Day 8, or by J. |
| Both | Close the writer candidate list (D-24). N turns auto-upgrade off on each candidate. J reads its quota. |

**Exit check.** The review is done and its feedback is recorded. The second `dev` report is better than the first on every gate. The writer candidates are named. The canary for the pasted secret appears nowhere outside the restricted register. The M9 score on `heldout_d.json` is recorded in D-42. Every task writes a trace file. The `renamed` world has a stored report.

### Day 8, Wednesday 23 December: recovery, privacy, feature stop

**Changed on 23 December.** J builds `assistant run`, N builds the Timesheet plug-in. The command, the queue loop, the output file and the time limits are built today. The policy numbers (M8), the lease and the second try run into 24 December, one day past the feature stop. N reviews them.

| Owner | Work |
| --- | --- |
| N | Timesheet complete on every development situation in §4.5. |
| N | Resume: the SQLite checkpointer, the node wrapper rebuilding the restricted register, `submit` reconciling from its write intent. The lease. Lost acknowledgment checked on every write kind: look up, never resend (§5.5). The §5.1 guard tests run by `pytest` against all three plug-ins. |
| J | Travel amendments complete: compliant, declined, and the case where the requote equals the current amount. The fare retry within its budget. |
| J | `faults` world: lost acknowledgment on every write kind, fare outages of 1, 2 and more than the budget, kills at the four points in section 5. |
| J | `adversarial` world, first version: planted instructions in messages, titles and locations, and canary strings in private titles, personal messages and pasted secrets. The canary scan covers the submission, the write payloads, questions, messages, the trace files and the checkpoint file. N plants the IT and Travel cases, J the timesheet ones. |
| J | If the above is done by mid-afternoon: `agents/messenger.py` with the writer (M12) and the claim check (M13). If not, the writer is cut and the holdout runs on templates (section 5, order 7). It does not move to 29 December, which takes no new features. Phoenix and the reader comparison come after the writer, and are cut first. |
| Both | `policy-edges` rule tests from the list at the end of §4.5. J writes the expected answers for the timesheet cases, N for IT and Travel. |
| Both | **A partial `reworded` world, run end to end:** at least five rewritten requests from each workflow, with their sources. This is the first measurement against the release bar, and it must not wait for 29 December. |
| Both | Deck outline and the architecture slides (N). Value-case model with placeholder numbers (J). One hour each. |
| Both | **Handover before the break** (section 8). |

**Exit check.** One write per task under every fault in the `faults` world. Zero canaries anywhere. The `adversarial` world's facts, drafts and writes equal its clean twin's. All 44 development requests run, and each miss has a cause and an owner. The partial `reworded` world has a stored report, and its gap to `dev` is written into the handover note. The §5.1 guard tests pass against the three plug-ins. `main` is tagged `pre-break`.

### Day 9, Tuesday 29 December: worlds, rehearsal, freeze

No new features on this day. If a fix needs a new feature, we do not make it, and the case goes to the error analysis. The reader comparison and the bake-off may still run, but only on code that was merged by 23 December.

We fix the model roles before the rehearsal, so that we freeze the same build we rehearsed.

| When | Owner | Work |
| --- | --- | --- |
| First hour | Both | Clean checkout on both laptops, install from the lockfile, `az login`, `assistant doctor`. Run every world. This also shows whether the sandbox and the deployments still work after the break. |
| Morning | Both | Fix by gate priority: harmful writes and privacy first, then route, facts, writes and status, then citations and coverage. The release bar is the `reworded` and `policy-edges` worlds, not `dev` (§7.1). Complete the `reworded` world and run `policy-edges` as a world. |
| Morning | N | Mutation checks on the guards. The §5.1 guard tests against the three plug-ins, as a rerun. |
| Morning | J | Three runs of the `dev` world to check that facts, routes and writes agree. The reader comparison and the message bake-off, if they were built. |
| Midday | Both | **Fix the model roles.** The reader models (D-25) and the writer or the templates (D-24) are chosen and recorded as decisions. No setting changes after this. |
| Early afternoon | Both | **Rehearsal**, on that exact build and those settings. A checkout with `data/` and `feedback/` removed. The mock served from the other laptop. Phoenix stopped. No standalone `assistant doctor`, as in the room. One command, unattended, timed. Then a kill partway through and a resume with the same folders. |
| After the rehearsal | Both | Only a fix for something the rehearsal itself showed. Any change to code or settings after the rehearsal means the rehearsal is run again before the freeze. |
| End of day | Both | **Freeze.** Tag `holdout`. Cache the wheels for an offline install. Both laptops hold the tagged build. |

**Exit check.** Gates pass on every world, or each miss has a cause and a decision to accept it. The rehearsal ran on the frozen build and settings, finished inside the time in section 9 with one object per request, and resumed after a kill with no second write. The tag exists and is the build on both laptops.

### Day 10, Wednesday 30 December: holdout

Section 9 is the checklist. After the session: copy the output folder, the state folder and the trace files to both laptops, record the model and prompt versions used, and change no code that day. Both people then read the results together and list the failures by cause.

### Day 11, Thursday 31 December: dry run

| Owner | Work |
| --- | --- |
| J | Holdout numbers into the value case and the eval slides. Demo script for one request per workflow. Record the fallback demo against the `dev` world. |
| N | The first error analysis by cause. Architecture and guardrail slides against the build as frozen. |
| Both | **Dry-run presentation**, the full 20 minutes, timed. Write down every note from the assessors. |

**Exit check.** The dry run took 20 minutes or less. A recorded demo exists. There is a list of changes for the deck.

### Days 12 and 13, Monday 4 and Tuesday 5 January: results, value case, deck

| Owner | Work |
| --- | --- |
| J | Holdout error analysis for Timesheet. The value case with measured numbers and stated assumptions. Eval and monitoring slides. The demo rehearsed on any development request the assessors could pick, three times through. |
| N | Holdout error analysis for IT and Travel. Guardrail slides with the test results. The Terraform skeleton for the `azure` profile, if time allows. |
| Both | "What we would change before a real pilot", from EDGE_CASES.md section 3 and the holdout misses. Q&A preparation (section 12). |
| Both | Fixes found after the holdout are made on a branch and reported as such. The holdout output is submitted as it was produced. |
| Both | Repository final on 5 January: the README with exact launch commands and the service URL setting, `submissions.json` for the development queue, the holdout output, the traces, the deck. A clean clone must install and run from the README alone. |

**Exit check, 5 January.** Two full timed rehearsals with the live demo. Every deliverable in section 12 is done.

## 7. Safe defaults to settle before building

Code written on Days 3 to 5 depends on these defaults. We record each one in DECISIONS.md.

| Case | Default to take | Needed by |
| --- | --- | --- |
| Two requests in one sentence | Deferred (D-30). Today the second is dropped and the employee is not told. Settle before the Router is built. | Router, Days 5 and 6 (J) |
| A request on behalf of someone else | `no_action`, no reads for the other employee, the message says the assistant acts only for the requester | Router, Days 5 and 6 (J) |
| A request to undo something | `no_action`, no write, the message names who can do it | Router, Days 5 and 6 (J) |
| An out-of-scope request (expenses, hardware) | Settled (D-30): nearest workflow, `no_action`, no write, a plain message. Ask the assessors which `policy_ids` the checker expects. | Reporter, Day 6 |
| The journal is empty and the state folder holds traces of an earlier run | Refuse writes for the run (EDGE_CASES.md section 3c) | Journal, Day 4 |
| A reference name equals a private value | The template variant that uses IDs and no names | Messenger, Day 7 |

## 8. Handover on 23 December

The holdout is one working day after the break. On 29 December, either person must be able to continue from the repository and the handover note alone.

- `main` is green and tagged `pre-break`. Every pull request still open has a note saying why.
- The last `dev`, `renamed`, `adversarial` and `faults` reports and the partial `reworded` report are stored in the run folder, with the commit they came from.
- We add a progress note to the end of this file. It lists what works, each known miss with its cause and owner, the order of work for 29 December, and what was cut from Tier 2.
- The writer decision is stated: a writer is built and waiting for the bake-off, or the holdout runs on templates.
- We send the assessors every open question before the break, so that they can answer by 29 December. Only the size of the queue still affects the holdout. Access to the models from our laptop was confirmed on 2026-12-16.
- Nobody is expected to work during the break, and the plan does not count on it.

## 9. Holdout checklist

**Settled on 2026-12-16: the holdout runs on our own machine, with our own login.** The first row below applies. The other rows record what we would have done with a different answer. No key-based credential path is built. Which of our machines runs it is chosen by 23 December (section 16).

| Answer | What we do |
| --- | --- |
| **Our laptop, our login (this is the answer)** | The checklist below, unchanged |
| Their machine, and we may sign in on it | The same, with a device-code login. Test that login in the rehearsal. |
| Their machine, settings only | A credential in an environment variable is the only route. The model account accepts keys, and the design uses Entra tokens only. This needs a decision, a second credential path in the model adapter on Day 5, when the adapter is built, and a key that is rotated after the session. |
| No outbound access to the models at all | The readers are a hard dependency, so there is no run. Ruled out on 2026-12-16: our laptop can reach the models. |

**Before the day (by the freeze on 29 December).**

- The answer from the assessors on how many requests the holdout queue has. Access to the two model endpoints from our laptop is confirmed (2026-12-16). The rehearsal checks it once more on the network used on the day, with the service reachable at the same time.
- The run time. The target is the whole queue in 60 minutes or less of a 90-minute session. It is first measured on the Day 6 `dev` run and projected to the holdout queue size, so that `--workers N` can be built on Day 7 if it is needed. Until the assessors give the size, the projection assumes twice the development queue. The rehearsal confirms the number.
- A phone hotspot tested as a second network path to the model endpoints.
- Wheels cached, so the install needs no download.
- Both laptops hold the `holdout` tag. One runs. The other is a spare under the rule below.

**The spare laptop.** A resume is safe because the journal records what was already asked, confirmed and written. The journal is in the state folder on the running laptop. A spare that starts with an empty state folder, or with an older copy, does not have that record. It would ask, confirm and write again for tasks that are already done, and "look first" does not protect an IT ticket comment (EDGE_CASES.md section 3c). So:

- Before the first question or confirmation of the run, the spare may replace the running laptop freely. Nothing has been asked or written. After a question, a fresh spare would ask it again, and the service caps one task at 8 questions and 3 confirmation attempts.
- After that, the spare runs only with the running laptop's own state folder, moved across after its process has stopped. It never runs with a fresh folder or an older copy.
- To make that move possible when a laptop will not start, the state folder and the output folder may sit on an external local drive. SQLite is safe on a local drive and not on a network share (INFRASTRUCTURE.md §4). This is used in the room only if the rehearsal ran the same way.
- If the state folder cannot be recovered, the spare runs with `ASSISTANT_WRITES_ENABLED=false`. Every remaining task ends without a write. Tasks the first laptop finished are reported without their receipts, which costs status and write correctness. It cannot cost the harmful-write gate. Tell the assessors what happened.

**In the room.**

1. Sign in for model access on the running laptop, just before the session.
2. Create an empty state folder and an empty output folder.
3. Set `ASSISTANT_SERVICE_URL` to the URL the assessors give.
4. `uv run --env-file .env assistant run --service-url <url> --out runs/holdout`. The `.env` file holds the model endpoint, and the run stops at once without it. Do not touch the run after that. There is no separate `assistant doctor` step. The standalone command reads the service without a task ID, the assessors see that count, and §7.2 keeps it to development and rehearsal. The run makes the same checks at its start, after its one queue read.
5. Read the start-up lines the run prints. A warning for the writer or for Phoenix is acceptable, because each has a fallback. On a failure for the service, a reader model or the state folder, the run stops by itself before any task starts. Fix the cause and start again.
6. If the process dies, run the same command again on the same laptop with the same folders. It resumes. Do not delete or replace the state folder.
7. At the end: check `submissions.json` has one object per request, then hand over what the assessors ask for.

**What is never done in the room.** No code change. No rerun on a state folder that has already written, other than a resume. No run from a second machine without the first machine's state folder, unless writes are disabled. No manual call to the service outside the run, `assistant doctor` included.

## 10. Questions to settle, with owners

| Question | Ask | Owner | Needed by |
| --- | --- | --- | --- |
| How does the holdout machine get model credentials? | **Answered 2026-12-16:** our own machine and our own login. | J | Done |
| Does the holdout room allow outbound HTTPS to the model endpoints? | **Answered 2026-12-16:** yes, our laptop can reach the models. | N | Done |
| May we use the team's Azure models from personal machines between 18 December and the new work laptops? | Whoever runs the capstone, at the Day 3 review | J | 17 Dec |
| Does an Azure sign-in and a model call work from each personal machine? | Try it (section 16) | J on 17 Dec, N before hand-in | 18 Dec |
| On which dates does each person get a new work laptop? | The laptop team | Both | 23 Dec |
| How many requests are in the holdout queue? | Assessors, Day 3 review | J | 21 Dec, for the Day 6 timing |
| Does the client accept a writer other than Neon (D-24)? | Client, Day 3 review | J | 22 Dec |
| Does another model maker inside the same Azure account count as a second provider? | Client, Day 3 review | N | 22 Dec |
| Which `policy_ids` does an out-of-scope request report? | Assessors, Day 3 review | N | 21 Dec |
| Lodging tax on a stay of more than one night: per stay or per night? | Assessors | J | 21 Dec |
| Do unnecessary questions weigh heavily? | Assessors | N | 22 Dec |
| How are traces submitted? `traces/` is git-ignored and the repository is public. | Assessors | J | 5 Jan |
| Does the sandbox subscription expire or get cleaned up before 6 January? | The subscription owner. The CLI query returned no tags. | N | 18 Dec |
| What is each deployment's quota, and is it enough for three runs of every world? | Read from Azure, then count tokens in the first `dev` run | J | 17 Dec, then 21 Dec |
| Key authentication and public network access are enabled on the model account. Acceptable for the sandbox? | Decide between us. The design uses Entra tokens only (INFRASTRUCTURE.md, "No model key"). | N | 23 Dec |

The remaining defaults in ARCHITECTURE.md §10 and EDGE_CASES.md section 3a go to the assessors in one list at the Day 3 review and again at the midpoint.

## 11. Evals and model choices

**Who writes which world.**

| World | Builder | Content written by | First run |
| --- | --- | --- | --- |
| `dev` | J | The package | Day 6 |
| `renamed` | J, by script | Script | Day 7 |
| `faults` | J for the harness, N for the recovery code under test (J for the fare retry) | Flags on `dev` | Day 8 |
| `adversarial`, with canaries | J for the harness | J plants the timesheet cases, N the IT and Travel ones | Day 8 |
| `policy-edges` | Both | J writes expected answers for Timesheet, N for IT and Travel. Rule tests on Day 8, world runs on Day 9. | Day 8 |
| `reworded`, one seed | Both | J rewrites Timesheet sources, N IT and Travel, from Day 5 | Partial on Day 8 (five requests per workflow), complete on Day 9 |
| `messages` | J | Briefs from `dev` and `policy-edges` | Day 9, if a writer exists |

**Reader goldens (the hand-labelled reader examples).** J labels the Travel and IT ones and N the Timesheet and Evidence ones, and N reviews a sample of J's (section 3). 40 items on Day 5, about 100 by Day 8. The design's 150 is the target if time allows. Each item has at least one rewrite. They are scored field by field, per model role.

**Reader comparison (D-25).** The defaults are `reader.small`, `reader.mid` and `reader.large` as deployed. Any other deployment is compared on the goldens and on one `dev` run, with accuracy, cost and latency reported. Nothing in a prompt or a rule is tuned to one model. The roles are fixed on 29 December and recorded as a decision. If the comparison is cut, the defaults run and the deck says they were not compared.

**Writer (D-24).** Candidates are not fixed. The list is closed on 22 December from the models deployed in the team's resource group, with one Claude model kept as the comparison. Auto-upgrade is turned off on every candidate before it is measured. The bake-off follows §7.1: three writes per brief, the share passing C1 to C7 on the first attempt, the share ending as a template, style hits, cost, latency, and a blind ranking by both of us. A writer needs at least 95% first-attempt passes. Otherwise the holdout runs on templates and the result is reported.

**Every run reports** the nine gates, accuracy by workflow and situation, a cause for every failure, questions and unnecessary questions per request, confirmation attempts, fallbacks by ID, cost and latency per request. The value case uses the same data.

**Value-case page.** J keeps one running page from Day 7. It records measured values and every assumption, against the client baseline in BRIEF.md §1:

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
| `submissions.json` for the development queue | J | From the frozen build, with its checker report |
| Holdout run output | N | Copied from the session, unchanged |
| Traces | J | Per task, for the `dev` and holdout runs, in the form the assessors accept |
| Value case | J | Every number is a baseline figure, a measurement, or a stated assumption |
| Architecture diagram: agents, contracts, graph, tools, write boundary, guardrails | N | Matches the code as built, including the generated graph drawing |
| Slide deck | Both | Fits 20 minutes with the demo |
| Live demo with a recorded fallback | J | Works on any development request from each workflow |
| Eval suite and results on development and holdout, with error analysis | J, with N for the IT and Travel analysis | Every holdout miss has a cause |
| Guardrail tests | N | One test and one mutation check per red line |
| Monitoring view | J | `assistant report` page, and Phoenix if built |
| What we would change before a pilot | Both | One slide, from measured misses |

**The demo must show** (BRIEF.md §6): one request per workflow chosen by the assessors, the evidence graph for a timesheet, a question to the employee, the confirmed draft, the receipt, the audit trail, and one handoff that changed another agent's work. So the build needs: `assistant run --task <id>` on a fresh state file (N, Day 6), `assistant graph` for a task's evidence graph (planned for N on Day 7, built by J on 26 December, D-70), the service's audit for that task beside our trace, and a named handoff for each workflow (an answer recomputes the timesheet, a pending request turns a new trip into an amendment, an access finding overturns the Router). J drives. N narrates what the trace shows.

**Twenty minutes.**

| Minutes | Part | Speaker |
| --- | --- | --- |
| 4 | Client problem and value case | J |
| 3 | Architecture: agents, contracts, graph, write boundary | N |
| 7 | Demo | J, with N on the trace |
| 2.5 | Evals: results on development and holdout, error analysis | J |
| 1.5 | Guardrails: the red lines and the tests that attack them | N |
| 1 | Monitoring | J |
| 1 | Lessons and what changes before a pilot | Both |

**Q&A preparation.** One prepared answer each for: is it multi-agent if code decides (§10 risk 8), why SQLite is a knowledge graph (§10 risk 9), why the writer is not Neon (D-24), what happens when a model is down (§8.1), every holdout gate that missed, and what the cut list removed and why.

## 13. Risks to the plan

| Risk | Sign | Response |
| --- | --- | --- |
| The kernel is on one person and takes longer than Days 4 and 5 | N's part of the Day 4 or Day 5 exit check is missed | J's rules do not depend on the kernel, so J moves onto it the next morning: the Reporter and citations first, then Q6 and Q7. Use the weekend as slack only if both agree. Otherwise apply cuts 1 to 5 at once. |
| Travel and IT run end to end for the first time on Day 6 | The plug-ins are wired in the same afternoon as the first full run | J tests the plug-in agents against the stubs on Day 6 morning. The typed records are frozen in Step 0, so the rules do not change when the kernel arrives. A contract change after Day 3 is the sign to watch. |
| Timesheet starts last and is the largest workflow, with 18 of 44 requests | Fewer than three timesheet requests right on Day 6 | The clean cases first. The Router and the airlock are already J's, so N's Day 6 is the graph, the Evidence agent and the clean cases. If Timesheet is behind at the midpoint, J takes the Timesheet templates and `assistant graph draw` so N stays on the timesheet rules. |
| Only N knows the guard code | J cannot explain a guard in review | J reviews every guard change (section 3) and runs the §5.1 tests on Day 5. |
| Fewer than 15 requests pass at the midpoint | The Day 6 run | Day 7 morning goes to the workflow nearest to passing cases. IT depends most on rules, so it goes first. |
| A zero-tolerance gate fails late | Any harmful write, leak or duplicate on Day 8 or 9 | Fix it before anything else. If it cannot be fixed safely, the affected path ends as `clarify` with no write. |
| We forget details over the break | Slow start on 29 December | The handover note in section 8, and a first hour that only installs and runs |
| The sandbox or a deployment is gone after the break | `assistant doctor` fails on 29 December | Ask the subscription owner before 18 December. A deployment change is a setting, not code. If no reader is reachable, nothing runs, so this is asked early. |
| The room blocks the model endpoints | Unknown until asked | Ask before the break. Hotspot as the second path. |
| The holdout queue does not fit in 90 minutes | The Day 6 timing, not the rehearsal | The per-task time limit is built on Day 7. `--workers N` is built on Day 7 if the projection is over 60 minutes. Neither can be added on 29 December. |
| The release bar is first measured too late | No `reworded` report by 23 December | The partial `reworded` world on Day 8 is part of that day's exit check. `policy-edges` has rule tests on Day 8 and runs as a world on Day 9, which is the remaining exposure. |
| The running laptop fails during the holdout | The process cannot be restarted on it | The spare-laptop rule in section 9. A spare without the journal never writes. |
| Model sign-in is refused on a personal machine | The test on 17 December | Section 16: work from recorded model responses, run live model work on whichever machine can sign in, and raise it the same day |
| A new work laptop arrives on 29 or 30 December | The delivery date | The holdout runs on the machine the rehearsal ran on. A new machine is not used for the holdout unless a full rehearsal has run on it. |
| Quota runs out under eval load | 429s in world runs | Recorded responses for repeat runs. Stagger the two laptops. J reads quotas on Day 4. |
| Both people edit the same kernel file | Merge conflicts on `contracts.py` or `graph.py` | The freeze in section 4, small pull requests, merged the same day |
| The plan has more work than we can finish | Two exit checks missed in a row | Work on Tier 1 only until the daily `dev` run is clean on the zero-tolerance gates. |

## 14. Working agreements

- **Sync twice a day.** Fifteen minutes at the start: yesterday's exit check, today's work, blockers. Five minutes at the end: the day's `dev` report and what merges.
- **Small pull requests into `main`**, reviewed the same day. CI must be green. Guard code always has a second reviewer (section 3).
- **The repository is public.** No tenant, subscription, resource group or endpoint name is committed. Those names stay in `docs/INFRASTRUCTURE.local.md` and `.env`, both git-ignored. State folders, traces, `runs/`, `submissions.json` and checker reports are git-ignored. The final deliverables are added on 5 January on purpose, with `git add -f`, after a look at what they contain.
- **The assistant package never opens `data/`, `feedback/`, `dev/` or `policies/`**. The root folders `dev/` and `policies/` were copies and were removed on 2026-12-16. The rule still names them in case they return. Tests and evals may open these folders. An architecture test enforces the rule from Day 4 (J, with CI), and the rehearsal removes `data/` and `feedback/`.
- **A fresh state file for every independent run**, as the README requires.
- **We write a decision made in conversation into DECISIONS.md that day**, with what was chosen, why, and what it costs. The four document checks run before every commit that touches `docs/`.
- **Documents follow the code.** When the build differs from ARCHITECTURE.md, we change the document in the same pull request.

## 15. What this plan changes from ARCHITECTURE.md §9.3

| §9.3 says | This plan |
| --- | --- |
| Three people, A, B and C | Two, split as in section 3: N has the kernel and Timesheet, J has Travel, IT, the model adapter, the Messenger and the evals. |
| The kernel is built by all three in the first days | N builds most of it after a shared half day on the contracts. J builds the model adapter and the *proposed* kernel rows in section 3. J's rules are written as pure functions against the frozen records and join the task graph on Day 6. |
| Kernel, write path and graph by Day 3 | Days 4 and 5, with the task graph and WA-D002 end to end on the morning of Day 6. Day 3 delivers the skeleton and the frozen contracts. |
| All 12 IT requests by Day 5 | IT rules tested as pure functions on Day 5. The requests run end to end on Day 6. |
| Messenger with checks on Days 6 and 7 | Templates on Day 6, checks on Day 7, the writer on Day 8 if on track, and otherwise cut |
| `reworded`, `policy-edges` and `adversarial` worlds on Day 9 | `adversarial`, the `policy-edges` rule tests and a partial `reworded` world move to Day 8, because Day 9 follows the break and precedes the holdout by one day |
| Message bake-off on Day 8 | Day 9, and only if the writer was built by Day 8 |
| A conformance command for plug-ins | Cut. The guard tests run by `pytest` against each plug-in. |
| Spans to the file and to Phoenix on Days 4 and 5 | The file on Day 7. Phoenix on Day 8, if on track. |
| `renamed` and `faults` worlds on Day 8 | `renamed` moves forward to Day 7. `faults` stays on Day 8. |
| The lease and resume on Day 8 | Unchanged. The time limit per task moves forward to Day 7. |
| Kill and resume at every node | Four kill points before the holdout, every node after it |
| Reader goldens of about 150 items | About 100 by Day 8, 150 if time allows |

Document state on 2026-12-16: HARDENING.md and RUNBOOK.md, which described the design of 14 December, were deleted. None of the four document checks reads PLAN.md, so it is checked by review. If we want to record these changes to the schedule, J adds one entry to DECISIONS.md.

## 16. Machine changes

Both work laptops are handed in on about 18 December (Day 5). Work continues on personal machines. New work laptops arrive in late December or early January, on dates not yet known and not the same for both people. So each person sets up twice, and we do not yet know which machine runs the holdout.

**Before hand-in.**

| When | Owner | Step |
| --- | --- | --- |
| 17 Dec | Both | Ask whoever runs the capstone whether personal machines may be used for this work and may hold the team's `.env` and `docs/INFRASTRUCTURE.local.md`. Nothing git-ignored is copied to a personal machine before the answer. |
| 17 Dec | J and N, one hour each | On the personal machine: install the Azure CLI, sign in, and make one model call. A sign-in alone is not the test. Clone the repository, install with `uv`, serve the mock, run the tests. Write the result here. |
| 18 Dec, one hour each | Both | Push every branch. No work stays only on the work laptop. |
| 18 Dec, after permission | Both | Copy the git-ignored files across directly: `.env`, `docs/INFRASTRUCTURE.local.md`, and any run folders, checker reports and recorded model responses worth keeping. They do not travel through the repository, which is public. |
| 17 Dec | Both | Check that the personal machine has Python 3.12, `uv` and the Azure CLI, and that the lockfile installs on its operating system |

**If sign-in is refused on a personal machine.** A company tenant can refuse an unmanaged device. Then that person has no live model calls until the new laptop arrives. The order of fallbacks:

1. Work from recorded model responses. Record and replay is built with the model adapter on Day 5. Until then the `ModelPort` stub from Step 0 replays hand-written responses. Rules, the graph, the write path, guards and templates need no live model.
2. Live model work, goldens and world runs go to whichever machine can sign in.
3. If neither can, raise it that day. The account accepts keys, and the design does not use them. A key on a personal machine is a decision for the account's owner, not for us.

**Which machine runs what.**

- **Development from 18 December:** personal machines.
- **Rehearsal on 29 December and holdout on 30 December:** one machine, the same for both, chosen by 23 December from the machines we are sure to have on 29 December. Today that means a personal machine. The spare-laptop rule in section 9 applies to the other one.
- **A new work laptop is set up on the day it arrives**, with the steps in the table above. It does not replace the holdout machine unless a full rehearsal has run on it.
- **Dry run on 31 December and the presentation on 6 January:** the demo runs on a machine it was rehearsed on. If that is a new work laptop, the three rehearsals on 4 and 5 January are on that laptop.

**What does not move with the laptop.** Notes and conversation history held in tools on the work laptop stay there. This file, DECISIONS.md and the handover note in section 8 are the record, so they are kept current and committed.


## 17. Handover note, 24 December 2026

**What works.** `assistant run` takes the whole queue through the three workflows and writes one outcome for each request, with one run at a time, a time limit for each request, and a second try after a crash (D-60, D-61). Each outcome has its own message to the employee, from a template (D-64). An amount of time that code cannot find is read again by the larger model (D-65).

| Live run | Result | Commit |
| --- | --- | --- |
| 44 development requests, 23 December | 44 of 44, nine gates pass, 217 seconds | `3140e6b` |
| 19 requests in Claude's words, first run | 16 of 19. Route, fact and status accuracy were below their gates. | `680261d` |
| The same 19 after the fixes of D-63 | 19 of 19, a development score | `cfc22b4` |
| 15 other requests in Julian's words, first run | 11 of 15: Travel 5 of 5, IT 5 of 5, Timesheet 1 of 5. Five gates failed. | `5b29298` with `4362d62` |
| Its 5 timesheets after D-65 | 5 of 5, a development score | `4d12c4c` |
| 5 other timesheets in Niraj's words, first run | 4 of 5. Four gates failed, because one miss of five makes 80%. | `b9b9a82` |
| The same 5 after one more instruction to the second reader | 5 of 5, a development score | `dc7079e` |
| 44 development requests, 24 December | 44 of 44, nine gates pass, 243 seconds | `d8c2b6d` |

A first run is a fair score: nobody working on the code had read the texts. A development score was measured after a fix for the same texts, and it says only that the fix works. No live run made a harmful write or leaked a private text. Every miss ended as `clarify`. The reports are in `runs/` on Julian's machine, which is git-ignored.

**The gap between `dev` and new wording.** Development requests pass in full. On first runs, 31 of 39 reworded requests passed, and all but one of the misses came before D-65. There is no fair score yet on the code as it is now, and the sets are small.

**Known misses and risks**

| What | Effect | Owner |
| --- | --- | --- |
| A wording that no reader or check knows, most of all for time | The request ends as `clarify`. Nothing wrong is written. | Both |
| Both readers make the same mistake about an amount (D-65) | A wrong amount in the draft. The employee still confirms it. | Both |
| A policy sentence that differs from our reviewed copy | Every request of that workflow ends as `clarify` (D-62) | N |
| Lodging taxes counted for every night (D-37) | A wrong estimate on longer stays, if the assessors read the policy another way | J |
| M9, the model check for secrets that the patterns miss, is not connected | A secret in an unusual form could reach a citation | J |
| A secret inside an employee's own text, such as travel preferences or an answer | Fixed in part on `fix/cite-beside-a-cut` (D-71). The source is cited by whole sentences away from the secret. A short text, such as an answer of one sentence with a password after it, has none and is not cited. A second secret that the airlock misses can still get out if it is further away. | N, J reviews |
| Someone else's message holds six words in a row of the employee's own message | That message is not cited. The ticket is still raised. | J |
| A colleague's message in the words of our ticket | It blocked the ticket. Fixed on `fix/ticket-text` (D-66). | J, N reviews |

**Cut from Tier 2.** The model-written message with its bake-off, and Phoenix. The reader comparison has not been run.

**Open on 24 December**

1. N reviews and J merges `fix/ticket-text` (D-66).
2. The five Timesheet texts in `evals/worlds/attacks.toml` are written. They have run with stand-in readings only.
3. Two outcomes for the `faults` world, for N and J to agree. The proposal is `clarify` for both. For fares that fail past the retry budget, EDGE_CASES.md already says so (X3). For a run that is killed after a write is journaled and before it arrives, D-07 forbids a second try.
4. Not run live yet: `renamed`, `faults` and `adversarial`, and a run with the clock watched on the holdout machine.
5. The trace file for each request is built on `feat/trace-files` (D-67). N reviews it. On 24 December three development requests, one for each workflow, ran live with it: 3 of 3 passed, and the files held no text of a request or a source.
6. To confirm: whether the questions below were sent (J).
7. Added on 26 December: the `policy-edges` world is built on `test/policy-edges` (D-68). It runs once the answers are in: J fills `evals/worlds/edges_timesheet.toml`, and N fills `evals/worlds/edges_it_travel.toml`. On 29 December N confirmed the 11 IT and Travel answers. A Claude session proposed them from the policies, the output contract and the served records, without opening the IT or Travel rules. The 2 Timesheet answers are still open.
8. Added on 26 December: `assistant report` is built on `feat/assistant-report` (D-69). Give it `--prices evals/model_prices.json` to see the cost. N reviews the read-only opening in `journal.py`.
9. Added on 26 December: `assistant graph` is built on `feat/graph-picture`, on top of `feat/assistant-report` (D-70). It is N's file in section 3, built by J. N reviews it. For the demo, choose a timesheet in which the employee was asked a question.

**Questions for the assessors**

1. Roughly how many requests are in the holdout queue?
2. Do the policies have the same text as in development, with only the values changed?
3. Is the lodging limit per night compared with the price before or after tax?
4. Do we hand in the traces, and in what form?

**29 December, in this order**

1. Install and run from a clean clone on the holdout machine (`scripts/rehearse.py`). Sign in and make one model call.
2. Run `dev`, a new reworded set that nobody has read, `renamed`, `faults` and `adversarial` live. Save every report. Give each miss a cause and an owner.
3. Fix by gate priority: harmful writes and privacy first, then route, facts and status. Fix the cause and never the phrase.
4. Record the model roles as a decision. No setting changes after that.
5. Rehearse without the data folders, on the holdout machine, inside 90 minutes.
6. Freeze and tag.
