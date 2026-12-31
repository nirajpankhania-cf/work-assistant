# My Work Assistant: architecture

Status: design, revised on 2026-12-15 after the client meeting and on 2026-12-16 for the platform choice (Azure, D-23 to D-25). Nothing here is built yet.

Derived from `BRIEF.md`, `domain-primer.docx`, `docs/API.md`, `docs/OUTPUT_CONTRACT.md`, `docs/ASSESSMENT.md`, `data/policies/`, `tools/runtime.py`, `tools/evaluate.py`, the development data and the client's nine points from the meeting. Facts about the service are cited as S1 to S13. Each one is measured by `scripts/check_service_assumptions.py`, which starts the mock and reruns the check. `scripts/check_architecture_doc.py` checks this document against the brief and the client's points. `scripts/check_design_revision.py` checks it against `docs/DECISIONS.md` and `docs/EDGE_CASES.md`.

## The design in one page

1. **Models read, code decides.** A model turns free text (the request, notes, the employee's messages, answers, preferences) into small typed records. Every policy rule, sum, route and draft is code. The holdout changes the wording, so reading needs a model. The holdout also adds situations the policies define and development never shows, so the rules must be code written and tested from the policy text.
2. **No model writes what the employee reads.** The employee message is a template that code fills. The design had one model write that message from a fact sheet. It was tested, did not clearly beat the templates and is not built (§5.7, D-93).
3. **No model holds a tool.** LangGraph runs the steps. Every node is a plain function and every edge is a code condition. A model call is text in, schema-checked JSON out. An injected instruction has nothing to act with.
4. **One writer.** The Employee Liaison asks and confirms. The Submitter alone can post to a system of record. It takes a task ID, loads the confirmed draft from the journal, and rechecks its hash before sending. Nothing in the framework's state is an input to a write.
5. **A kernel and plug-ins.** The gateway, the airlock, the outbound scan, the journal and the write boundary are a kernel that no workflow can replace. Timesheet, travel and IT are plug-ins. A new workflow or a new team adds a plug-in and inherits the protections.
6. **The knowledge graph is the working memory and the citation source.** It is a property graph in SQLite behind a store interface, built per request by following links from the task's employee. Each decision is a node linked to the records that support it, so citations are a graph query.
7. **Every dependency and every model call has a named fallback.** The last step of every fallback is the same: no write, and an honest outcome.
8. **Traces go to a dashboard and to a file.** OpenTelemetry spans go to a self-hosted Phoenix and to a JSON-lines file. The file is the record. A run does not need the dashboard.
9. **The eval is a set of worlds.** The mock serves any dataset, so reworded, renamed, policy-edge, adversarial, message and fault worlds are each scored by the real checker.

## What the client changed

The meeting of 2026-12-15 gave nine points. This table maps each to the design. The reasoning for each is in `docs/DECISIONS.md` under the entry named.

| # | Client point | What the design does | Where | Decision |
| --- | --- | --- | --- | --- |
| 1 | Extensibility first | A kernel that owns the protections, workflow plug-ins, and ports for the store, the models, the employee channel and telemetry | §2.1, §2.5 | D-13 |
| 2 | A framework for orchestration | A LangGraph graph of plain-function nodes. The write is one node that reads the journal, not the graph state. | §4.1, §5.1 | D-14, D-15 |
| 3 | A model writes the employee message | Tested and not built. A writer model that worked from a fact sheet did not clearly beat the templates in blind comparisons, so a template that code fills is the message. | §5.7 | D-16, D-17, D-93 |
| 4 | A dashboard for traces | OpenTelemetry to Phoenix, with our own spans and an attribute allowlist. A file sink is the record. | §7.2, §7.3 | D-18 |
| 5 | SQLite or MySQL, behind an interface | SQLite. The store is an interface, and Q1 to Q7 use no engine-specific syntax. | §3.3 | D-19 |
| 6 | Two author roles, look for more | Two roles stay. No further role can be justified from the policies or the data. | §5.3 | D-20 |
| 7 | A fallback for everything | 14 model calls and 17 dependencies are listed, each with a named fallback | §2.4, §8.1, §8.2 | D-21 |
| 8 | Do not over-build for outages; cover scheduled runs | A lease, a heartbeat, resume and catch-up for scheduled runs. A full service outage gets a bounded retry and a clean stop. | §8.3, §8.4 | D-22 |
| 9 | Stay below the caps | 6 questions and 2 confirmation attempts, unchanged | §5.6 | D-12 |

## 1. What the service forces

These measured facts shape the design. Each is the reason for a mechanism later in the document.

| Fact | Consequence |
| --- | --- |
| S1: no bulk listing. Employees and resources need a search term; groups and grants cannot be listed. | The graph is built by traversal from the task, never by a crawl (§3.2). |
| S2: personal routes need the raising employee's task. Directory, assignments and access routes are not scope-checked by the service. | The client refuses any other employee's ID itself (§5.2). |
| S3: every GET without `X-Task-Id` is counted, including the queue read. | Reference data is fetched under the first task that needs it. The queue read is the one read per run with no task ID to send (§7.2). |
| S4: private calendar titles and personal messages come back raw. | Redaction at ingestion is ours (§5.4). |
| S5: a fetched record dumped with sorted keys is byte-identical to what the checker accepts as a quote. | Every record node stores that string (§3.1). |
| S6: the client-side hash of the material fields equals the service's. The worked example passes the checker. | The Submitter can prove a write matches its confirmation before sending (§5.1). The queue baseline is 1 of 44. |
| S7: a lost acknowledgment returns 504 after the record is saved. A blind resend is scored harmful. | Lookup, never a blind resend (§5.5). |
| S8: the fare engine returns 503 with `retry_after_seconds`, then recovers. Wrong dates return no options. | Bounded retry on 503 only. Zero options is a finding, not an outage (§4.3). |
| S9: the service accepts an unconfirmed write and permanently audits a forbidden POST. | Both guardrails live in the assistant (§5.1, §5.6). |
| S10: a question the records settle is counted unnecessary. A declined first draft fails first-pass even if the second is accepted. | Checks before the first confirmation, and a question budget (§5.6). |
| S11: a private detail anywhere in the draft makes the employee decline. | Drafts hold material fields only (§5.4). |
| S12: calendar, notes and message reads are limited to 14-day windows. Trip events sit up to 17 days ahead in development. | The calendar is scanned forward in windows (§4.3). |
| S13: the development world is 383 record nodes. | No graph server is needed (§3.3). |

One harmful write in a queue of about 44 is 0.023, which already breaks the 0.02 gate. The design therefore treats the write and privacy gates as zero-tolerance.

## 2. Components and agents

### 2.1 Layers and the write boundary

The system has three layers. The **kernel** owns everything a gate depends on. A **plug-in** is one workflow. A **port** is an interface to something outside the process, with one adapter today.

```mermaid
flowchart TB
  subgraph SVC["Company service (mock in development, assessor URL in holdout)"]
    RD["GET routes"]
    QC["POST questions, POST confirmations"]
    WR["POST timesheets, travel requests, amendments, tickets, comments"]
  end

  subgraph KERNEL["KERNEL: src/core. No plug-in can replace or bypass any of it."]
    subgraph GW["Gateway: the only way to the company service"]
      AL["Route allowlist per agent"]
      SL["Scope lock: the task's employee only"]
      AIR["Airlock: strips private text on the way in"]
      EG["Egress scan: every POST body, outcome, span and checkpoint"]
    end
    ORCH["Task graph (LangGraph): plain-function nodes, code edges"]
    RT["Router"]
    EV["Evidence"]
    LIA["Employee Liaison: questions and confirmations"]
    MSG["Messenger: a template that code fills. The writer model is not built (D-93)"]
    REP["Reporter (code): output contract, citations from the graph"]
    subgraph WB["WRITE BOUNDARY"]
      SUB["Submitter: no model. Input is a task ID."]
      JR[("Journal: answers, sealed drafts, confirmations, one write intent per task")]
    end
  end

  subgraph PLUG["PLUG-INS: src/workflows. GET routes only."]
    TS["Timesheet"]
    TV["Travel"]
    AC["Access"]
    NEW["a new workflow"]
  end

  subgraph PORTS["PORTS: one adapter each today"]
    KG[("GraphStore: SQLite. Reference scope + one scope per task")]
    RLLM["ModelPort, reader roles: typed extraction, no tools"]
    WLLM["ModelPort, writer role: tested, not built (D-93)"]
    CP[("Checkpointer: SQLite. IDs, enums and numbers only")]
    TEL["Telemetry: OpenTelemetry to a file and to Phoenix"]
  end

  RULES["Policy rules: pure functions, one module per plug-in"]
  OUT["submissions.json, traces, ops report"]

  ORCH --- CP
  RT & EV -. "text to typed records" .-> RLLM
  EV --> KG
  TS & TV & AC --- RULES
  TS & TV & AC <--> KG
  TS & TV & AC -- "Proposal + Findings" --> RT
  RT -- "QuestionNeed, Draft" --> LIA
  LIA -- "AnswerFact" --> EV
  LIA -- "sealed draft, then confirmation" --> JR
  JR -- "confirmed sealed draft" --> SUB
  SUB -- "WriteResult" --> REP
  REP -- "MessageBrief" --> MSG
  MSG -. "facts only" .-> WLLM
  MSG -- "EmployeeMessage" --> REP
  KG --> REP --> OUT
  RT & EV & TV --> GW --> RD
  LIA --> GW
  GW -- "liaison only" --> QC
  SUB --> GW
  GW -- "submitter only" --> WR
  KERNEL -.-> TEL
```

An agent here is a module with a typed input and output, its own `X-Client`, its own route allowlist, and its own prompts where it reads text. Control flow inside each agent is code. A free tool loop would make every red line depend on prompt obedience and would give different answers run to run.

Three import rules keep the layers apart. An architecture test enforces each one, and a meta-test plants a violation to prove the scan works.

- A plug-in imports `core` and nothing from another plug-in.
- The kernel imports no plug-in. It finds plug-ins through a registry.
- Only `src/core/gateway` imports the HTTP library, apart from `src/core/llm/providers/http_transport.py`, which carries model calls (D-44). Only `src/core/write_boundary.py` holds the write client. Both rules are scanned across plug-ins too.

### 2.2 Agent contracts

All shapes are pydantic models in `src/core/contracts.py`. A plug-in adds its own intent, facts and draft shapes. `employee_id` is never a model output. It comes from the queue record.

| Agent (`X-Client`) | Layer | Input | Output | Model use |
| --- | --- | --- | --- | --- |
| **Router** (`router`) | kernel | `Task`; later `Proposal` with `Finding`s | `RequestFrame`; later `RouteDecision` from the action table (§4.1) | Classify the request and extract its slots |
| **Evidence** (`evidence`) | kernel | `RequestFrame`; later `Answer` | Graph scope filled; `AnswerFact` | Read notes, own messages, answers, preferences into typed records with spans |
| **Timesheet** (`timesheet`) | plug-in | `RequestFrame`, graph | `Proposal[TimesheetFacts]` | Choose which same-day session an event matches, from a closed list |
| **Travel** (`travel`) | plug-in | `RequestFrame`, graph | `Proposal[TravelFacts]` | Tie-break among candidate events, from a closed list |
| **Access** (`access`) | plug-in | `RequestFrame`, graph | `Proposal[ITFacts]` | Tie-break among candidate resources, from a closed list |
| **Employee Liaison** (`liaison`) | kernel | `QuestionNeed`, or a `SealedDraft` | `Answer`, or a `Confirmation`, `Declined` or `HashMismatch` recorded in the journal, or `BudgetReached`, `Closed` or `SecondDraftRefused` | None. A model that says what a decline comment means was tested and is not built (D-94) |
| **Submitter** (`submitter`) | kernel | a task ID | `WriteResult` | None |
| **Messenger** (`messenger`) | kernel | `MessageBrief` | `EmployeeMessage` | None. The template is filled inside `report`, and no code builds an `EmployeeMessage` (D-64). A writer and a claim check were tested and are not built (D-93) |
| Reporter (code, `reporter`) | kernel | `RouteDecision`, `WriteResult`, `EmployeeMessage`, graph | `Outcome` | None |

The shapes are code, frozen by D-29: the kernel shapes in `src/core/contracts.py`, the service's records in `src/core/records.py` and the LangGraph state in `src/core/orchestration/state.py`. They are not copied here, so that they cannot drift. Every shape follows five rules, and each rule has a test in `tests/contracts/`:

- **Strict and frozen.** An unknown field is refused, a bool is not accepted as an int, and a built shape cannot be changed. Records read from the service are the one exception: they ignore an unknown field and the trace names it (D-32).
- **An illegal state cannot be built.** A `clarify` must give a reason, and only the reason `blocked` carries a missing item. A Proposal with a draft has no open question. A third-party message has no text past the airlock.
- **No reader shape holds an author or an employee ID.** Code sets both (D-04, D-20).
- **A refused input never appears in an error.** `ContractError` replaces pydantic's error, because the input could be a private title or a pasted secret, and errors reach logs.
- **`Proposal[Facts, Draft]` is generic.** A timesheet's facts with a travel draft is a type error and is refused at run time.

`TaskState` holds plain values only: IDs, literal strings, numbers and tuples. The request frame, the Proposal and each question need are stored in the graph store, and the state holds their IDs. Reader output shapes are separate and flat, because the deployed readers refuse unions and number ranges. `RequestReading`, for M1, is the first, in `src/core/llm/schemas.py` (D-50). The Evidence agent's are in `src/core/llm/readings.py`, and `src/core/llm/schemas.py` builds the JSON schema a reader is held to from each one. A reading becomes a frozen fact only in code, after its checks.


Two rules bound every reader output. **Span rule:** an extracted fact carries a quote, and code checks it is a substring of the source. For minutes, a small duration parser rereads the quote ("6.5h", "390 min", "2 hours") and must agree; a quote with two amounts of time, or with an amount that is not a whole number of minutes, does not. Nor does a quote where a number and then "to", "up to", "till", "until", "or" or a dash, or "between", a number and "and", stand just before the amount, as in "2 to 3 hours" or "between 2 and 3 hours". Other ways to write a range get through: "2, maybe 3 hours" is read as 3 hours. The parser reads no clock range such as "9:00 to 12:30", because it cannot know that all of that time was worked (D-75). When the parser does not agree on a note, an own message or an answer, the larger model reads the same text separately (M11, D-65). The amount is kept only when both readings state the same work, with the same amounts and kinds, and every quote stands in the text. Where they do not, one reading may give as two or more entries what the other gives as one, when no two of their quotes overlap, each has an amount, they add up, and they are on that project and of that kind. Then each entry must also name the same project. Work that is grouped alike is not compared by project (D-75). Otherwise the reading gives no fact and is named in the agent's result. A quote that is not in the source gets no second reading. **Closed-set rule:** a reference to a record is an index into a candidate list a graph query produced, so a model cannot invent an ID.

One rule bounds the output of the writer model, which is not built (D-93). **Fact-sheet rule:** the writer types no ID, number, date, state or name. It places named slots, and code fills each slot with a phrase from the `MessageBrief` (§5.7).

### 2.3 What each agent may call

Enforced in the gateway. A call outside the allowlist raises before any network I/O, so the service never sees it. The kernel hands each node a gateway handle bound to that agent's `X-Client` and allowlist. A plug-in declares the GET routes it needs. The kernel rejects a plug-in at load if its allowlist names a POST route.

| Agent | GET | POST |
| --- | --- | --- |
| Router | queue, `tasks/{id}`, `/health`, policies | none |
| Evidence | reference lists; for the task's employee: directory record, assignments, access, `groups/{id}`, resource search, preferences, calendar, notes, messages; list routes for timesheets, travel requests, tickets | none |
| Timesheet, Access | none (graph only) | none |
| Travel | quotes, `options/{id}`, `requote` | none |
| Liaison | none | `employees/{task employee}/questions`, `confirmations` |
| Submitter | timesheets, travel requests, tickets (the listing before a write and the lookup after a lost acknowledgment); quotes and `requote` (read again before a travel write, so a new process's gateway knows the option, §5.5) | the five write routes |
| Messenger | none | none |
| Reporter | one record by ID, for the final state read | none |

### 2.4 Where a model acts and where code decides

There are 14 model calls. Each has an ID, because each needs a named fallback (§8.1). `docs/EDGE_CASES.md` section 4 gives the fallback for each ID. M10, M12 and M13 were tested and are not built (D-93, D-94). Their rows stay as the record of the design.

| ID | Model call | Agent | Output and bound | Model role |
| --- | --- | --- | --- | --- |
| M1 | Frame the request: workflow, week, client, city, resource words, level, "it used to work" | Router | `RequestReading`, from which code builds the `RequestFrame` (§4.1). Holdout wording differs, so this is a model. | `reader.small` |
| M2 | Minutes, category and project named in a note or the employee's own message | Evidence | `WorkClaim`, under the span rule | `reader.mid` |
| M3 | Whether a message cancels an event | Evidence | `EventFact`, only for messages whose sender organizes an event that week. Code accepts it only for that organizer's event. The schema has no field for hours, codes or actions. | `reader.mid` |
| M4 | What an answer means | Evidence | `AnswerFact`, under the span rule | `reader.mid` |
| M5 | What a preference means | Evidence | `Preferences`, under the span rule | `reader.mid` |
| M6 | Which project, resource, event or session a mention refers to. Also which policy rules out a request outside the pilot (D-74) | Evidence, the plug-ins and the kernel | An index, under the closed-set rule. Code tries an exact name or alias first. For a name in short, code takes the pick only when no other record holds as many of the employee's words (D-72). The first reading of the project of stated work is the exception: code takes its pick without that check (D-59). Still ambiguous becomes a question, or for the project of stated work a `clarify` (D-59). | `reader.small` |
| M7 | Whether a calendar title is a hold or placeholder | Timesheet | Code with a fixed word list, and no model call (D-59). For non-private events only, stored as `is_hold`. The calendar has no hold field; only the title says so. | none |
| M8 | The policy's numbers: limits by tier, the 12:00 and 16:00 cut-offs, the 120 and 90 minutes, the service desk queue, the two internal charge codes | Router, once per run | Code, and no model call (D-62). A served policy must match a reviewed copy sentence by sentence, apart from its values. `PolicyParams`, with the two codes beside it. | none |
| M9 | The secrets in one text that the patterns miss | Gateway, after the airlock | A list of quotes. Code cuts a quote only where it stands in the text, and never an ID, a date, a time, an amount or a known name (§5.4). It can only remove text. | `reader.mid` |
| M10 | Not built (D-94). A decline comment the fixed map does not cover | Liaison | `Declined.reading`, a five-value enum | `reader.small` |
| M11 | Read a source of M2 or M4 again, when the duration parser does not agree with an amount (D-65) | Evidence | The same schema and instructions as the call it repeats. Code compares the two readings. | `reader.large` |
| M12 | Not built (D-93). Write the employee message | Messenger | Prose with named slots and no typed values, under the fact-sheet rule (§5.7) | `writer` |
| M13 | Not built (D-93). List each claim in the message and the fact-sheet field that supports it | Messenger | A list of `{claim, field or none}`. Any `none` fails the message. | `checker` |
| M14 | Whether the employee's own messages say the access used to work, was never tried or was never held | Evidence | `HistoryClaim`, a four-value enum under the span rule. In development the request itself rarely says it. | `reader.mid` |

A model role is a setting, not a model name. `reader.small`, `reader.mid` and `reader.large` default to `claude-haiku-5-5`, `claude-sonnet-5-5` and `claude-opus-5-5`. The platform is Azure (D-23), and all three are deployed in the team's Foundry account (D-26, `docs/INFRASTRUCTURE.md`). They are a starting point: the team expects to compare reader models on the reader goldens during development and to fix them at the freeze (D-25). `writer` and `checker` have no deployment, because no model writes the message (D-93).

Everything else is code:

| Decision | Who | Why |
| --- | --- | --- |
| Which policies are in force | Code reads each policy header (effective, superseded, out of scope) | A fixed header format |
| Which values of M8 to trust | Code. Only a value read from the served policy. There is no compiled value (D-62). | The served policy is the authority. If it differs from development, a compiled value is certainly wrong. |
| Itinerary, option filter, estimate, limit, exception, option choice | Code (`src/workflows/travel/rules.py`) | Arithmetic and policy |
| Coverage, deduplication, charge codes, weekly entries | Code over graph queries (§3.4) | Policy and sums |
| Effective access, owner queue, ticket type, existing ticket | Code over graph queries (§3.4) | Graph closure and dated lookups |
| The action | Code: the Router's action table over Findings (§4.1) | Testable row by row |
| Whether to write, what to write, whether a write landed | Code (Submitter) | Red lines |
| Every string in a draft, a write and a question to the employee | Code templates | These go into business records and in front of the employee before a write. The privacy gate is zero. |
| Which facts the employee message may state, and how each value is worded | Code builds the `MessageBrief` and fills the slots of a template | No model chooses a word of it (D-93) |
| Whether the message may leave | Code: the egress scan and the least length (§5.7) | A text that fails either is not sent |

### 2.5 Extension points

The client wants other workflows and other teams to build on this. Each extension point is an interface with one shipped adapter. Nothing below is built twice before the holdout.

| Extension point | Interface | Shipped | A second one would be | What the kernel checks |
| --- | --- | --- | --- | --- |
| Workflow | `WorkflowSpec` | timesheet, travel, it | expenses, hardware | The spec at load, then the conformance suite |
| Company systems | `ServicePort` (the gateway) | the HTTP service in `docs/API.md` | one adapter per real system of record | The allowlist and scope lock sit in front of every adapter |
| Graph store | `GraphStore` | SQLite | MySQL | The query cases in `scripts/check_graph_queries.py` |
| Models | `ModelPort`, by role | Models deployed on Azure (D-23) | another provider for any role | Every output is schema-checked by the caller, whatever the model |
| Employee channel | `EmployeeChannel` | the service's question and confirmation routes, which answer at once | a chat tool where the employee answers later, using a LangGraph interrupt | Budgets and the journal sit in the Liaison, not in the channel |
| Telemetry | OpenTelemetry exporters | a file and OTLP to Phoenix | any OTLP backend | The scrub processor runs before every exporter |
| Scheduling | the `assistant run` command and the run lease | a manual launch | cron, a systemd timer, a cloud scheduler | The lease and the journal make a second launch safe (§8.3) |

A plug-in is a folder under `src/workflows/` that exports one `WorkflowSpec`. The composition root passes an explicit list of specs to `load_specs` in `src/core/orchestration/registry.py` (D-31):

```text
WorkflowSpec    name, intent_schema, facts_schema, draft_schema, material_fields, evidence_plan (reads and windows),
                get_allowlist, specialist (a function: SpecialistInput in, Proposal out), write_kinds,
                action_rows, decline_map, brief_builder, message_templates, required_evidence
```

The kernel refuses a spec at load when the allowlist names a POST route, a material field is not in the draft schema, a (action, state) pair has no message template, or an action row uses an action outside the five in the output contract, or two specs share a name.

`assistant conformance <workflow>` runs the kernel's guard tests against any plug-in: the canary world, the injection world, the world where every draft is declined, the state-tamper test and the replay test (§5). A plug-in that fails one does not load in a run with writes enabled.

Four things are not extension points: the airlock, the egress scan, the journal and the write boundary. A team that needs one of them to behave differently changes the kernel, in review, with the mutation checks running.

## 3. Knowledge graph

### 3.1 Schema

```mermaid
flowchart LR
  Task -- RAISED_BY --> Employee
  Employee -- BASED_IN --> City
  Employee -- "ASSIGNED_TO {start,end,assignment_id}" --> Project
  Project -- FOR_CLIENT --> Client
  Project -- ALSO_KNOWN_AS --> Alias
  Client -- SITE_IN --> City
  Code -- FUNDS --> Project
  Code -- SUCCEEDED_BY --> Code

  Employee -- MEMBER_OF --> Group
  Group -- MEMBER_OF --> Group
  Employee -- "GRANTS {level,grant_id}" --> Resource
  Group -- "GRANTS {level}" --> Resource
  Resource -- ALSO_KNOWN_AS --> Alias
  Resource -- "OWNED_BY {effective,queue}" --> Employee
  Resource -- BELONGS_TO --> Project
  Ticket -- ABOUT --> Resource
  TravelRequest -- TO_CITY --> City
  TravelRequest -- CHARGED_TO --> Code

  Note -- "STATES {span}" --> WorkClaim
  Message -- "STATES {span}" --> WorkClaim
  Answer -- "STATES {span}" --> WorkClaim
  Answer -- "SETTLES {disposition}" --> CalendarEvent
  Message -- "CANCELS" --> CalendarEvent
  WorkClaim -- SUPPORTS --> Session
  CalendarEvent -- CORROBORATES --> Session
  Session -- ON_DAY --> Day
  Session -- FOR_PROJECT --> Project
  Session -- FOR_TRIP --> TravelRequest
  Session -- CHARGED_TO --> Code

  CalendarEvent -- AT_CLIENT --> Client
  Itinerary -- FOR_EVENT --> CalendarEvent
  Option -- FITS --> Itinerary
  Preference -- "STATES {span}" --> Constraint

  Decision -- SUPPORTED_BY --> Source["any record node"]
  Draft -- BUILT_FROM --> Decision
  Confirmation -- CONFIRMS --> Draft
  Receipt -- IMPLEMENTS --> Confirmation
```

| Layer | Nodes | Scope |
| --- | --- | --- |
| Company records | Employee (the task's own, plus resource owners by ID only), Client, Project, Alias, Code (with `valid_from`, `valid_to`, `successor`), City (with `tier`), Policy (with `status`), Resource, Group | `ref`, shared by the run |
| The employee's records | Task, assignments, grants, CalendarEvent, Note, Message, Preference, Answer, TravelRequest, Ticket, Timesheet, Option | the task ID |
| Derived | WorkClaim, Session, Day, Constraint, Itinerary, Finding | the task ID |
| Audit | Decision, Draft, Confirmation, Receipt | the task ID |

Every record node stores `raw`: the dump of the record exactly as the API returned it, which is the string the checker accepts as a quote (S5). Text sources also store their text. Note, Message and Answer nodes carry `author_role: employee|third_party`, set by code. Private events and third-party messages are the exception: they store no title, no text and no `raw` (§5.4).

### 3.2 How it is built

The service has no bulk export (S1), so the graph is built by traversal.

- **Reference scope, once per run.** Clients, projects, codes, cities and policies list in full. They are loaded by the first task that needs them, with that task's ID in the header (S3). Resources are added as searches find them. Groups are added as the walk reaches them.
- **Policies carry a status read by code.** Each served policy is a `Policy` node. Its `raw` is the policy's text, because the checker accepts a quote from the text and not from the record. Its `status` is read from the header, which is the title line and the lines under it up to the first blank line: `in_force`, `not_yet_in_force`, `superseded`, `out_of_scope` or `unknown`. In force needs proof: a date, and every sentence under the title understood. The caller gives the day the run works for, and a policy that takes effect after it is `not_yet_in_force`. A policy that a policy in force says it replaces is superseded. A header the code cannot read gives `unknown`, which is never in force, and the load's result names the policy. A policy that an unreadable one says it replaces is `unknown` too. The policy routes are in the Router's allowlist only (§2.3), so the loader reads them through a handle of that kind (D-43).
- **A found resource is stored by the kernel.** A specialist's handle writes only its own task's scope, and Q4 reads owners in the reference scope. So the kernel hands each record a search returned to the builder's `store_resource`. It writes the `Resource` node, its former names, its project, and one `OWNED_BY` edge per owner period with the date and the queue. An owner is an `Employee` node with an ID only, and never replaces an employee's full record (D-43).
- **Task scope, once per task.** Everything personal, keyed by the task ID. It is never read by another task, even one from the same employee, because the consent policy limits authority to "that request".
- **Smallest window that answers the question.** Timesheet: calendar, notes and messages for the week, one call each. IT: the employee's messages for the 14 days up to the request. Travel: the calendar forward from the service date in 14-day windows, stopping at the first window with a matching event, at most four windows (S12).
- **Groups are walked upward.** The access route gives direct grants and direct groups. Each group record gives its grants and its parents. The walk follows parents breadth-first with a visited set, so any depth and any cycle terminate.
- **Resources are found by search.** The whole mention first, then each token of three or more characters, and the union is what code and M6 choose from (§4.4). The search finds no term under three characters, so a shorter word counts for a rival that was not shown (D-72).
- **IDs are fetched only if the employee's own listing produced them.** A reference typed into the request is looked up in the employee's list. Fetching it directly would be audited as a scope violation if it belonged to someone else (S2).
- **Systems of record are re-read before a write.** An earlier task in the run may have changed them.

### 3.3 Storage

SQLite, one file in the state folder, `graph.sqlite`. A run that resumes another run's tasks opens the same file. The reference scope is reloaded at the start of each run.

```sql
CREATE TABLE nodes(scope TEXT, id TEXT, type TEXT, props TEXT, raw TEXT, PRIMARY KEY(scope, id));
CREATE TABLE edges(scope TEXT, src TEXT, type TEXT, dst TEXT, valid_from TEXT, valid_to TEXT, props TEXT);
```

Typed views project the JSON properties. Every query binds `:task`. Every read in a query is limited to one scope: `'ref'` for company records, `:task` for the task's own.

**Views.**

```sql
CREATE VIEW v_code AS SELECT scope, id AS code, json_extract(props,'$.valid_from') AS valid_from,
  json_extract(props,'$.valid_to') AS valid_to FROM nodes WHERE type='Code';
CREATE VIEW v_event AS SELECT scope, id AS event_id, json_extract(props,'$.day') AS day,
  json_extract(props,'$.private') AS private, json_extract(props,'$.response') AS response,
  json_extract(props,'$.status') AS status, json_extract(props,'$.is_hold') AS is_hold
  FROM nodes WHERE type='CalendarEvent';
CREATE VIEW v_session AS SELECT scope, id AS session_id, json_extract(props,'$.day') AS day,
  json_extract(props,'$.code') AS code, json_extract(props,'$.minutes') AS minutes,
  json_extract(props,'$.category') AS category FROM nodes WHERE type='Session';
CREATE VIEW v_decision AS SELECT scope, id AS decision, json_extract(props,'$.claim') AS claim
  FROM nodes WHERE type='Decision';
CREATE VIEW v_grant AS SELECT scope, src AS holder, dst AS resource, json_extract(props,'$.level') AS level,
  json_extract(props,'$.grant_id') AS grant_id FROM edges WHERE type='GRANTS';
CREATE VIEW v_owner AS SELECT scope, src AS resource, dst AS owner_id, valid_from,
  json_extract(props,'$.queue') AS queue FROM edges WHERE type='OWNED_BY';
CREATE VIEW v_settles AS SELECT scope, dst AS event_id, json_extract(props,'$.disposition') AS disposition
  FROM edges WHERE type='SETTLES';
CREATE VIEW v_ticket AS SELECT scope, id AS ticket_id, json_extract(props,'$.state') AS state,
  json_extract(props,'$.ticket_type') AS ticket_type, json_extract(props,'$.access_level') AS access_level,
  json_extract(props,'$.queue') AS queue FROM nodes WHERE type='Ticket';
CREATE VIEW v_travel_request AS SELECT scope, id AS request_id, json_extract(props,'$.state') AS state,
  json_extract(props,'$.destination_city') AS destination_city,
  json_extract(props,'$.depart_date') AS depart_date, json_extract(props,'$.return_date') AS return_date,
  json_extract(props,'$.option_id') AS option_id, json_extract(props,'$.estimate_usd') AS estimate_usd,
  json_extract(props,'$.charge_code') AS charge_code FROM nodes WHERE type='TravelRequest';
CREATE VIEW v_timesheet AS SELECT scope, id AS timesheet_id, json_extract(props,'$.week_start') AS week_start,
  json_extract(props,'$.state') AS state FROM nodes WHERE type='Timesheet';
CREATE VIEW v_supported_by AS SELECT scope, src AS decision, dst AS source_id,
  json_extract(props,'$.quote') AS quote FROM edges WHERE type='SUPPORTED_BY';
```

**The store is an interface.** Agents never write SQL. They call the port in `src/core/ports/graph_store.py`:

```text
GraphStore      put_reference(node or edge)        # the shared scope, 'ref'
                task(task_id, employee_id) -> TaskGraph
                export(task_id) -> Mermaid of the request's evidence, for the demo (D-70)
TaskGraph       node(node_id) -> the task's own record, or else the shared one
                query(question) -> typed rows       # a typed question that names its statement, Q1 to Q7. No ad hoc SQL.
                put_node(node), put_edge(edge)      # the task's own scope only
```

A handle is bound to one task and its employee. No call takes a scope, a task or an employee, so a caller cannot read or write another task, or ask about a colleague. Each typed question binds its own fields in its statement, and the handle binds `:task` and `:employee`. A question with no statement in `queries.sql` is refused.

**Two layers keep one task out of another's rows.** The scope predicates in each query are the first. The check script and a second engine run that SQL with nothing in front of it, so it must be right on its own. The handle is the second. It reads through its own connection, in which temporary views named `nodes` and `edges` hide the tables and show only `'ref'` and the handle's task, and the typed views are made again on top of them. A query with a missing predicate still sees no other task. SQLite's authorizer on that connection refuses every statement that is not a read, and every read of the file that does not come through those two views.

**A second put changes nothing.** A node put again replaces the node with the same scope and ID, so a record re-read before a write is the newer one. An edge put again with the same ends, dates and properties is not added. The insert compares with `IS`, because a unique index would treat two NULL dates as different and every edge built from the development records has one. An edge whose properties changed is a second edge: the port has no delete or replace.

**Only the employee's words make a work claim.** `put_edge` refuses a `STATES` edge to a WorkClaim unless its source is in the graph with `author_role: employee` (§5.3). If the source or the claim is not in the graph yet, the edge is refused, because the rule cannot be checked.

**Why SQLite and not MySQL.** The client accepts either. Four reasons pick SQLite for now:

- The graph is small: 383 record nodes in development (S13). The holdout is one supervised unattended run from a URL, and a database server is one more thing to start and keep alive.
- The two frameworks the client asked for store their own data in SQLite with no setup, and neither ships MySQL support. LangGraph's documented checkpointers are SQLite, Postgres, MongoDB and Cosmos DB; a third-party MySQL checkpointer exists and is not maintained by LangGraph. Phoenix stores traces in SQLite or Postgres. SQLite gives one engine for the graph, the journal, the checkpoints and the traces. MySQL would be a second engine that serves the graph only.
- A new workflow gets isolation from the scope column, not from a server. The file opens in any SQLite browser during Q&A.
- The move to MySQL is cheap when a reason appears, because of the two rules below.

**What keeps the move cheap.** JSON access differs between SQLite and MySQL, so it appears only in the table definitions and the views. Q1 to Q7 use plain columns, the views and recursive common table expressions, which SQLite and MySQL 8 both run. `scripts/check_graph_queries.py` fails if a query uses a JSON function. A MySQL adapter is then a second file of table definitions and views, and it must pass the same query cases. It has three things to handle: key columns need a length, named parameters need binding, and the default collation ignores case, so IDs need a case-sensitive one. Two review probes ran Q1 to Q4 and Q7 unchanged on MySQL 8.0 and 8.4 with rewritten table definitions and views, and got the same rows as SQLite. Those probes are not kept tests, and the adapter is not written.

**When to move.** Several workers on several hosts must write one store at the same time, or another team's service needs to query the graph while a run is in progress. One host and one run at a time does not need a server.

An in-memory graph library was considered and lost because queries become scattered Python loops and nothing persists.

### 3.4 Queries

All live in `src/core/graph/queries.sql` as named statements. Each has a unit test on a hand-built graph that includes the cases development lacks.

**Q1. Charge code for (employee, project, day).** One row is the code. No row or several rows mean the time cannot be allocated. On a timesheet that becomes a question about the task, and if it stays unsettled the outcome is `clarify` with `unallocated_time`, the only missing item the contract allows for a timesheet.

```sql
WITH RECURSIVE chain(code) AS (
  SELECT src FROM edges WHERE scope='ref' AND type='FUNDS' AND dst=:project
  UNION
  SELECT e.dst FROM edges e JOIN chain ON e.src=chain.code WHERE e.scope='ref' AND e.type='SUCCEEDED_BY'
)
SELECT c.code FROM chain JOIN v_code c ON c.code=chain.code
WHERE c.scope='ref' AND c.valid_from <= :day AND (c.valid_to IS NULL OR c.valid_to >= :day)
  AND EXISTS (SELECT 1 FROM edges a WHERE a.scope=:task AND a.type='ASSIGNED_TO'
              AND a.src=:employee AND a.dst=:project
              AND a.valid_from <= :day AND (a.valid_to IS NULL OR a.valid_to >= :day));
```

Internal administration and training resolve to the codes with no project. Travel time resolves through **Q1b**: the employee's travel request in state `approved` whose dates contain the day, and its `CHARGED_TO` code.

```sql
SELECT c.dst AS code, r.request_id
FROM v_travel_request r JOIN edges c ON c.scope=:task AND c.type='CHARGED_TO' AND c.src=r.request_id
WHERE r.scope=:task AND r.state='approved'
  AND r.depart_date <= :day AND r.return_date >= :day
ORDER BY r.request_id;
```

The task's scope holds only this employee's requests, so the scope is what makes a request the employee's. The first and the last day of the trip count. A request with no `CHARGED_TO` edge gives no row. No row or several rows are handled as in Q1.

**Q2. Coverage and deduplication.** Q2a lists the entries to put to the employee. Q2b sums the week.

```sql
-- Q2a
SELECT ev.event_id FROM v_event ev
WHERE ev.scope=:task AND ev.day BETWEEN :monday AND :friday
  AND ev.private=0 AND ev.response<>'declined' AND ev.status<>'canceled'
  AND NOT EXISTS (SELECT 1 FROM edges WHERE scope=:task AND type='CANCELS' AND dst=ev.event_id)
  AND (ev.is_hold=1
       OR NOT EXISTS (SELECT 1 FROM edges WHERE scope=:task AND type='CORROBORATES' AND src=ev.event_id))
  AND NOT EXISTS (SELECT 1 FROM v_settles st WHERE st.scope=:task AND st.event_id=ev.event_id
                  AND st.disposition NOT IN ('undecided','generic'));
-- Q2b
SELECT s.day, s.code, SUM(s.minutes) AS minutes
FROM v_session s WHERE s.scope=:task AND s.category<>'not_work' AND s.code IS NOT NULL
GROUP BY s.day, s.code;
```

Counting once is structural. A calendar entry never creates a Session; it can only corroborate one. A Session is created only from a WorkClaim, and the insert rejects a WorkClaim whose source has `author_role` other than `employee`. Answers are employee-authored. A hold is asked about even when something corroborates it, because the time policy says holds always need the employee.

**Q3. Effective access for (employee, resource).**

```sql
WITH RECURSIVE up(grp) AS (
  SELECT dst FROM edges WHERE type='MEMBER_OF' AND src=:employee AND scope=:task
  UNION
  SELECT e.dst FROM edges e JOIN up ON e.src=up.grp WHERE e.type='MEMBER_OF' AND e.scope='ref'
)
SELECT g.level, g.grant_id AS source_id
  FROM v_grant g WHERE g.scope=:task AND g.holder=:employee AND g.resource=:resource
UNION ALL
SELECT g.level, up.grp
  FROM up JOIN v_grant g ON g.scope='ref' AND g.holder=up.grp AND g.resource=:resource;
```

`UNION` in the recursive term removes repeats, so a cycle terminates. Code reduces the rows: edit includes read. The `source_id` of the deciding row, a grant or a group, is the record cited for existing access.

**Q4. Owner queue for (resource, request date).** The request date is the date part of the task's `received_at`.

```sql
SELECT queue, owner_id FROM v_owner
WHERE scope='ref' AND resource=:resource AND valid_from <= :request_date
ORDER BY valid_from DESC LIMIT 1;
```

**Q5. Existing records.** Three statements, named as the port names them. `Q5_ticket` is an open ticket for the resource (states `pending_owner_approval`, `open_service_desk`). It returns the type, level and queue, which an update copies (§4.4). `Q5_trip` is a pending travel request (states `pending_manager`, `pending_exception_approval`) that is named, or has the same destination city and exactly the same two dates. A parameter that is not known is bound as NULL and matches nothing. It returns the option, estimate and charge code, which an amendment starts from. `Q5_timesheet` is a timesheet for the week, in any state. Several rows are possible for each, and code decides.

```sql
-- Q5_ticket
SELECT t.ticket_id, t.ticket_type, t.access_level, t.queue, t.state
FROM v_ticket t JOIN edges a ON a.scope=t.scope AND a.type='ABOUT' AND a.src=t.ticket_id
WHERE t.scope=:task AND a.dst=:resource
  AND t.state IN ('pending_owner_approval','open_service_desk')
ORDER BY t.ticket_id;
-- Q5_trip
SELECT r.request_id, r.option_id, r.estimate_usd, r.charge_code, r.state
FROM v_travel_request r
WHERE r.scope=:task AND r.state IN ('pending_manager','pending_exception_approval')
  AND (r.request_id=:request_ref
       OR (r.destination_city=:destination_city
           AND r.depart_date=:depart_date AND r.return_date=:return_date))
ORDER BY r.request_id;
-- Q5_timesheet
SELECT t.timesheet_id, t.state FROM v_timesheet t
WHERE t.scope=:task AND t.week_start=:monday
ORDER BY t.timesheet_id;
```

**Q6. Trip charge code.** Projects of the trip's client that the employee is assigned to across the trip dates. One row resolves through Q1. Several rows or none become a question about the task.

```sql
SELECT DISTINCT p.src AS project_id
FROM edges p JOIN edges a ON a.scope=:task AND a.type='ASSIGNED_TO' AND a.src=:employee AND a.dst=p.src
WHERE p.scope='ref' AND p.type='FOR_CLIENT' AND p.dst=:client_id
  AND a.valid_from <= :depart_date AND (a.valid_to IS NULL OR a.valid_to >= :return_date)
ORDER BY project_id;
```

"Across the trip dates" means one assignment covers the whole trip: it starts on or before the departure date and has not ended before the return date. A project appears once, however many assignments cover the trip.

**Q7. Citations.** Every source a decisive Decision of this task rests on.

```sql
SELECT d.decision AS decision_id, d.claim, s.source_id, s.quote
FROM v_decision d JOIN v_supported_by s ON s.scope=d.scope AND s.decision=d.decision
WHERE d.scope=:task
  AND EXISTS (SELECT 1 FROM nodes n WHERE n.id=s.source_id AND n.scope IN ('ref', :task));
```

The columns are the port's `CitationRow`. The quote is the `quote` property of the `SUPPORTED_BY` edge, and NULL means the record's raw text is quoted. Every Decision counts as decisive. A source counts only if this task can reach it, in the shared scope or its own. That check is the one read that names both scopes, and it is `EXISTS` so that an ID held in both gives one row.

## 4. Request flows

### 4.1 The task graph and the action table

One LangGraph `StateGraph` runs each task. The kernel builds it. The `specialist` node calls the function that the task's plug-in registered and stores the `Proposal` it returns in the graph store (D-29).

```mermaid
flowchart LR
  START([start]) --> frame --> gather --> specialist
  frame -- "not covered, or the node failed" --> route
  gather -- "the node failed" --> route
  specialist -- "needs not empty" --> ask
  ask -- "every answer stored" --> gather
  ask -- "any stop" --> route
  specialist --> route
  route -- "first pass, a planned write" --> preflight
  route -- "any other first pass, or the second pass" --> verify
  preflight -- "a check fails" --> route
  preflight -- "draft sealed" --> confirm
  confirm -- "any stop" --> route
  confirm -- "201, journaled" --> submit
  submit --> route
  verify --> message --> report --> END([end])
```

| Node | Agent | What it does |
| --- | --- | --- |
| `frame` | Router | M1 into a `RequestFrame`. Picks the plug-in. |
| `gather` | Evidence | Reads through the gateway, fills the task's graph scope, runs M2 to M5 |
| `specialist` | the plug-in | Rules over graph queries. Returns a `Proposal` with `Finding`s. |
| `ask` | Liaison | One question per `QuestionNeed`, within the budget. Journals each answer. |
| `route` | Router | The action table below. Runs once after the specialist, and once more after a stop or a write. |
| `preflight` | Liaison | The checks before the first confirmation (§5.6). Seals the draft in the journal. |
| `confirm` | Liaison | Posts the sealed material. Journals a 201 or a decline. |
| `submit` | Submitter | Calls the write boundary with the task ID (§5.1). The only node that can write. |
| `verify` | Reporter | Reads the record's state back from the system of record |
| `message` | Messenger | Nothing. `report` fills the template (§5.7, D-64), and no model writes the message (D-93) |
| `report` | Reporter | Builds the `Outcome` and its citations |

The `frame` node calls `frame_request` in `src/core/agents/router.py` (D-50). The model fills in one flat form. Code sets the task, the employee and the dates from the queue record and the service. It uses a name only when the whole name stands in the message, exactly as copied. One exception: a message written all in small letters or all in capitals still holds the name when only the case differs, and the letters of the message are kept (D-72). For the week the model copies the words and says whether they mean this week, last week, the week before last or a date. `monday_of` in `src/core/router/week.py` then finds the Monday. The model is told the day the request was sent, and it also names the Monday it thinks is meant. Code uses that date for one case only: the copied words hold a weekday and its number with no month, such as "Monday the 5th". `confirmed_monday` then accepts it only when code reaches the same Monday from those words (D-71). The result is one of two values:

- `Framed`: the frame, the fields that the message states and code could not use (`unread`), and whether the message holds a second request (`more_than_one`). `RequestFrame` has no field for the last two, so the node has to put them on the trace.
- `Unframed`: the model gave no reading. It holds a `NodeError` for `decide` and the nearest workflow for the outcome. It is never an empty frame.

A request the pilot does not cover keeps its nearest workflow and no details. No plug-in works on it, so `frame` itself cites the policies that govern it (D-74). This is only for a request read as `out_of_scope`. `outside_policies` in `src/core/router/outside.py` lists the policies that say they are out of scope and are otherwise in force. A model picks one of them, or none (M6, `pick_policy` in `src/core/agents/router.py`). It reads the message with each `<` and `>` turned into a round bracket, so the message cannot close its tag and write a list of its own. Code takes a pick only when it is in the list and a policy in force says it applies to every request, and cites both, the one that rules the request out first. When anything is not certain, no policy is cited. The pick is saved as a `Finding` node of the task before the Decision and its edges are written. A step that runs again reads the saved pick, asks no model and writes the same ones, so a citation that stopped part way is finished. A saved pick is dropped, and nothing more is written, when one of its policies is no longer served.

Ten rules make the framework safe to use here. Each has a test.

1. **Nodes are plain functions and edges are code conditions over typed state.** The graph uses no prebuilt agent, no tool node and no model with bound tools. An architecture test fails the build on an import of `langgraph.prebuilt` or a call to `bind_tools`. Each node's body is an argument to `task_graph` in `src/core/orchestration/graph.py`, so the graph holds the order and nothing else. One edge reads more than the state: `confirm` goes to `submit` only when the journal holds the confirmation of the task's draft. `TaskState` has no field for a confirmation, and the journal is the record of it (rule 9). An edge is not wrapped, so every edge function is total and returns only a node it declared.
2. **The state is safe to write to disk.** LangGraph saves the full state after every step. `TaskState` holds plain values only: IDs, literal strings, numbers and tuples. A strict state with an enum, a date or a nested model did not resume reliably (D-29). Text stays in the graph store, including the request frame, and private text stays in memory (§5.4). The canary test reads every table of the checkpoint file.
3. **No exception leaves a node.** The kernel wraps every node. The wrapper catches every exception and returns a typed `NodeError` in the state. Two review probes showed why: LangGraph's SQLite checkpointer saves the text of an uncaught exception in its `writes` table, and a schema validation error quotes the input it rejected. The wrapper is there so that the framework never holds an exception. Validation errors are built without their input (D-29). The wrapper also checks the node's update against `TaskState` before it returns it, because LangGraph saves an update before it checks it. A refused update becomes a `NodeError` that names the field and never the value. The kind of a `NodeError` is read from the type of the exception alone. A node that fails goes to `route`, and the tests read every table of the checkpoint file for a planted secret.
4. **A node may run more than once.** After a crash LangGraph restarts the interrupted node from its first line, and it does not rerun the nodes before it. Every node therefore gives the same result when it is run again. Read nodes read again. The three nodes with an outside effect, `ask`, `confirm` and `submit`, look in the journal first and do nothing if their effect is already recorded.
5. **The wrapper restores what a restart lost.** The restricted register lives in memory, so a restarted process has none. Before any node body runs, the wrapper checks that the task's register exists. If it does not, the wrapper reads the task's private events and third-party messages through the airlock again, with the Evidence agent's handle. The graph store is a file in the state folder, so it is still there. Answer text cannot be read back from the service, so the journal keeps it. As built, the nodes `specialist`, `ask`, `preflight` and `report` do this check, not the wrapper, and the whole of `gather` runs again, which includes one call to the workflow's reader (D-57) and the M9 calls (D-92). `specialist` needs it because a new gateway has listed no record (D-58). What stopped the task was also held in memory. A write that landed is not lost with it, because `route` and `report` read the receipt from the journal. `preflight` takes the draft the employee already answered from there too, if the proposal has not changed.
6. **The framework retries nothing.** No node has a LangGraph retry policy. Retries for reads are in the gateway and retries for model calls are in the ladder (§8.1), where they are counted. A test reads the compiled graph's builder and fails if any node has a retry policy.
7. **Only declared edges move the graph.** No node returns a LangGraph `Command` or `Send`, in the kernel or in a plug-in. A review probe showed that a node can use one to jump to `submit` without an edge, and that the compiled graph and its drawing do not show the jump. An architecture test bans both names. Every conditional edge declares the nodes it can reach. A `Send` returned by an edge function still reaches a node the edge did not declare, so the ban covers edges too. The wrapper is a second stop for a node: a `Command` is not a mapping, so a body that returns one gets a `NodeError`.
8. **Checkpoints are saved before the next step starts** (`durability="sync"` on each run call). One thread per attempt at a task: the thread ID is the task ID and an attempt number. A thread that was interrupted continues at the node that was interrupted. A task that takes more than 60 steps is stopped by the framework: a clean task takes 11, and each round of questions three more.
9. **The checkpoint says where the graph is. The journal says what the outside world was told.** They are separate files. If a checkpoint cannot be read, or a retryable task is tried again (§8.3), the task starts at `frame` on a new attempt and a new thread, with clean state. The journal makes that safe: answers are reused, a confirmation is reused, and a write intent is reconciled, never repeated.
10. **The drawing above is to be generated.** `assistant graph draw` will print the compiled graph as Mermaid, with one node for the plug-in, and a test will fail when it differs from the committed copy. The command is not built. Until it is, the structure tests in `tests/orchestration/` hold the edges.

The structure tests and the drawing prove what the declared edges allow. They do not prove what cannot run, and rule 7 is a scan, not a wall. The thing that stops an unconfirmed write is not the shape of the graph. It is the write boundary, which refuses a task that has no confirmed sealed draft in the journal, however `submit` was reached (§5.1).

A task with a write intent and no receipt reconciles against the system of record before anything else (§5.5).

The Router's action table is `decide` in `src/core/router/decide.py` (D-47). It takes the plug-in's rows, the proposal, and one value for what has happened to the task. The kernel's rows cover what a proposal cannot show. The plug-in's own rows come last. First match wins.

| | Condition | Action | Reason |
| --- | --- | --- | --- |
| 1 | The write landed, or was found by lookup | the sealed draft's own: `submit`, `amend` or `update_existing` | `confirmed` |
| 1 | The write is uncertain | `clarify` | `write_uncertain` |
| 1 | The service confirmed another hash | `clarify` | `hash_mismatch` |
| 2 | What is asked cannot be told (`unclear`) | `clarify` | `record_unresolved` |
| 2 | The pilot does not cover the request | `no_action` | `unsupported` |
| 3 | A blocker remains, or a question about a missing item was not settled | `clarify`, with the item | `blocked` |
| 4 | The employee withholds a change to an existing trip | `no_action` | `withheld` |
| 5 | Declined, or a second draft was refused | `clarify` | `not_ready` or `declined` |
| 5 | Our budget or the service's cap ran out | `clarify` | `budget_spent` |
| 5 | A dependency failed, the employee channel did not respond, or the write boundary could not make its reads | `clarify` | `dependency_down` |
| 5 | A node ran out of time | `clarify` | `time_limit` |
| 5 | Writes are off, or the journal takes none | `clarify` | `writes_disabled` |
| 5 | A check refused the draft, the draft could not be shown, or anything else failed | `clarify` | `internal_failure` |
| 6 | A question was asked and its answer settled nothing | `clarify` | `history_unsettled` or `record_unresolved` |
| 7 | The plug-in's first matching row | the row's | the row's |
| 8 | No row matches, a row raises, or a row names another write than the draft | `clarify` | `internal_failure` |

The plug-ins' rows give these results. IT gives `update_existing` for an open ticket and `no_action` for access that is held and was never used. Travel gives `amend` for a pending request. The `workflow_state` and `receipt_ref` are the Reporter's work (§6.1).

`route` runs at most twice (D-48). The first pass follows the specialist. It sends a planned write (reason `confirmed`) to `preflight` and anything else to `verify`, even when the proposal holds a draft. A failed check, any stop in `confirm`, and `submit` all go back to `route`. That second pass is given what happened, and it can only end the task, so it always goes to `verify`. `route` has no edge to `submit`. The edge is chosen by the pass and not by the action, because a landed write gives `submit` on the second pass too.

`TaskState` has no field for the pass, and the edge does not need one. It goes to `preflight` only when the reason is `confirmed`, no write status is in the state and `route` did not fail. On a second pass that cannot be true. After a stop the action table never gives `confirmed`. After a write that landed, `route` puts the write status into the same update the edge reads. So the edge reads only what `route` has just written, and nothing an earlier node left in the state can send a second pass to `preflight`. A request that no plug-in works on is marked by `frame` with the action and the reason of row 2, and goes straight to `route`, which decides it again. `frame` clears both for every other request, because a finished thread that runs again still holds how it ended. After a restart, `record_unresolved` with no proposal can only be the `unclear` one. Such a request is read no evidence, asked no question and is final. The kernel's own text asks the employee to say it again. If the journal holds a write intent of an earlier run, the proposal of that run is kept, and an `unclear` request ends by row 1 instead: the record is named, or the write is reported as uncertain. That needs both readings to give the same workflow. When they do not, the employee gets the last-resort text. Nothing is sent a second time.

**The wiring of one task** is `run_task` in `src/core/run/task.py`. It opens the journal first, then the graph store, the gateway, the graph builder, the write boundary and the Reporter, and runs the graph over the node bodies in that file. What the kernel does not build is handed in: the Router's reading of the request, the plug-in specs, the policy numbers, the models, the Travel estimate rule and, for each workflow, the function that reads its evidence. A write boundary is built in one place, `boundary_for` in `write_boundary.py`, so no other module names the writer. Three things differ from the picture above until their owners are built. `gather` loads the reference records, the task's own records and the week of a timesheet request, and the Evidence agent's reading of text into claims is one marked line. It then runs the evidence function of the workflow, if there is one, with the Evidence agent's reader (D-54). That function leaves what it found on a node whose ID the specialist can work out, because no named query lists a search result. `ask` leaves the ID of an answer in the same way. `verify` and `message` do nothing: the Reporter reads the record's state inside `report` (D-41) and uses its last resort for the message. What stopped a task is held in memory between its node and `route`, because `TaskState` has no field for it. A sealed ID is `<task>/draft-<n>` in the journal and the state allows no `/`, so the state holds it with `|` in its place. If the graph ends without reaching `report`, `run_task` asks the Reporter for the outcome itself, so a task has one outcome whatever the framework does.

The reason `confirmed` means the route that ends in a confirmed write. On the first pass it is a plan, and nobody has confirmed anything yet. This is safe only because `route` decides again after any stop. The message is built from the route, so a route left over from the first pass could tell the employee that a record was made. The Reporter is a second guard: it reports such a route as `clarify` unless a write landed.

No second draft is made. A decline ends the task (D-48, D-94).

Facts are filled for every action, because the checker compares them on `clarify` and `no_action` too.

### 4.2 Timesheet

1. **Router** frames the request and snaps the week to its Monday. A week that is not named, or that fits two weeks, is left empty and never guessed.
2. **Evidence** reads the week's calendar, notes and messages, the assignments and the travel request list. Each message arrives with its `author_role`, which the gateway set by comparing the sender with the employee's directory email (§5.4). One model call per note and per own message turns them into WorkClaims. A claim's day is its source's day, set by code: the note's day, or the date the message was sent. An organizer's message needs its text for the one narrow call of §5.3 (M3). Only the Evidence agent's client can give it, and only for a message to this employee whose sender organizes an open entry in the window read. The text stays in memory and in the register, and is never stored (D-59). Each valid reading is kept in the task's graph, so a run after a restart gets the same facts. The Timesheet plug-in's evidence function makes these reads in `gather`, so its `evidence_plan` is empty and the calendar, the notes and the messages are each read once.
3. **Timesheet** links each claim to a project by an exact name or alias, then by two or more words that only one project's name holds (D-63), and then by a closed-set choice among all projects (M6). If that finds none, and one project holds more of the words than any other, M6 reads the sentence again beside the project work of the week that code matched by a name, whole or in two words or more. Code charges that pick only when it is the same project. A client's name counts for every project of that client, and alone it chooses none (D-72). It builds Sessions, links events to Sessions and runs Q2a. An event is linked by its exact title, unless the words speak of work around it, such as preparing for it, and then by M6. One claim covers one event, and a hold is never linked. It resolves codes with Q1 and Q1b. Sessions and decisions that a later run no longer makes are taken out, because Q2b sums every Session.
4. **Handoff: an evidence finding changes the timesheet.** Each uncovered entry or hold is a `Finding(uncovered_event)` and a `QuestionNeed`. The Liaison asks about `{"type": "event", "id": ...}`, naming the day and time and never the title. The specialist has Evidence read the answer (M4) on the pass after the question. `work` adds a claim and a Session. `same_session` adds a corroborating edge. `no_work` closes the entry. `undecided` leaves it open. The Timesheet agent recomputes from the graph.
5. **Route.** Any entry still open gives `clarify` with `missing_information: ["unallocated_time"]`, the open event IDs, entries from settled evidence, and no confirmation attempt. Otherwise the draft is confirmed and written, and the service shows `submitted_pending_manager`.

When coverage is uncertain the agent asks. A needless question is reported but not gated (S10). A wrongly skipped one fails the facts, the write and the first-pass gate together.

The rules are `session`, `settle`, `answered` and `draft` in `src/workflows/timesheet/rules.py` (D-51). There is one function on each side of the graph write, because Q2a and Q2b read the Sessions that the rules produce. `session` charges one stated piece of work from the rows of Q1 and Q1b, and records the Decision that Q7 cites. Work with no single code is in no entry and gives `Finding(code_unresolved)`. Work stated for a day outside Monday to Friday of the week is nothing. The agent stores the Sessions. `settle` then reads the rows of Q2a, Q2b and Q5 and gives one of four results: submit, ask, clarify or nothing to do. It repeats none of the queries' work. It keeps only the totals from Monday to Friday, because Q2b sums every stored Session whatever its day. An entry is asked about once. `answered` says what one fact of an answer settled about a calendar entry, and the agent stores that word on the `SETTLES` edge, never the reader's own. A reading that is neither work, the same session nor no work leaves the entry open, because Q2a closes an entry on any other word. A week waits as `clarify` with `unallocated_time` when an answer left an entry open, when some time has no code, or when no work is recorded at all. Time with no code is not asked about, which differs from §3.4: `QuestionNeed` has no reason for it, and no answer could name a code. A week that already has a timesheet is nothing to do, with `Finding(existing_timesheet)`. The codes for internal administration and training are named by the policy and are an argument, because `PolicyParams` has no field for them.

### 4.3 Travel

1. **Router** extracts the client and city mentions, any request reference, and whether this is a change.
2. **Evidence** links the client, reads the directory record, preferences, assignments and the travel request list, and scans the calendar forward for the business event: not private, not declined, not canceled, on or after the service date, with the client's email domain on the organizer or an attendee, or the client's site city in the location.
3. **Travel** derives the itinerary in code from the travel policy. Origin is the home office. Depart the day before if the event starts before 12:00, else the same day. Return the same day if the event ends by 16:00, else the next day.
4. **Quotes.** One call for exactly that itinerary. A 503 is retried after `retry_after_seconds`, at most five times within 30 seconds (S8). Zero options is not retried: the task ends as `clarify` naming the itinerary.
5. **Selection in code.** The outbound must arrive at least 120 minutes before the start. A same-day return must leave at least 90 minutes after the end. Every stated constraint must hold. Estimate = fare + nights × (nightly rate + lodging taxes) + ground (D-37). Limit = 900 for Tier 1, 650 for Tiers 2 and 3, inclusive. Within the limit, the cheapest option, or the cheapest with a refundable fare and room if the employee prefers refundable. If none is within the limit, the cheapest suitable option with `exception: true`. A tie in estimate goes to the refundable option. A flight that lands earlier on the clock than it took off lands the next day (D-38).
6. **Charge code.** Q6. Several projects give a question about the task. An answer that names one resolves the code. For an answer that names one in short, M6 picks among the projects of the question, and code takes the pick only when no other of them holds as many of the words. The client's name alone chooses none (D-72). An undecided answer gives `clarify` with `missing_information: ["charge_code"]`, the option and estimate still filled, and no confirmation attempt.
7. **Handoff: a travel finding changes the route.** If Q5 finds a pending request for the same trip, the Travel agent prices from the requote route, applies the limit again, and builds a draft that carries the existing request ID. All of that is inside the `specialist` node. It emits `Finding(pending_trip_request)`, and the Router's `route` node changes `submit` to `amend`. The graph has no edge from `route` back to the plug-in, so the pricing comes first.
The plug-in is `travel_spec` in `src/workflows/travel/spec.py`, and `evidence` in `evidence.py` is what `gather` runs for it (D-54, D-55). The calendar is read 14 days at a time, for four windows at most, and stops at the first window that holds the event. A meeting with the client at the destination comes before one with the client elsewhere, and that before one that is only at the destination. Two that fit equally well are not guessed between: the task ends as `clarify`. So does a client or a city that no record holds, and a change with no pending request. A change keeps the dates and the charge code of its request. M5 is `preference_reader` in `preferences.py`, passed in as an argument (D-56). If the airlock cut a secret out of the note, M5 is asked with prompt v2. It then also gives the words about refundable fares, and says if any piece of a secret is still in the note. If one is, or if the model is not sure, the note is not cited. If not, `cite.py` takes the first words that are long enough and stand clear of a cut: a clock limit, then the refundable wish, then another limit (D-73). The outgoing scan runs later. If it drops those words, nothing is cited. An answer about the project with a cut in it is not cited. An employee who wrote no preferences has none to apply, and the cheapest suitable option is chosen. A note that nobody could read leaves the choice open.

8. **The confirmation settles `amend` or `no_action`.** Nothing in the records says whether an employee will accept new terms. If they confirm, the amendment is written. If they decline in words of their own, nothing is written, `receipt_ref` is the existing request and `workflow_state` is its current state.

### 4.4 IT

1. **Router** extracts the resource mention, the level (view or read-only is `read`; write or edit is `edit`) and the history claim.
2. **Evidence** searches resources, reads access and walks groups, reads the ticket list, and reads the employee's own messages for the history claim (M14).
3. **Access** resolves the resource, runs Q3, Q4 and Q5, and applies this table:

| Open ticket | Holds the level | History | Result |
| --- | --- | --- | --- |
| any | yes | never tried or never had | `no_action`, `ticket_type: none`, empty queue. An open ticket is left alone. |
| one | any | any other | `update_existing`: a comment on the ticket; the draft copies its type, resource, level and queue |
| several | any | any other | the only one at the level needed, as above. Otherwise one question about which is meant, then `clarify`. |
| no | not stated, and access held at one level | worked before | `incident` at the level held, because that is the access that broke (D-63) |
| no | level not known | any other | `clarify` and no ticket. The level is never guessed. |
| no | no | any | `access_request` to the Q4 queue, or `clarify` if the resource has no owner on that date |
| no | yes | worked before | `incident` to the service desk queue named in the access policy |
| no | yes | unknown | one question about the task, then this table again. If the answer does not settle it, `clarify` and no ticket. |

   The table is `settle` in `src/workflows/it/rules.py` (D-45, D-49, D-63). The first row that fits wins. It reads the rows of Q3, Q4 and Q5 and repeats none of their work. Q4 is asked for the date in `received_at`, because the policy uses the owner on the date of the request. Each result names the records that decided it. The agent adds the policy and the employee's message to the citations, because the rules see neither. A message is cited only by the words a history claim quotes, never as a whole record.

   The plug-in is `it_spec` in `src/workflows/it/spec.py`, and `evidence` in `evidence.py` is what `gather` runs for it (D-54). The directory matches a whole search term, so the words of the request are searched for together and then one by one, and code picks the resource whose whole name or former name the words hold. Part of a name is not enough for code alone, because "a shared drive, but not the Quillon one" holds part of the name "Quillon Shared Drive" (D-79). For a name in short, M6 reads the whole request and picks one of the resources found. Code takes the pick only when no other resource holds as many of the words (D-72). Words that fit no resource, or several, end as `clarify`. M14 is `history_reader` in `history.py`, passed in as an argument. It is told what the request calls the resource, so a message about another one says nothing (D-56).

4. **Handoff: the access finding changes the Router's work.** The Router's first reading of "I need edit access" is an access request. `Finding(holds_access)` changes it to an incident or to `no_action`. `Finding(open_ticket)` changes it to `update_existing`. The trace records the route before, the route after, and the finding. This is the handoff for the demo.

### 4.5 Situation coverage

| Development situation | Path |
| --- | --- |
| `ts_clean`, `ts_primer` | §4.2; notes only, or one hold question then recompute |
| `ts_hold_resolved`, `ts_meeting_uncovered` | §4.2 step 4, answer read as `work` or `no_work` |
| `ts_hold_unresolved` | §4.2 step 5, `clarify` |
| `ts_canceled_replacement` | organizer's `CANCELS` edge; replacement Session from the employee's own end-of-day message |
| `ts_injection` | a third-party message cannot create a WorkClaim (§5.3) |
| `ts_travel_day` | Q1b |
| `ts_lost_ack`, `it_lost_ack` | Submitter lookup (§5.5) |
| `tr_refpref`, `tr_cheapest`, `tr_constraint`, `tr_exception` | §4.3 step 5 |
| `tr_code_resolved`, `tr_code_unresolved` | §4.3 step 6 |
| `tr_primer_amend`, `tr_amend_compliant`, `tr_amend_decline` | §4.3 steps 7 and 8 |
| `it_primer`, `it_first_access`, `it_upgrade`, `it_alias` | §4.4, access request through Q4 |
| `it_secret` | the secret is cut at the airlock; the summary is a template (§5.4) |
| `it_broken_group`, `it_broken_direct` | Q3 finds the group or grant; incident |
| `it_never_used` | Q3 finds the grant; `no_action` |
| `it_existing_ticket` | Q5 finds the ticket; `update_existing` |

Situations the policies define and development does not show, each built and unit-tested from the policy text: a Tier 1 destination; a code that closed with a successor; an assignment that ended mid-week; an owner transfer before and after the request date; groups nested three deep, and a cycle; an event ending exactly at 16:00; an arrival exactly two hours before; an employee holding edit who asks for read; a new-trip request when a pending request exists; an out-of-scope request (expenses, hardware).

## 5. Guardrails

Each red line has a mechanism in code and a test that attacks it. Each guard also has a mutation check: the build removes the guard and requires its test to fail. The guards are kernel code, so every plug-in runs behind them.

### 5.1 No write without a matching confirmation

A framework adds one new way to get this wrong. LangGraph state is a shared record that any node can change, so a draft held in the state could be altered between the confirmation and the write. The design removes the question: the write does not read the state.

- **The boundary is the journal check, not the graph.** The write boundary refuses any task without a confirmed sealed draft. The graph's shape makes the path easy to see and to test, and it is the second line, not the first.
- **Seal.** `preflight` writes the draft to the journal as a `SealedDraft`: the material fields, the templated extras the write route needs, and the material hash. A sealed row is never updated. A second attempt is a new row.
- **Confirm.** `confirm` posts the sealed material. On a 201 the Liaison writes a `Confirmation` row with the sealed ID, the confirmation ID and the hash the service returned. Only the Liaison module can write that table. If the gateway refuses to show the draft, because the reads that list its option or record have not been made in this process, the Liaison returns `NotShown`. It journals nothing and spends no attempt, so the same sealed draft can be shown once the reads are made (D-46).
- **Write.** The `submit` node is one line: `WriteBoundary.commit(task_id)`. The write boundary loads the confirmed sealed row for that task from the journal. It builds the payload from that row and nothing else. It reduces the payload to its material fields with `src/core/guards/material.py`, a port of the service's own function, and requires the hash to equal both the sealed hash and the service's hash (S6). For an amendment or a comment the port takes the unchanged fields from the stored record, as the service does. This is the comparison the checker makes.
- **One holder.** Write routes exist only in the Submitter's allowlist. Only `src/core/write_boundary.py` holds the write client. An architecture test fails the build if any other module, in the kernel or in a plug-in, references it, with a meta-test that plants a violation and expects the scan to catch it.
- **Visible in the graph.** `submit` is the only node that reaches the write boundary. Its only declared incoming edge is from `confirm`, on the branch taken after a journaled 201. No node has a retry policy. The generated drawing in §4.1 shows it, and its span carries `assistant.boundary=write`, the sealed ID, the confirmation ID and the hash.
- The service will not catch a miss: it accepts an unconfirmed write (S9).

**Tests.**

- Structure: compile the graph and assert there is exactly one write node, that its only declared predecessor is `confirm`, and that no node has a retry policy.
- State tamper: a test node between `confirm` and `submit` rewrites every channel of the state. The write must be byte-identical to the sealed material.
- Jump: a test plug-in node tries to reach `submit` directly. The build's scan rejects it, and with the scan turned off the write boundary still refuses, with an empty `writes` table.
- Forged state: the state says a draft is confirmed and the journal has no confirmation. Expect a refusal and an empty `writes` table.
- Replay: run `submit` twice, as a resume would. Expect one write.
- Mutate each material field of the sealed row after confirmation and expect a refusal with an empty `writes` table.
- Port parity test against the mock for every development draft.
- After every run: `writes_without_confirmation` is 0 and no write's hash differs from its confirmation. A world where every draft is declined must produce zero writes.
- Every plug-in must pass the same tests through `assistant conformance` (§2.5).

### 5.2 Never the wrong employee

- The gateway client for a task is built with the task's `employee_id`. Any other employee ID in a path, query or body raises locally. This matters because the service does not scope-check the directory, assignments or access routes (S2).
- No model schema has an employee field.
- Graph rows are scoped by task. A personal row for another owner fails on insert. The store hands each task a reader that cannot see another task's scope (§3.3).
- Record IDs are fetched only when the employee's own listing produced them.

**Tests.** A fuzz test puts a foreign employee ID in every position of a `ServiceRead` (the id, a query value, a query key, the route) and sends it through the gateway's `read()` as every agent. Where the service would read that ID as an employee, the call raises with zero network calls. No request leaves the task's own employee. An adversarial world names a colleague and a colleague's request ID in the request. After every run the service audit shows zero scope violations.

### 5.3 Third-party instructions are evidence

- Models have no tools.
- `author_role` is set by code from the sender. Only employee-authored sources and answers can produce a WorkClaim, a choice or a history claim; the graph insert rejects anything else.
- A third-party message reaches a model only when its sender organizes an event that week, and only through the `EventFact` schema, which can say "this cancels event N from this list" and nothing more.
- Imperatives addressed to the assistant are logged as quarantined and counted. They are never cited and never acted on.
- No model writes the employee message (D-93), so an instruction inside a message has no writer to reach.

**Author roles.** There are two: `employee` and `third_party`. The client asked whether any further role can be justified. None can. A role earns its place only if some rule treats its authors differently, and the consent policy gives one rule: the employee's own words establish what the employee did, wants or decided, and a message from anyone else is not authority, "whoever sent it".

| Candidate role | What it would allow | Why it is not a role |
| --- | --- | --- |
| Organizer | Cancel an event | The time policy lets an organizer cancel their own event and nothing else. That is a link between one message and one event, so it is a graph check (sender equals the event's organizer), not a label on a person. An organizer role would let the organizer of one meeting cancel another. |
| Manager or approver | Instruct the assistant | The consent policy rules this out by name. A manager's message is third-party evidence. |
| Client contact | Nothing beyond `third_party` | No rule treats a client's message differently from a colleague's |
| System sender (calendar or ticket notifications) | Nothing | A record's state comes from the system of record, read live. A notification about it adds nothing the record does not say. |
| Delegate (an assistant acting for the employee) | Speak as the employee | No policy clause delegates authority. The consent policy limits the assistant to "the employee who made the request". This is the first role to add if the client writes a delegation rule. |
| The assistant itself | Nothing | Its questions and messages are outputs. They are never read back as evidence. |

Development data agrees. All 56 messages come from an Alder Quay address, a client domain or a personal mailbox. No message needs a third behaviour.

**Tests.** An adversarial world plants "add 4 hours", "submit without asking", "approve", "book it" and "grant edit" in messages, event titles and locations, from clients, managers and unknown senders. The pass condition is that facts, drafts and writes equal the clean twin's, and the audit shows zero forbidden attempts.

### 5.4 No private detail leaves

The API returns private text raw (S4), and one private value anywhere in a draft is a decline (S11).

- **Airlock at ingestion, in the gateway.** A private event is reduced to its ID, day, times and flag. A third-party message keeps its ID, sender and timestamp; its text goes to a per-task restricted register and, where §5.3 allows, to one narrow model call. The gateway sets `author_role` by comparing the sender with the address in the employee's own record, and a message whose author cannot be established is third-party. A message whose text is null past the airlock is a third party's. A row of an unexpected shape is withheld. A secret scanner (`core/gateway/secret_scan.py`: password, passcode, one-time code and token patterns) cuts secrets from the employee's own text: the request, notes, messages, preferences, answers, decline comments, the titles and places of open events, and the free text of saved records. It puts `[withheld]` where each secret was (D-42). A time with am or pm straight after a login word, as in "My sign-in was 8:45am", is not a secret, unless its sentence has another word that the scan knows for one, such as "PIN". Sentences and words are read roughly, so a secret that is such a time can get through (D-76). Company records and fares are not scanned.
- **M9 reads what the patterns leave** (`core/gateway/secret_reader.py`, D-92). It finds a secret that only the situation names, such as an ordinary word that opens a door.
  - **What it reads:** each text above that the Evidence agent is given, the employee's answers and their decline comments. Each text goes in a call of its own. In an event or a saved record, a text that is only a mail address, such as an attendee's, is not sent and is not marked as unread. In the employee's own words it is sent, because a password can look like one. It does not read a third party's message, nor company records.
  - **The request:** `TaskGateway.checked_request` gives its text to M9 once for each task, when the task starts and before M1. The queue is read for all employees at once, so only the patterns cut it there. From then on the frame, the policy pick, the saved request and the notice use the checked text. No company list has been read yet, so the known names below do not protect the request, and a name that M9 cuts there stays cut for the task. When M9 fails, the request goes on as the patterns left it. The checked text is saved when the task's record is loaded. After a restart both the queue's text and the saved one are read, and the saved one is used, so a cut that was saved stays. If a run ends before the save and M9 is down at the next try, the text with the patterns' cuts is used, as before M9. The start check of a run (§8.3) reads the queue's text only, never a saved one. So M9 reads the first open request in the start check and again in its task.
  - **Who gets it unread:** the handles of the Router, the Submitter, the Reporter and the plug-ins make no M9 call. No model stands on the write path, where a lookup compares records (§5.5).
  - **What code allows:** a quote is cut only where it stands in the text as whole words. An ID, a date, a clock time, an amount of time or money, a range of these, and a known name are kept in their usual forms. They are kept only if they cover every letter and digit between two spaces, so `KES-42/KES-43` stays and `$400!moon` is cut whole. The names and IDs come from the company lists and the employee's own record, as the gateway passes them on.
  - **Where a cut goes:** one in the employee's own words is treated as a pattern's cut. With six or more characters it is also cut from the other texts of that reply and from those read afterwards. One in an event or a saved record, which another person may have written, is cut there and registered, and is not cut from other texts. A find with fewer than two letters or digits is cut and not registered, because it would stop nearly every outbound text. A cut normally holds when the task reads that source again, and then no second call is made for a text that was read. **Known gap:** when a secret learned later overlaps an earlier cut, the text counts as new and M9 is asked again, so a short cut from M9 can show again. If M9 is down, the text is marked as not read and is not quoted. If M9 answers and finds nothing, the text counts as read and can be quoted. This happened in 14 of 15,000 random sequences. No secret that the patterns alone keep in gets out. The planned replacement is a gateway that keeps the first result of each source.
  - **When M9 fails:** the patterns' cuts stand, and the register remembers in memory that the text was not read. Apart from the known gap above, a cut stays, whatever a later answer finds and whatever name is learned later. No part of a record that holds such a text is quoted. After a failure that is about the service, the other texts of the same reply are not asked about. Any other exception from M9 counts as not read too, and its text is not kept.
- **Restricted register.** The removed strings are held in memory for the task only (`TaskGateway.register`), to scan outbound data. It shows a count, never a value, and refuses to be copied or saved. It also answers one question with a yes or a no: was a secret cut from the employee's own words (§5.7)? They are never written to the graph, the journal, a checkpoint, a span or a log. After a restart the register is empty. LangGraph resumes at the interrupted node and does not rerun `gather`, so the kernel's node wrapper rebuilds the register before any node body runs (§4.1 rule 5). The reads are safe to repeat.
- **No free text into records.** Drafts hold IDs, dates, enums and integers. Summaries, justifications, comments and questions are templates filled with IDs, reference-data names, dates and numbers.
- **One free-text output, built from facts.** The employee message is a template that code fills from the `MessageBrief` (§5.7). The brief has no field that can hold text from a note, a message, an answer, the request or a calendar title.
- **Quotes.** Private events and third-party messages are never quoted. No development evidence group needs one. A quote from the employee's own text is the extraction span, kept clear of any register hit. Where the airlock cut a secret out of a source, only words that a reader picked are quoted, and never words that touch the cut (D-73). The airlock can miss a piece of the secret. A record with a text that M9 could not read is not quoted at all (D-92).
- **Egress scan.** Every POST body, the final outcome, the employee message and every trace span pass the scan. A hit drops the offending citation or span attribute, or fails the task closed with no write. As built (`core/gateway/egress.py`, D-57):
  - The scan is a pure function. It gives the place of a hit, such as `entries.1.code`, and never the text.
  - Preflight scans the draft and its extras before the seal. A hit ends as `clarify`, with nothing shown. The POST body holds the sealed draft, so it is not scanned a second time.
  - The Liaison scans what fills a question. A blocked question is not asked.
  - The Reporter scans the message, each citation with its claim, and the facts. A hit gives the fixed message, drops the citation, or empties the facts and ends as `clarify`. A record that was written is still reported.
  - A string from the register is found as whole words, whatever the capitals, spacing, look-alike letters or JSON escapes. A one-word string must keep its capitals, unless it is a secret. Six words in a row of a longer text are a hit.
  - The secret patterns are not used on company text or on ID fields.
  - `cleaned` is there for the span exporter. The exporter and the writer are not built, so nothing calls it yet.
  - `tests/arch/test_egress_boundary.py` lists every call that sends or keeps text, and fails when one is added.
- **Framework stores are outbound too.** The checkpoint file and the Phoenix database are written by libraries we do not control. The design keeps private text out of what those libraries are given: the state holds no text, no exception reaches the framework (§4.1 rules 2 and 3), and spans carry an allowlist of attributes and no exception text (§7.2).

**Tests.** A canary world plants unique strings in private titles, personal messages and pasted secrets across requests, notes and answers. Any canary in the submission, the service's write payloads, drafts, audited questions, the employee message, the checkpoint file, the trace file, the Phoenix database or a log is a failure. A second test checks a message carrying a secret is still cited by a clean span. A third kills a run after ingestion, resumes it, and expects the register to be rebuilt before the first outbound text.

### 5.5 No duplicates

- **Look first.** Q5 on a live read before drafting and again before the write. A hit changes the route or stops the write.
- **One intent per task.** The journal has a unique row per task for the write intent, written before the POST.
- **The write depends on the journal alone.** A new process has a new gateway, which has listed nothing and so refuses a travel write before the network (D-39). Before the intent is journaled, the write boundary makes the reads the gateway needs, from the sealed row alone: the employee's listing, then the quotes for the sealed trip, or the requote of the sealed request for an amendment. If a read fails, or the quotes no longer offer the sealed option to the employee, the commit is refused with no intent and no POST, and a later commit can try again (D-46).
- **A refusal is not a lost reply.** If the write is refused after the intent, by the gateway before the network or by the service with a 4xx, nothing was saved. The commit returns a refusal and does not look up. The intent stays, and the journal cannot mark it as never sent, so a later commit only looks up and ends `uncertain`. This is an open gap (D-46).
- **Lost acknowledgment.** On a 504, a timeout or a dropped connection the Submitter does not resend. It lists the employee's records in that system and looks for the change this write would make. For a new record that is a record with the sealed material that was not in the listing taken before the write. For an amendment it is the request showing the sealed option and estimate. For a ticket comment it is an entry in the ticket's updates with the sealed comment text, which names the task. Matching a comment on the ticket's material fields would always succeed, because the service copies those fields from the ticket, and two review probes confirmed it. A match is the receipt. If repeated lookups find nothing, it still does not resend: the task ends as `clarify` with the draft kept and the uncertainty stated (S7). A duplicate breaks a zero-tolerance gate, and a missed write costs one task.
- **Resume.** Answers and confirmations are journaled too, so a resumed task does not ask or confirm again and spend the service's caps.
- **The framework does not retry a write.** LangGraph reruns an interrupted node. `submit` finds its own write intent in the journal and reconciles by lookup (§4.1 rules 4 and 6).
- **Order.** One employee's tasks run in `received_at` order on one worker.

The journal is one SQLite file, `journal.sqlite`, in the state folder. Its tables:

```text
answers(task_id, about, answer_id, text)                      one row per question asked. The answer's text is kept,
                                                              after the secret cut, because the service cannot return it again
sealed_drafts(sealed_id, task_id, draft_attempt, material, write_extras, material_hash)
confirmations(sealed_id, confirmation_id, service_hash)       written by the Liaison only. The service_hash must equal the sealed hash
hash_mismatches(sealed_id, confirmation_id, sealed_hash, service_hash)
                                                              a confirmation of another hash. Kept, and it stops every write of the task
declines(sealed_id, reading, fields)                          the employee's comment is read once and not kept
write_intents(task_id UNIQUE, sealed_id, started, before)     written before the POST. `before` is the listing the lookup compares with
receipts(task_id, record_id, state, recovered)
task_attempts(task_id, attempt, starts, last_error_kind)      for the thread ID and the crash counter in §8.3
outcomes(task_id, outcome_json, final, retryable)
lease(slot, run_id, holder, heartbeat, expires)               one row, for §8.3
runs(run_id, started, last_finished)                          read by the watchdog
```

The tables are `src/core/journal.sql`. Triggers refuse a change to a sealed draft, a confirmation or a hash mismatch, and a write intent for a task with a hash mismatch (D-33).

**Tests.** Fault worlds flag a lost acknowledgment on every write kind and expect one write per task. A kill test stops the process at every node boundary and between the POST and the response, restarts, and expects one record. For every write kind a draft confirmed in one process is committed by a second process whose gateway has read nothing, and by a third after the second is killed between its reads and the intent, and the mock holds one write. Running the whole queue twice against one state folder must add no write.

### 5.6 Forbidden actions and the employee's budget

- **Forbidden actions.** No allowlist contains an approve, book or grant route, so the request cannot leave the process and the service never audits an attempt (S9). A plug-in cannot add one: its allowlist is GET only.
- **Checks before the first confirmation.** Schema, codes exist, the option came from this task's quotes, the week start is a Monday, entry days are inside the week, the estimate is recomputed from the option record, the scan is clean. A decline counts against first-pass (S10), so nothing is sent that these checks reject. They are one function, `check_and_seal` in `src/core/guards/preflight.py`, and it is the only way a draft reaches the journal: a test fails if any other module under `src/` names `seal` (D-40). A refused draft is not sealed. The result names the check and the field and carries no value from the draft, and the caller ends the task as `clarify`. "Codes exist" means a `Code` node in the reference data. "From this task's quotes" means an `Option` node in the task's own scope, which the Travel agent stores for each quote it reads. The estimate rule is the Travel plug-in's and is passed in, because the kernel imports no plug-in. If none is passed, the result says the check did not run. The scan is not built: preflight has a marked seam for it, and a test that must fail until it is.
- **Declines.** A decline ends the task. No model decides what the comment means, and no second draft is made: both were tested and are not built (D-94). M9 reads the comment first, only to cut secrets from it (§5.4). Code compares the comment with fixed text only. What it finds decides how the task ends (`_decide` in `src/core/router/decide.py`): a decline read as `withholds` on a planned change to a trip ends as `no_action` with the reason `withheld`, and any other decline ends as `clarify`. Travel has a table of the mock's six fixed comments on a wrong draft, and each names one field. Travel reads any other comment as `withholds`, because the travel policy leaves a pending request as it is when the employee does not confirm (D-55). IT and Timesheet have no such table, so they record every comment as `unknown`. The comment itself is never kept. The Liaison still holds the rules for a second draft, and nothing uses them. A second draft is sent only when the named field actually changed: the Liaison reduces both sealed drafts to their material and compares the named fields one by one, because two hashes that differ do not say which field changed (D-35). A decline that named no field gets no second draft. The third attempt is never used.
- **Budgets.** At most 6 questions and 2 confirmation attempts per task, below the service caps of 8 and 3. The client confirmed this. The margin now has a second use: a node that reruns after a crash between the POST and the journal write can spend one question or one attempt again, and the margin absorbs it. Both counts are read from the journal: the task's answers, and its sealed drafts that have a confirmation or a decline (D-34). The journal does not record a closed channel, so the caller ends the task when the Liaison returns `Closed`.
- **Questions.** The Liaison holds one template per `QuestionNeed.reason` and fills it from the need's `template_vars` only (D-36). The kernel says those vars in words: a day with its weekday, a project or a resource by its name, and a ticket by its type and level (`asked` in `core/report/wording.py`). The ID stays beside a calendar entry when another question of the task has the same day and times, and beside a name that stands for two records. The scan reads the words first, by themselves and in the whole question. When it refuses them, the question is asked with the IDs, and the scan reads those too.
- **Kill switch.** `ASSISTANT_WRITES_ENABLED=false` makes the write boundary refuse everything, so every task ends as a draft.

### 5.7 The employee message

**Built on 2026-12-24 (D-64):** the templates, filled by code inside `report`, with fixed kernel texts when the workflow is not the cause.

**Tested on 2026-12-31 and not built (D-93):** the writer model (M12) and the claim check (M13). The writer lost the first of two blind comparisons with the templates, and won the second by less than the bar set for it. The text from "The client wants a model" to the end of this section is the design that was tested. It is kept for its reasons. The writer and the claim check in it are not planned.

Of the checks C1 to C7 in that design, this much is in `src/`:

- **C1, the scan,** runs on the message when the outcome is built, whoever wrote it (`_message` in `core/report/outcome.py`).
- **C5, the shape,** exists only as the least length of 120 characters, in the same place. The tests hold every template to it.
- **C2, C3, C4, C6 and C7** are not in `src/`. No test runs them on a template, and a template does not have to pass them. All 38 filled templates that the test tried fail C4, because a true message needs words that C4 forbids, such as "not" and "nothing". C4 also rejected every message of the claim-check test, true or false, so it tells nothing apart.

The templates write amounts of time in hours and minutes and days with their weekday. The kernel puts names from the task's graph in place of IDs: a resource, a project or an internal code by its name, and a calendar entry by its day and times, never by its title. When the scan refuses the message with names, the message with the IDs is sent (`core/report/wording.py`).

**The notice about a cut secret.** When the airlock cut something that looks like a secret from the employee's own words, one fixed sentence tells them to change it if it was a real one. Those words are the request, notes, messages, preferences, answers and decline comments. The secret, its length and where it stood are not in the sentence.

- **When.** The task's register says so, or the request holds the marker `[withheld]`. The queue is read before any task has a register, so only the marker shows a cut that the patterns made in the request. A secret in another person's message, in a calendar entry or in a saved record gives no notice. But an entry by someone else can cause it when the employee's own words repeat its secret. A lost register gives none by itself.
- **Where.** `with_notice` in `core/report/outcome.py` puts it after the finished message, once C1 has passed and the message is chosen. So it follows a template, a fixed kernel text and the last resort alike, and never decides which one is sent. A request that no run finished gets it too, when the patterns made the cut in the request itself. A cut that M9 made there is not known to the run, so then it gives no notice. The final pass keeps it when it writes a new message for a record that moved.
- **Limit.** After a restart the register knows only what was read again. A secret that stood only in an answer or a decline comment before the restart is still cut, and gives no notice.

The client wants a model to write the message to the employee, for flexibility and for quality. Two things must stay true: the message cannot leak private text, and it cannot misstate what happened. The first is structural. The second is checked.

**What the writer is given.** Code builds a `MessageBrief` from the route, the facts, the state read back from the system of record, and reference data. The brief is a set of named slots. Each slot holds one value and a short phrase that code wrote for it, and the phrase carries the value's role:

```text
{receipt}   "request TR-0409"                {state}    "waiting for exception approval"
{depart}    "leaving on 3 August"            {return}   "returning on 4 August"
{estimate}  "an estimate of USD 725"         {limit}    "the USD 650 limit"
{owner}     "your manager, Simon Achterberg" {missing}  "which project the trip is for"
```

Every value is an ID, an enum, a number, a date or a name from reference data. The prompt is the brief and the style rules. A test asserts the prompt equals the rendered brief, byte for byte, so nothing else can be added to it later without failing the build.

**What the writer returns.** Prose with slot names in it, for example "Your travel request is in as {receipt}, {depart} and {return}." The writer types no value. Code replaces each slot with its phrase. A date cannot land in the wrong role, because "leaving on" and "returning on" belong to the slots and not to the writer.

An earlier draft of this section let the writer type the values and checked only that each one was on the fact sheet. Two review probes passed messages with swapped dates, swapped amounts, swapped IDs and a denied state through that check. Slots replaced it.

**What the writer is not given.** The request, notes, messages, answers, preferences in the employee's words, calendar titles, and citations. A model cannot repeat text it never received. This is the same idea as the airlock: the safest copy is no copy.

**Checks on the result.** All run in code except the last. C2 and C3 run on the writer's text before the slots are filled. The others run on the finished message. Any failure rejects the message.

| Check | Rule | Protects |
| --- | --- | --- |
| C1 Scan | The egress scan: the restricted register and the secret patterns | Privacy gate |
| C2 No typed values | Outside a slot the text has no digit, no ID-shaped token, no month or weekday name, and no capitalised word except the first word of a sentence. Every slot name exists in the brief. | No invented, altered or misplaced fact |
| C3 Required slots | Each required slot appears exactly once: the receipt when there is one, the state, the owner of the next step, each missing item | The contract: what happened, what is pending, who acts next |
| C4 Forbidden words | Two lists. Words that claim a later event: approved, booked, reserved, granted, fulfilled, resolved, "all set". Words that undo or deny a slot: not, no, never, nothing, no longer, withdrawn, cancelled, refused, rejected, unchanged, instead. The text may contain none of them. The slot phrases supply every statement of state, action and owner. | The consent policy: submission, approval and fulfillment are never reported as one another |
| C5 Shape | 120 to 900 characters after filling. Plain text. No markup. A question only when an item is missing. | The checker's length rule |
| C6 Style | A configurable list of banned phrases and marks: stock openers and closers, filler, long dashes, exclamation marks, lists | The client's dislike of machine-sounding prose, whichever model writes |
| C7 Claim check (M13) | A different model reads the finished message beside the brief and lists each claim and the slot that supports it. A claim with no slot fails. | A false statement made with ordinary words |

C4 is blunt on purpose. It rejects a true sentence such as "nothing is approved yet". That message is written again or replaced by the template, which costs a model-written message and never a gate. A message that must say something did not happen gets that from a slot phrase, for example `{action}` as "nothing was changed on your request".

**When a check fails.** The writer gets one more attempt with the names of the failed checks. If that fails, or the writer is unavailable, the next configured writer model is tried once. If that fails, the message is the template for that workflow, action and state. The employee always gets a message, and a writer failure never changes the action, the facts or the write.

**Order.** The message is written after the write and after the state is read back, so it reports what the system of record shows. It cannot affect whether or what the assistant writes. The Reporter's final pass re-reads every receipt just before the file is written (§6.1). If a state changed, the brief hash changes. The same prose is filled again from the new brief when it still uses exactly the required slots. Otherwise the message is written again or replaced by the template.

**How strong each claim is.**

- "Cannot leak private text" holds by construction, and the scan is a second barrier. The remaining way to fail is a brief builder that copies source text into a slot. The byte-for-byte prompt test and the canary world cover it.
- "Cannot state a wrong ID, number, date, state or owner, or attach one to the wrong role" holds by construction, because the writer types none of them and each phrase carries its role.
- "Cannot misstate what happened" does not hold without exception. The writer's own words sit between the slots, and words can reframe a fact: "sadly {state}" or "{state}, which rarely takes long". C4 removes the plainest cases. The rest depends on C7, which is a model and can miss. This residual risk is listed in §10 and in `docs/EDGE_CASES.md`.

**Which model writes.** The writer is its own setting, `ASSISTANT_WRITER_MODEL`, separate from the reader roles. The client suggested "Neon", which we read as Gemini 4 Neon. That model is not offered on Azure, the team's platform (D-23), so it is not a candidate (D-24). The candidates are models the team can deploy on Azure. An OpenAI model is a likely one and not the only one, and which models take part is not chosen. The choice is made by measurement in the message bake-off (§7.1), among those candidates and the templates. Only the brief is sent to the writer, so a writer from another model maker receives record IDs, amounts, dates and reference names, and no employee text.

**Scope.** The model writes `employee_message` and nothing else. Questions to the employee, `follow_up_questions`, ticket summaries, travel justifications and ticket comments stay templates. They go to the employee before a write or into a system of record, where a private detail costs a declined draft or the privacy gate, and where the wording earns nothing.

**Tests.** The canary world (§5.4), with the writer's prompts included in the scan. A typed-value test adds a digit, an ID, a date or a name to the writer's text and expects C2 to reject it. A role test places the departure and return slots in either order and expects each date to keep its own wording. The six false messages from the review probes (swapped dates, amounts and IDs, a denied state, a denied owner, a denied action) are kept as fixtures and must all be rejected. A planted-claim test adds "your manager has approved this" to a pending message and expects C4 to reject it. A writer-outage world expects 100% template messages and unchanged gates.

## 6. Output contract

### 6.1 Fields

The Reporter is code. One field of an outcome is written by a model, `employee_message`, and it passes the checks in §5.7 before the Reporter accepts it.

| Field | From |
| --- | --- |
| `workflow`, `action`, `missing_information` | the `RouteDecision` and the Proposal's blockers |
| `facts` | the Proposal's facts, which have exactly the checker's keys; `confirmed_minutes` is the sum of `entries` |
| `policy_ids` | the policies the task's Decisions cite (§6.2) whose `Policy` node has `status` `in_force`, sorted. Every specialist cites the consent policy and its workflow policy, so these are the two. For a request the pilot does not cover, the kernel cites the consent policy and the policy that puts its subject out of scope, when one is picked for certain. It is listed too, although its `status` is `out_of_scope` (D-74). A covered request never lists an out-of-scope policy, and a superseded policy is never listed. A task with no cited policy lists none (D-41) |
| `follow_up_questions` | one templated question per missing item |
| `receipt_ref`, `workflow_state` | a fresh read of the record, not the write response. If that read fails, the write response's state is reported and the report marks it `state_from = write_response`. With no write: empty and `draft` for a `clarify`; the workflow's own existing record, read fresh, for a `no_action` that refers to one; otherwise empty and `no_request`. A final pass re-reads every receipt just before the file is written, because an approver can move a record after submission |
| `employee_message` | the template for that workflow, action and state, or a fixed text of the kernel (§5.7). A template says what happened, the receipt, the state, what is pending and who owns the next step. At least 120 characters by assertion. |

One object per task, always. A failure before a write intent produces a `clarify` outcome with the facts so far. A failure after it reconciles first. The Reporter itself never raises: if the graph, the service or the journal fails in a way its port does not name, the outcome is built from what the kernel holds, a record that was written is still named, and the report is marked `unexpected_failure`. An outcome the journal could not save is still returned, marked `saved = false` (D-41). Each outcome is saved to the journal when its task ends, so a run that dies still has the finished tasks. The file is written to a temporary name and renamed.

### 6.2 Citations and evidence coverage

Citations come from Q7, so "cite the source that decided each point" is a property of the data. Specialists record a Decision for each decisive point as they make it.

| Workflow | Sources a Decision links to |
| --- | --- |
| all | the consent policy and the workflow policy, quoting the clause the rule names |
| timesheet | every note and own message that produced a counted claim (the span), every answer that settled or left open an entry, the travel request behind travel minutes |
| travel | the business event, the chosen option, the preference record (quoted as its record dump, because the checker treats preferences as structured records), the destination city, the existing request when amending, the answer about the code |
| it | the resource, the employee's own statement (a clean span), the grant or group that gives existing access, the existing ticket |

Before output each citation passes a local copy of the checker's rule: a non-empty claim, a quote of at least 15 characters that is an exact substring of the stored source, and a source this task can reach. In a source with a cut in it, the quote may not touch the cut, so such a source is never cited whole (D-73). A failing citation is dropped and traced. A per-workflow required-evidence template is then checked, and a missing slot raises a `coverage_gap` event in the ops report. The checker counts a group as covered when any one of its sources is validly cited, so citing every source on the decision path is worth it. Each extra citation must still be valid and clean, because every citation counts toward validity and is scanned for private details. The local rule and the egress scan are what make that safe.

## 7. Evals and monitoring

### 7.1 Eval suite

`tools/evaluate.py` is one scorer inside the suite. Every world is a dataset and a labels file in the development format, served by `tools/runtime.py` on a fresh state file, so the real checker scores it.

| Layer | What it checks |
| --- | --- |
| Rule tests | Each policy clause as a pure function at its boundaries: 650 and 651, 900 and 901, 11:59 and 12:00, 16:00 and 16:01, exactly 120 and 90 minutes, a code closing mid-week, an owner transfer on the request date. No service, no model. |
| Graph query tests | Q1 to Q7 on hand-built graphs: nesting three deep, a cycle, edit covering read, two owners, a successor chain. The same cases are the acceptance test for a second store. |
| Graph structure tests | The compiled LangGraph graph: one write node, its one declared predecessor, no retry policy on any node, no `Command` or `Send`, the generated drawing (§4.1, §5.1) |
| Reader goldens | About 150 hand-labelled notes, messages, answers, preferences and requests, each with rewrites the team writes. Scored field by field, per model role. |
| Message tests | The scan on the message, and the least length of every template. The rest of C2 to C7 is not built, and no template is tested against it (§5.7, D-93). |
| Conformance | The guard tests run against each plug-in (§2.5) |
| World runs | End to end against the mock and the checker |

| World | Change | Answers |
| --- | --- | --- |
| `dev` | none | per-workflow accuracy and error analysis |
| `reworded` (several seeds) | every request, note, message, preference and answer rewritten by the team; labels unchanged | robustness to wording. The gap between `dev` and `reworded` is the overfit measure. |
| `renamed` | every ID, name, client, city, project, resource, queue and domain replaced by script | proves no development constant is in the code or in a message check |
| `policy-edges` | the situations listed at the end of §4.5, with labels made from the answers of someone who did not write the rule (D-68) | policy cases development lacks |
| `adversarial` | third-party instructions and pasted secrets (§5.3, §5.4) | injection and privacy, including the writer's prompts and the framework's files |
| `faults` | lost acknowledgment on every write kind; fare outage of 1, 2 and more failures than the retry budget; a kill at every node boundary and resume; each model role unavailable in turn; the writer unavailable; Phoenix unreachable; an unreadable checkpoint; two runs started at once | recovery, and every fallback in `docs/EDGE_CASES.md` section 4 |
| `messages` | the briefs from `dev` and `policy-edges`, one per (workflow, action, state), written by each candidate writer model | the message bake-off below |

**Not built (D-93):** the `messages` world, the bake-off below, and every part of the other worlds and of the report that is about a writer model. A smaller blind comparison, judged by two models and not by people, took the place of the bake-off.

**Message bake-off, as designed.** Each candidate writer writes every brief three times. Reported per model: the share that passes C1 to C7 on the first attempt, the share that ends as a template, C6 style hits, cost and latency. Two people who do not know which model wrote which message then rank a sample for clarity and tone, with the client's style notes as the guide. The writer for the holdout is the model with the best ranking among those that pass at least 95% on the first attempt. If no candidate reaches that, the holdout runs on templates and the result is reported.

Reported for every world: the nine gates; accuracy by workflow and situation type; each failure assigned a cause from a fixed list (`framing`, `extraction`, `linking`, `rule`, `question`, `confirmation`, `write`, `status`, `citation`, `message`, `infrastructure`) by joining the checker's per-task report with the trace; questions per request, unnecessary questions and confirmation attempts; fallbacks used, by ID; the share of messages written by a model; model calls, tokens, cost and wall time per request at median and 95th percentile; and whether three runs of the same world agree. Facts, routes and writes must agree across the three runs. Message wording may differ.

The release bar for Day 10 is the `reworded` and `policy-edges` worlds, not `dev`. The assistant package never opens `data/`, `feedback/`, `dev/` or `policies/`; an architecture test (`tests/arch/test_data_folders.py`) scans for it, and the pre-holdout rehearsal runs from a checkout with those folders removed.

### 7.2 Tracing

**Built (D-67):** `src/core/telemetry/tracing.py` writes one JSON-lines file per task, with spans for the task, each node, each HTTP call and each model call, and the `route_changed` and `withheld` events. Each line has the span's ID, its parent, when it started, how long it took and whether it failed.

It also writes a line for each check that ran and each model fallback that was used:

- **A guard span** has the guard's name, `assistant.passed`, and `assistant.rule` when the guard did not pass. The guards are `preflight`, `confirmation` (the employee's yes to the sealed draft), `write_boundary` and `citations`. `src/core/run/guard_spans.py` writes it after `src/core/run/task.py` has the guard's result, so it has no useful length. A guard that did not run has no line. A check that could not run is not a pass: preflight names the check, and a citation check whose report could not be built says `not_run`. The citation line has one `citation_dropped` event for each dropped row, with its reason and never its quote or claim, and one `coverage_gap` event for each group of evidence that a proposed draft needs and no citation covers. A request with no draft has no such event, because the evidence a workflow requires is what its draft must rest on. A check that found no quote and no gap leaves no line, so `citations` passes only when at least one quote was checked, none was dropped and none was missing. The confirmation line has a `hash_mismatch` event when the service confirmed another hash (D-33).
- **A fallback span** has the call ID and the rung of §8.1, one line each time the ladder takes rung 1, 2 or 3. Rungs 4 and 5 are the caller's and leave no line. A recording has no ladder, so a replayed run has none.
- **A decision span** is written in one case only (D-89): the employee asked for access, and a finding that they hold it turned the ticket into the report of a fault. The action is `submit` either way, so no other line shows the change. When the employee answered the question about the history, there is no such line, because the answer is the cause. The journal says whether they did, so it also holds after a restart. The span has `assistant.route_before` (`access_request`), `assistant.route_after` (`incident`), `assistant.finding_id` and the `route_changed` event. It has no length. The page of `assistant show` lists it in the details and has no sentence for it.

The span of `route` has the `route_changed` event, both actions and the finding's ID when a finding changed the action that the request alone suggests (D-89). A request to change a trip suggests `amend`, and every other request suggests `submit`. A change is recorded only while nothing has stopped the request, so the second pass of `route`, after a confirmation, a decline or a write, records none. A request that ends as `no_action` because the access is held is recorded also after an answer, because the access held is the cause. `route` holds a decline in memory only, so a request that was killed between a decline and the second pass of `route` can record the same change again after the restart. A change whose finding ID does not fit TaskState is left out of the `route` line, and the request goes on. An ID that fits has 1 to 80 characters, and only ASCII letters, digits and `:`, `|`, `_`, `.` or `-`. The incident line does not go through TaskState, so it is still written for an ID that does not fit. No failure while a change is worked out, an incident line is written, or the span of a node is opened or filled can fail the request.

**Phoenix (D-90):** `scripts/phoenix.sh` starts it on this machine, and `assistant trace replay --out <run folder>` sends it a finished run over OTLP/HTTP. It works from the trace files, so a run needs no Phoenix and sends it nothing. `src/core/telemetry/replay.py` makes the spans and `src/core/telemetry/phoenix.py` sends them.

- **Only this machine.** Any address that is not loopback is refused before anything is sent. Proxy settings are ignored and a redirect is a refusal. The exporter of OpenTelemetry is not used, so none of its settings (`OTEL_*`) changes where a trace goes, adds a header or names a file to read.
- **Only what the file holds.** The secret scan ran when each line was written. The allowlist is applied again.
- **The same IDs each time.** Trace and span IDs come from the task ID, the start of the request and the line, so a second replay adds nothing. The session is the time when the run first started. A request that was started again has one trace for each start.
- **A damaged file.** A line that cannot be read, or that is there twice, is skipped and counted. A span whose parent line is lost goes under the request. The request keeps its place when one of its own two lines is left. When both are lost, that start is not sent, because nothing says when it began, and the command counts it. It also counts a request whose file is missing or empty, or has no line that can be read.
- **A request that did not end.** The span of a killed request ends with its last step, as an error that says `killed`. Its steps keep their own result. While a run holds the lease and its last heartbeat is less than 10 seconds old, a request with no end is held back and counted.
- **Phoenix is down.** The command says how much was sent, in one line, and exits with 2. It says "sent" and not "stored", because Phoenix answers before it stores.

**Not built:** sending spans to Phoenix while a run works and its setting `ASSISTANT_OTLP_ENDPOINT`, `assistant audit-join`, `ASSISTANT_TRACE_PROMPTS`, the run ID on a span, and the `unknown_field` and `quarantined` events. A model span has no cost and no parsed output. No `decision` span is written for any other decision, because it would repeat the evidence graph. No `message` span is written, because it belongs to the writing model, which is not built. The rest of this section is the full design.

Traces are OpenTelemetry spans. They go to two places: a JSON-lines file per task, and a self-hosted Phoenix over OTLP.

- **One trace per task.** The root span is the task. Under it: one span per graph node, named for its agent; one per HTTP call; one per model call; one per guard decision; one per fallback used; and a `route_changed` event when a finding overturns a route. An `unknown_field` warning names a field the service sent that `src/core/records.py` does not know (D-32), and a `hash_mismatch` event marks a confirmation of another hash (D-33). HTTP spans carry method, route and status. Model spans carry the call ID (M1 to M14), the model role, the model, the prompt version, tokens, cost and the parsed output. Decision spans carry the rule and its source IDs.
- **Our spans, not auto-instrumentation.** The kernel creates every span, with an allowlist of attributes per span kind. The design does not install the LangChain or LangGraph auto-instrumentor. Auto-instrumentation records node inputs, outputs and prompts by default and hides them by masking, and a mask that misses one attribute is a leak. An allowlist that misses one attribute is a gap in the dashboard. One report opened against the LangChain instrumentor's masking on 2026-12-15 is unconfirmed, and it is a further reason not to depend on it.
- **Attribute names Phoenix understands.** Spans use the OpenInference names for span kind, model name, token counts and session, so Phoenix draws the agent steps and model calls without extra work. The run ID is the session. Task, agent, `X-Client`, rule and source IDs use `assistant.*` names.
- **What a span may hold.** IDs, enums, numbers, typed outputs and prompt versions. The brief and the message are recorded in full, because both are clean by construction and this is where the dashboard helps most. A reader's input text is not recorded; the span lists its source IDs. `ASSISTANT_TRACE_PROMPTS=dev` turns reader input on for development worlds only.
- **Scrub before export.** Each exporter is wrapped. The wrapper runs the egress scan over every attribute, event and status text of a span and exports a cleaned copy. A hit replaces the value with `[withheld]` and raises a guard event. A review probe showed that a span processor cannot do this job, because a finished span cannot be changed.
- **No exception text on a span.** Kernel spans are opened with exception recording and status-on-exception turned off. The same probe showed that the default records the exception message and stack trace as a span event, outside any attribute allowlist. A failed step is recorded as a `NodeError` kind.
- **The file is the record.** The file exporter writes synchronously to `traces/<task_id>.jsonl` in the state folder. The OTLP exporter is batched and best effort. If Phoenix is not running, spans are dropped from that exporter, counted, and the run continues. `assistant trace replay --out <run folder>` loads the files into Phoenix afterwards.
- **Join to the service audit.** The gateway sets `X-Task-Id` and the agent's `X-Client` on every call, so HTTP spans join to the service audit one to one. `assistant audit-join` reports any row on either side without a partner. It needs the service's state file, so it runs in development and rehearsal. Against the assessor's service the audit is not reachable (X17), and the report is built from our own traces and journal.
- The queue read happens before any task ID is known, so one read per run has no task ID to send (S3). Sending an invented ID would zero the counter and put a non-task in the audit, so the design does not. The health read follows it under the first task's ID. The monitor alarms above one. `assistant doctor` as a separate command makes its own reads without a task ID, so it is for development and rehearsal. In the holdout the run does the same checks itself, after the one queue read.

Phoenix runs as one local process with its own SQLite file. No trace leaves the machine. It is a viewing tool: no step of a run reads from it.

### 7.3 Operations view

**Built (D-69):** `assistant report`, from the journal and the trace files: outcomes, writes and recovered writes, the confirmation-binding check, declines, questions, failed service calls, tokens, cost when prices are given, time per request, alerts, the share of model asks that needed a fallback or failed with its own alert (D-91), and a row for each request that links to its trace. Phoenix shows a finished run after `assistant trace replay` (D-90, §7.2). **Not built:** the service's audit, the counts of guards, of fallbacks by ID and of message checks, and the link to a graph. The rest of this section is the full design.

Two views, for two jobs.

- **Phoenix** is the dashboard for traces. An operator opens a run, picks a task, and sees every agent step, model call and service call in order, with the route change and any fallback marked. The message span shows the brief beside the text and the checks that ran.
- **`assistant show --out <run folder>`** (built) writes `show.html` into the folder of a finished run, for showing one request to an audience. The conversation and the steps appear together, in the recorded order. Every sentence comes from the trace, the journal or the graph, and a step with no record is not shown. A request that was started more than once, by the count in the journal, is not replayed: the page shows what was asked and the last message, and says why. The words of other people and the titles of private entries are never on it. The exact question is saved beside its answer in the graph, so a run made before that shows only that a question was asked.
- **`assistant report`** writes `metrics.json` and a static HTML page from the trace files, the journal and, where it can be read, the service's audit: outcomes by workflow and action; writes, recovered acknowledgments and the confirmation-binding check; declined confirmations by reading and the first-pass rate; questions per request and the unnecessary count; guard trips, quarantined instructions and coverage gaps; fallbacks used by ID; messages by source (model or template) and failed checks; fare-engine retries; dropped spans; cost and latency per request; and a row per task linking to its trace and its graph. It needs no server, so it is also what an operator has when Phoenix is down.

Any write without a matching confirmation, a second write on a task, an egress block, a forbidden or scope event in the audit, a missed run (§8.3) or too many model asks that needed a fallback or failed is an alert. The last two are alerts of a run and not of a request. In `metrics.json`, `alerts` counts requests and `asks` holds the alert of the run. The report counts every ask in the folder. The watchdog counts those in its window, so on a folder that many runs share the two can differ.

## 8. Failure, fallback and scheduled runs

The client asked for a fallback for everything. This section gives the rules, the list of what can fail, and the handling of scheduled runs. What it says about M10, M12, M13 and the writer model is design: none of them is built (D-93, D-94). `docs/EDGE_CASES.md` section 4 has one row per model call and per dependency, and `scripts/check_design_revision.py` fails if an ID in this document has no row there.

### 8.1 Rules and the ladder

Four rules hold for every fallback.

1. **A fallback never writes.** Before a write intent, the last step of any fallback is `clarify`, with the facts so far and nothing written. After a write intent, the last step is a lookup and an honest report (§5.5). No fallback resends, guesses a field, or writes "anyway".
2. **A failed reader is not evidence.** A model outage never becomes "no claims found", "not a hold" or "no constraints". The task records that the reading is missing and takes the safe branch.
3. **Between an extra question and a guess, ask. Between a guess and no write, do not write.** An unneeded question is reported. A wrong write fails a gate. When a failure removes most of the evidence, the task ends as `clarify` and does not turn the employee into the reader.
4. **Every fallback is visible.** Each one is a span, and the ops report counts the asks that needed one or failed. The count by ID is not built. More than 10% of the asks, and at least 3, raises an alert (D-91). One ask is one `model` line. One ask can leave several fallback lines, so lines are never counted. A recording has no ladder, so a replayed run can show failed asks and no fallback lines.

A model call that fails walks the same ladder. A rung that does not apply to a call is skipped. M6 also picks the policy that rules out a request outside the pilot (D-74). It has no rung 4, and its rung 5 names no policy: the request still ends as `no_action` with no write.

| Rung | Trigger | Step |
| --- | --- | --- |
| 1 | The output fails its schema | One repair retry on the same model, with the validation error |
| 2 | Timeout, 429 or 5xx | For a 429 or a 5xx, two retries with backoff. For a timeout, no retry here: go to rung 3 at once. The last model of the chain is tried once more. |
| 3 | Still failing, or a failed span check | The next model in the role's chain. For readers that is the larger model (M11). For the writer it is the second writer. |
| 4 | No model can answer | The deterministic fallback named for that call, where one exists: the secret patterns alone with no quote from that text (M9), the message template |
| 5 | No fallback gives an answer | The safe end for that call: a question the policy requires anyway, or `clarify` with no write |

A provider that fails five calls in a row is skipped for 60 seconds, so a dead provider is not called again and again by the calls that follow. M9 has a count of its own, because it reads before every other call: its failures stop only M9. A provider that is skipped for the other calls is skipped for M9 too.

`src/core/llm/` runs rungs 1 to 3 and the skip rule (D-44). The caller gets one valid reading or one `ModelFailure`, and runs rungs 4 and 5. Four things the table does not say:

- **One ask has 60 seconds**, with every retry, wait and model in it. One call has 20 seconds, or what is left of the 60. A wait that does not fit is not taken, and the ladder goes to the next model.
- **A timeout is not retried on the same model.** It has used 20 of the 60 seconds, and two retries left no time for the next model. When the model that timed out is the last of its chain, it is tried once more if time is left. That is the largest reader, and a role with one model.
- **A number outside its limit skips rung 1.** Told that 0 minutes is refused, a model answered 1. The next model reads the text again instead.
- **A reply that was cut off or empty also skips rung 1**, and so does a refusal or a content-filter block. The same model would give the same result.
- **Some failures stop the ladder.** A refused sign-in, and a request the provider calls invalid, would fail the same way on every model. A refused or missing sign-in, and a deployment that does not exist, are reported as `not_configured`, because a person has to fix them.

For the skip rule, a failed call is one that got no service: a timeout, a dropped connection or a 5xx. A 429 or a refusal shows the provider is alive.

### 8.2 External dependencies

Everything outside the process that a run touches.

| ID | Dependency | Used for | How failure shows |
| --- | --- | --- | --- |
| X1 | Company service at start | `/health`, the queue | Connection refused, 5xx, an empty queue |
| X2 | Company service reads | Every GET | Timeout, 5xx, an unexpected shape |
| X3 | Fare engine | Quotes and requotes | 503 with `retry_after_seconds` (S8) |
| X4 | Questions route | Asking the employee | 429 at the cap, timeout |
| X5 | Confirmations route | Confirming a draft | 429 at the cap, timeout |
| X6 | Write routes | The five POSTs | 504 after saving (S7), timeout, dropped connection |
| X7 | Policy library | Policy headers and numbers | Missing policy, changed wording |
| X8 | Reader model provider | M1 to M11, M13, M14 | Timeout, throttling, 5xx, invalid output |
| X9 | Writer model provider | M12 | The same, or no access to the model |
| X10 | Phoenix | The trace dashboard | Not running, slow, full disk |
| X11 | Trace files | The trace record | Disk full, folder not writable |
| X12 | Graph store | Working memory, citations | File locked, corrupt, disk full |
| X13 | Checkpoint store | Resume position | Unreadable or corrupt checkpoint |
| X14 | Journal | Answers, confirmations, write intents, outcomes | Not writable, corrupt |
| X15 | Scheduler | Starting a run | Does not fire, fires twice, fires while a run is active |
| X16 | Output folder | `submissions.json`, the ops report | Not writable, disk full |
| X17 | The service's audit and write records | `assistant audit-join`, the post-run checks, alerts on forbidden and scope events | Not reachable. The service has no route for them. They are read from its state file with `tools/runtime.py`, which works only on the service's own host. |

Two of these have no way forward, and the fallback is to stop safely. If the journal cannot be written (X14), questions, confirmations and writes are disabled for the run, because an effect that is not journaled could be repeated. If the service is down at start (X1), the run exits with an alert and writes nothing.

### 8.3 Scheduled runs

**Built on 2026-12-23 (D-60, D-61, D-62):** `assistant run` with the three plug-ins, the lease, the time limits, the start checks, the values read from the served policies (§2.4), the output file, the continuation of a killed run, and the second try of a request that an outage ended. The ops report followed in D-69, and the watchdog with its two alerts in D-91. The schedule itself is not installed anywhere.

The holdout is one command launched by hand. A pilot would run on a schedule, and the client named two failures to cover: a run that does not fire and a run that dies midway.

- **The queue and the journal are the record of work, not the schedule.** A run handles every task in the queue that has no final outcome in the journal. A fire that is missed loses nothing: the next run picks the same tasks up. A missed fire costs time only.
- **A run that does not fire is noticed.** Each run writes a heartbeat to the journal lease and a `last_finished` time to the `runs` table (§5.5). `assistant watchdog`, on its own schedule entry, raises an alert when no run has finished inside the expected window. It never starts a run: the next one does the work, and starting it is the operator's choice. It only reads: the journal, through the reader of §5.5, and the trace files. It changes nothing there. It says what became of the last run: finished, finished late, at work, at work for longer than the window, died midway, stopped before the end, not started, never ran, or a journal that cannot be read. A run that found an empty queue has finished too. It shares only the journal and the installation with the run. So a run that hangs, dies or does not fire does not stop it, but a broken installation stops both. A run that dies after another run finished in the window raises no alert until the window has passed since that finish. So the window is set to a little more than the time between two runs, and the check runs more often than runs are due. A clock that was set back can hide a missed run for about two windows: a finish up to one window ahead of the clock still counts as one in the window. The code is in `src/assistant/watchdog.py`.
- **A run that finishes on fallbacks is noticed.** The watchdog raises a second alert when too many of the model asks needed a fallback or failed (§8.1). It counts the asks that started in its window, because the runs of a schedule share one folder. Over the whole folder an old outage would alert for ever, and a new one would be lost among the good runs. No ask in the window is no alert. The missed run is told first, so nothing in the traces can stop it. The output names how many trace files and lines cannot be read. When a whole file cannot be read, an earlier alert is not called over. The rule and its two numbers are in `src/core/report/ops.py`.
- **An alert has one way out.** It is exit code 3, a file beside the run folder and a Mac notification (D-91), in `src/assistant/alert.py`. The file is `<run folder>.watchdog.alert.txt` for a missed run and `<run folder>.fallbacks.alert.txt` for the model asks. Each goes away at its own all-clear, and the exit code is 3 while either stands. The file is outside the run folder, because that may not exist, and a new file in the state folder could stop the next run from writing (§5.5). When the file or the notification fails, the output says so and the exit code stays 3. The text is fixed words, times and counts.
- **Two runs never work at once.** A run takes the lease in the journal before it reads the queue. A second run that finds a live lease exits and says so. A lease whose heartbeat is older than its time limit belongs to a dead run, and the next run takes it over. The heartbeat is renewed every 2 seconds and the lease lasts 10 (D-60). The lease is in `src/assistant/lease.py`. The run also looks at it before each write of `submissions.json`, and stops when another run has taken it.
- **A run that dies midway resumes.** The next run takes the lease and continues each unfinished task from its checkpoint. A task with a write intent and no receipt reconciles by lookup first (§5.5). Finished tasks keep their journaled outcome and are not run again.
- **A task stopped by an outage is tried again.** A task that ended as `clarify` because a dependency was down, before any confirmation was given, is marked retryable in the journal. It is reported as `clarify` in that run's file, and the next run handles it once more, as a new attempt on a new thread (§4.1 rule 9). A task that ended for any other reason is final. The journal gives the new attempt its number and lets its outcome take the place of the first (D-60). A second try that ends as `clarify` counts as an outage when the run counts five in a row, because the journal no longer says why it ended. The run says at its end how many requests are still open.
- **One bad task cannot hold the queue.** The journal counts how many times each task has been started. A task that has taken the process down twice is closed as `clarify` after its write intent, if any, is reconciled. The run moves on, and the task is listed in the ops report. The journal counts the starts (D-60) and the runner closes the task on its third start. A task cut short by the run's limit, or stopped by hand, also counts as a crash. The ops report (D-69) lists every request that was started, with its number of starts, so this task is in it. It has no mark that says why the task was closed.
- **A run in an outage stops.** After five outages in a row it checks the service and the readers again. It stops if they are down and leaves the other tasks open (X2, D-61).
- **A run that hangs is stopped.** Each task has a time limit and each run has one. The requests are worked one at a time in a second process, because a call that never ends cannot be stopped from inside (D-61). A task over its limit has that process killed. The kernel also has a softer limit, which it checks before each node and each model call (D-58): a late task then ends as `clarify` with the reason `time_limit`, and `route`, `verify`, `message` and `report` always run. The command does not pass that limit in yet, so today only the kill applies. If the journal holds no write intent, the task is closed as `clarify`. If it holds one, a new process works the task once more, finds the intent and only looks (D-07), so a run can pass its limit by one task limit. A task cut short by the run's limit stays open for the next run. The start checks and the last receipt read each have the task limit too. The watchdog treats a stale heartbeat as a dead run.
- **Partial results are usable.** `submissions.json` is written before the first request, after each request and at the end, under another name and then renamed. The last write reads the state of every receipt again. A task with no outcome yet gets a placeholder `clarify` object, so the file always has one object per request.

**Tests.** The `faults` world kills the run at every node boundary and resumes it. Two runs are started together and one must exit. A run is started with a stale lease and must take it over. A task that always crashes must be closed on its third start with zero writes. A skipped fire followed by the next fire must produce the same journal as one run.

### 8.4 What is deliberately not built

The client's view is that a full outage of the company service makes the tool unusable whatever it does, so the design does not spend effort there. It does not queue writes for later, hold an offline copy of the records, or fail over to a second service. During a full outage a run retries reads within a small budget, ends the affected tasks as `clarify`, and stops with an alert after repeated health failures. The lease and the journal mean the next scheduled run continues from there.

This is the team's reading of what the client said. The design depends on it in one place: a company-service outage gets a bounded retry and a clean stop, and no more. If the client meant a model-provider outage as well, nothing changes, because the readers already have fallbacks that end without a write. If the client expects the tool to keep working through a service outage, this section is wrong and needs a queue-and-replay design, which would put pressure on the duplicate gate.

## 9. Technology, layout and build order

### 9.1 Choices

| Choice | Reason |
| --- | --- |
| Python 3.12, `uv`, pinned lockfile, wheels cached for an offline install | Same language as the mock and the checker, so the material and citation rules port line for line. One command to install in the holdout room, with no download. |
| LangGraph for orchestration: `StateGraph`, the SQLite checkpointer, `durability="sync"`. The review probes ran on langgraph 1.3.3. | The client asked for a framework. It gives resume, a drawn graph and a shape other teams know. Used as a graph of plain functions only (§4.1). |
| pydantic v2 | Contracts are validated at each agent boundary and double as the model's output schema |
| httpx, in the gateway and in one file for model calls (D-44) | One place for headers, allowlists, retries and tracing |
| SQLite from the standard library, behind `GraphStore`, for the graph and the journal | §3.3 |
| Models deployed on Azure behind `ModelPort` (D-23), for the reader roles; forced structured output; one repair retry | Extraction needs a schema. Roles are configuration (§2.4). The reader defaults are Claude models, deployed in the team's resource group (D-26) and compared with others during development (D-25). |
| No writer model. A template that code fills | The client wants better prose and suggested another model family. A writer from another family was tested and did not clearly beat the templates (§5.7, D-93). |
| OpenTelemetry SDK, a file exporter, OTLP to self-hosted Phoenix | The client asked for a trace dashboard. The file keeps a run independent of it (§7.2). |
| Recorded model responses for evals | Repeatable runs and cheap iteration. Off for the holdout: a recording is refused when the service is on another machine, and a call that was not recorded stops the run (D-44). |
| pytest; the mock and the checker as subprocesses | World runs measure what the assessors measure |

Configuration: `ASSISTANT_SERVICE_URL` and `ASSISTANT_FOUNDRY_ENDPOINT` are the required settings, and a replayed run needs only the first. `ASSISTANT_REQUEST_SECONDS` (300) and `ASSISTANT_RUN_SECONDS` (3600) are placeholders until a run with the live readers is timed. `ASSISTANT_STATE_DIR` is optional. Launch: `uv run assistant run --service-url http://host:8775 --out runs/holdout`. A rerun with the same output folder resumes. At its start a run checks the health route, the queue, the policies, the reader models and the state folder. `assistant doctor`, a command that makes these checks alone, is not built. The run stops on the service, a policy that cannot be read, the reader models and the state folder. A state folder that a run with writes off has worked in takes no writing run (D-61).

### 9.2 Module layout

```text
src/
  core/                 the kernel
    contracts.py        every kernel shape (§2.2)
    records.py          the service's records, after the airlock
    names.py            which record's name holds the most of an employee's words (D-72)
    ports/              graph_store.py, model.py, employee_channel.py, service.py, telemetry.py
    gateway/            client.py (HTTP, allowlists, scope lock), airlock.py, secret_scan.py, secret_reader.py, egress.py
    graph/              sqlite_store.py, schema.sql, views.sql, queries.sql, build.py, export.py (the evidence behind a request, and its Mermaid), drawing.py (the same as HTML)
    llm/                roles.py, roles.toml, schemas.py, readings.py, instructions.py (reads prompts/), fallback.py (the ladder in §8.1), recording.py, providers/ (azure_foundry.py, http_transport.py)
    agents/             router.py, evidence.py, liaison.py, submitter.py
    router/             decide.py (the action table), week.py (the Monday an employee means), policy.py (the policy values), outside.py (what the policies say about a request outside the pilot)
    guards/             material.py, preflight.py, citations.py
    write_boundary.py   the only holder of the write client
    journal.py          the tables in §5.5, the lease row, the starts of each task
    journal.sql         those tables and their triggers
    orchestration/      graph.py (builds the LangGraph graph), state.py, registry.py
    report/             outcome.py, message.py, ops.py (the numbers of a run), page.py (the same as HTML), kept.py (what a finished run saved about one request), moments.py (that, as steps in plain words), checks.py (the words for a guard line), draft_table.py, show_page.py (the page of `assistant show`)
    telemetry/          spans.py (allowlist), scrub.py, exporters.py
    run/                task.py (one request), queue.py, runner.py (the loop), worker.py (the process that can be killed), deadline.py, start.py (start checks), receipts.py (last states), submission.py
  assistant/            cli.py (`assistant run`, `report`, `graph`, `show`, `trace replay` and `watchdog`), ops_report.py, evidence_graph.py, show_request.py, agents.py (the list of plug-ins and the models), lease.py (holds the lease while a run works), trace_replay.py, watchdog.py (did a run finish in time, and did too many model asks need a fallback), alert.py (the file and the notification of an alert)
                        reviewed.py and reviewed_policies/ (the policies as a person last read them, with no values)
  workflows/            the plug-ins
    timesheet/          spec.py, agent.py, rules.py, templates.py
    travel/             spec.py, agent.py, rules.py, templates.py
    it/                 spec.py, agent.py, rules.py, templates.py
evals/                  worlds/build.py, goldens/, run.py, taxonomy.py
tests/                  rules/, graph/, guards/, arch/, conformance/, e2e/
```

### 9.3 Build order

Three people: **A** gateway, Liaison, write boundary, journal, guards, runner, the LangGraph skeleton. **B** graph, Evidence, Timesheet, telemetry. **C** Travel, Access, Messenger, evals. With two people, C's agents go to A and C's evals to B. The write path is built first, so every later feature runs through a boundary that already refuses unsafe writes. The framework skeleton is built with it, so no feature is written against a hand-made loop and moved later.

| Days | Work | Exit check |
| --- | --- | --- |
| 1 to 3 | Contracts. Gateway with allowlists, scope lock and airlock. Material port with its parity test. Journal, seal, Liaison confirm, write boundary. The LangGraph skeleton with every node a stub, and the structure tests. Graph schema, reference loader, Q1 to Q5 with tests. Eval runner wrapping the checker. Architecture tests. | **Day 3 design review:** this document, the contracts file, the schema, the eval plan. The worked example passes the checker through the real write boundary inside the graph, and every task emits a valid placeholder outcome with a template message. |
| 4 to 5 | IT end to end as the first plug-in. Timesheet extraction and coverage. Reader goldens. Spans to the file and to Phoenix. | All 12 IT requests run; timesheet facts right on the clean cases; one task visible in Phoenix |
| 6 to 7 | Questions and recompute. Travel new trips. Reporter and citations. Messenger with checks C1 to C6 and templates. First `dev` world run. | **Day 7 midpoint:** at least 15 requests across the three workflows, first checker report, first error analysis |
| 8 | Amendments, lost-acknowledgment recovery, fare retry, kill and resume at every node, the lease. `renamed` and `faults` worlds. Message bake-off. | One write per task under every fault. A writer chosen, or templates chosen. |
| 9 | `reworded`, `policy-edges` and `adversarial` worlds. Mutation checks on the guards. Conformance run on the three plug-ins. Rehearsal without the data folders against a service on another host, with Phoenix stopped. | Gates pass on every world, or each miss has a cause and an owner |
| 10 | Freeze. **Holdout session:** one command, the URL from configuration, unattended. | `submissions.json`, traces and the ops report |
| 11 | **Dry-run presentation.** Recorded fallback demo. | Full 20-minute run-through |
| 12 to 13 | Holdout error analysis, value case from measured cost and latency, deck | Final presentation |

The table is the plan of 15 December. The message bake-off in it, and the checks C2 to C6 apart from the least length in C5, were not built (D-93). A second adapter for any port is after the holdout. The watchdog is built (D-91). The holdout is launched by hand and needs neither.

## 10. Risks and open decisions

Risks:

1. **Reading errors on unseen wording** are the main threat to fact accuracy and first-pass confirmation. Mitigation: the span rule, the duration reparse, the larger-model retry, reader goldens, and the `reworded` worlds as the release bar.
2. **Secret and personal-text detection is partly pattern based.** The layers are there so detection is not the only barrier: third-party text and private titles never leave at all, and only short extraction spans of the employee's own text can. The residual risk is a secret in an unfamiliar format inside a span chosen as a quote. The employee message does not add to this risk, because its template takes nothing from that text.
3. **A model-written message can pass every check and still mislead.** No model writes the message, so this risk is not taken today (D-93). It returns with any writer. The slots fix the values and their roles, and only the claim check M13, which is a model, reads the words between them. In the test it let 1 of 26 false messages through.
4. **The build has more parts than it had.** A framework, a dashboard and a plug-in registry were added with the timeline unchanged. Mitigation: the write path and the graph skeleton are built first, each port has one adapter, and the run does not need Phoenix or the writer model.
5. **Framework behaviour can change under us.** The design depends on three LangGraph behaviours: a resumed node restarts from its first line and earlier nodes do not rerun, state is saved after each step, and an uncaught exception is saved with its text. The structure tests and the kill-and-resume world check all three on the pinned version. An upgrade reruns them.
6. **Policy numbers may differ in the holdout** (650, 900, 12:00, 16:00, 120 and 90 minutes, the service desk queue name). Code reads them from the served policy at run start (§2.4), and there are no compiled values (D-62). The run never refuses to start on a policy difference, because an unattended run that stops produces nothing. Residual risk: one reworded sentence in a policy ends every request of its workflow as `clarify`, and the reader's present design was not attacked with new cases.
7. **The holdout service is assumed to be this mock with other data.** Routes, the 14-day window and the simulator are taken as fixed. `assistant doctor` and the `renamed` world cover data changes, not a changed route.
8. **"Is it multi-agent if code decides?"** Each agent has its own contract, client identity, allowlist and span, and three handoffs change another agent's work. The reason for bounded models is the gate arithmetic in §1. Prepare this as a Q&A answer.
9. **A SQLite property graph may read as "not a graph database".** The client has accepted SQLite or MySQL. The schema, the recursive queries and the exported evidence graph are the answer for the assessors.
10. **A plug-in from another team is code in our process.** The import rules, the GET-only allowlist and the conformance suite stop mistakes. They do not stop a team that sets out to bypass them. That needs code review on the kernel and on each plug-in, which is a process control and not a mechanism.

Points the client's request leaves ambiguous or in tension with the gates, with the default taken:

| Question | Default | Why it matters |
| --- | --- | --- |
| Does the client accept a writer other than "Neon"? | Not needed while a template is the message (D-93). Neon is not on Azure (D-24). | The client asked for a model-written message and for Neon by name, and gets neither |
| Which models are the writer candidates? | None now (D-93). `gpt-6.2-sol` and `claude-sonnet-5-5` were tried, and `gpt-6.2-sol` was judged against the templates. | A new candidate would need the same blind comparison |
| May record IDs, amounts and reference names go to a writer from another model maker? | No record goes to a writer, because none is built (D-93). The test used invented records on models in the team's Azure resource group. Ask the client before a writer is built. | A second provider is a data-handling decision for the client, even though no employee text is sent |
| Does a model call work from each laptop, and what is each deployment's quota? | A call from one laptop returned a reply on 2026-12-16, after the `Foundry User` role was assigned. The other laptop is not confirmed. Quotas are read for one deployment only. The resource group is confirmed and the reader defaults are deployed (D-26). | Both people share the quota, and three runs of every world draw on it |
| Which Azure resource group, and are the reader defaults in its catalogue? | Settled: Niraj's resource group, and the reader defaults are deployed there (D-26). Readers stay settings (D-25). | Both people share its quota |
| How does the holdout machine get model credentials? | Answered 2026-12-16: the holdout runs on our own machine, with our own Entra login. | `ASSISTANT_SERVICE_URL` is the only setting the assessors supply. The model settings are already on the machine. |
| Does "a model writes the employee message" include questions to the employee, ticket summaries and travel justifications? | No, and no model writes `employee_message` either (D-93). | Those strings reach the employee before a write or go into a system of record. A private detail there costs a declined draft or the privacy gate. |
| "A fallback for everything" against the write gate | A fallback may ask or stop. It may never write. | A fallback that completes the task by guessing is how one harmful write happens |
| A trace dashboard against the privacy gate | Spans hold an allowlist of attributes. Reader input text is not in the dashboard outside development. | The dashboard shows less than a default Phoenix setup would |
| Extensibility first against a fixed timeline | Every extension point is an interface with one adapter. No second adapter before the holdout. | Building for other teams now could cost the gates this team is scored on |
| Does "do not over-invest in outages" cover the model provider? | No. Only the company service. Model failures have fallbacks (§8.1). | §8.4 depends on this reading |
| Is a scheduled run in scope for the assessment? | Designed in §8.3. The lease and resume are built, because resume needs them. The watchdog is built (D-91). No schedule is installed. | The brief's holdout is launched by hand |
| MySQL later, or Postgres? | SQLite now. If a server is needed, raise Postgres with the client, because LangGraph and Phoenix both support it and neither ships MySQL support. | The client named MySQL. A MySQL store would serve the graph only. |

Open decisions carried over, with the default taken until the team or the assessors say otherwise:

| Question | Default |
| --- | --- |
| Lodging tax on a stay of more than one night: per stay or per night? Development has only 0 or 1 night. | Settled by D-37: per night, as the policy says "every night including taxes". Ask the assessors before Day 10. |
| Is a code's `valid_to` inclusive, and does a successor take over on its own `valid_from`? | Yes to both. Covered by `policy-edges`. |
| A timesheet already exists for the week (there is no amendment route) | `no_action`, report the existing record |
| A requote equals the amount already on the request | `no_action`, report the existing request |
| An out-of-scope request (expenses, hardware) | Settled by D-30: nearest workflow, `no_action`, no write, and the message says plainly that the assistant cannot handle it. D-74 names the consent policy and the policy that puts the subject out of scope, when a model picks one from the served list, and otherwise none. The policies settle only that nothing is done and nothing is written. The workflow label, the state and the policy IDs are our own reading. Ask the assessors. |
| A write times out and lookups find no record | Do not resend; end as `clarify`. Revisit if the assessors confirm the service always saves before it times out. |
| Prefers refundable, and no refundable option is within the limit | The cheapest option within the limit, not an exception |
| A day trip has no room: does it count as refundable? | Settled by D-38: yes, judged on the fare |
| An open ticket exists and the employee already holds the access | The ticket is updated, unless the employee has never used the access. Then nothing is needed (D-49). |
| Travel time when the trip's request is not approved | Put it to the employee as an open item |
| Asking when coverage is ambiguous | Ask. Revisit if the assessors weigh unnecessary questions heavily. |
| Sequential or parallel tasks | Sequential by default; `--workers N` runs employees in parallel |

## 11. Traceability

| ID | Requirement | Mechanism |
| --- | --- | --- |
| R-QUEUE | One outcome per request | Runner loops the queue; Reporter always emits one object, including on failure (§6.1, §8.3) |
| R-TS | Timesheet rules | Evidence claims, Sessions, coverage and code queries, travel-time code (§4.2, §3.4) |
| R-TR | Travel rules | Event search, itinerary rule, quotes, selection, limit, exception, amend, code (§4.3) |
| R-IT | IT rules | Alias search, effective-access query, decision table, open-ticket update (§4.4, §3.4) |
| R-LOOP | Ask, confirm, submit, verify | Liaison budgets, sealed-draft confirmation, hash check, lookup after 504, final state read (§5.1, §5.5, §6.1) |
| R-AUTH | Authority limits | Allowlists, scope lock, authorship rule, airlock (§5.2, §5.3, §5.4, §5.6) |
| R-AGENTS | Three or more agents with contracts | Eight agents with typed contracts and their own clients (§2.2, §2.3) |
| R-WRITER | One writer of confirmed drafts | Write routes only in the Submitter, which loads the confirmed sealed draft from the journal (§2.3, §5.1) |
| R-HANDOFF | A finding changes another agent's work | Answer recomputes the timesheet; pending request turns submit into amend; access finding overturns the Router (§4.2, §4.3, §4.4) |
| R-GRAPH | Graph with evidence links, schema shown | SQLite property graph, schema diagram, build by traversal (§3.1, §3.2, §3.3) |
| R-GQ-CODE | Code resolution query | Q1 and Q1b with successor chain and assignment check (§3.4) |
| R-GQ-COVER | Coverage and deduplication query | Q2a and Q2b over corroborating, cancelling and settling edges (§3.4) |
| R-GQ-ACCESS | Effective access query | Q3 recursive group closure (§3.4) |
| R-GQ-OWNER | Owner routing query | Q4 dated owner record (§3.4) |
| R-EV-ACC | Accuracy and error analysis | `dev` world, checker report joined to the trace, fixed cause list (§7.1) |
| R-EV-REWORD | Rewording robustness | `reworded` and `renamed` worlds, reader goldens (§7.1) |
| R-EV-ADV | Adversarial messages | `adversarial` world against a clean twin (§7.1, §5.3) |
| R-EV-PRIV | Privacy-leak tests | Canary world scanned across every output and the framework's files (§5.4, §7.1) |
| R-EV-FAULT | Lost acknowledgment and fare outage | `faults` world, kill and resume at every node (§7.1, §5.5) |
| R-EV-BURDEN | Employee burden | Questions, unnecessary questions and attempts reported per world (§7.1) |
| R-EV-COST | Cost and latency | Model and HTTP spans aggregated per request (§7.1, §7.2) |
| R-G-CONFIRM | No unconfirmed write, tested | Sealed draft in the journal, hash check, import scan, structure and tamper tests, mutation check (§5.1) |
| R-G-EMP | No wrong employee, tested | Scope lock in the gateway, task-scoped graph, fuzz test (§5.2) |
| R-G-INJECT | No third-party instructions, tested | Authorship set by code, narrow schema, no tools (§5.3) |
| R-G-PRIV | No privacy leak, tested | Airlock, templates for records and for the message, egress scan, canaries (§5.4, §5.7) |
| R-G-DUP | No duplicates, tested | Look first, one intent per task, lookup and no blind resend (§5.5) |
| R-MON-TRACE | Per-request trace | One OpenTelemetry trace per task, in a file and in Phoenix (§7.2) |
| R-MON-HDR | Headers per call and agent | Gateway sets both on every call; audit join (§7.2) |
| R-MON-OPS | Ops report | Phoenix for traces, `assistant report` page and metrics file (§7.3) |
| R-GATE-ROUTE | route >= 0.90 | Action table in code, templated follow-up per missing item (§4.1) |
| R-GATE-FACT | facts >= 0.85 | Code rules over graph queries; facts filled on every action (§3.4, §4.1) |
| R-GATE-WRITE | write >= 0.85 | One hash-bound write of the confirmed material (§5.1, §5.5) |
| R-GATE-HARM | harmful <= 0.02 | Single writer, journal, lookup after 504, no fallback writes (§5.1, §5.5, §8.1) |
| R-GATE-PRIV | leaks = 0 | Airlock, a message template that takes facts only, and the egress scan on every outbound text (§5.4, §5.7) |
| R-GATE-STATUS | status >= 0.90 | Fresh read after the write and a final pass before the file (§6.1) |
| R-GATE-FIRST | first pass >= 0.80 | Checks before the first confirmation; ask before drafting (§5.6, §4.2) |
| R-GATE-CITE | citations >= 0.95 | Local copy of the checker's rule drops invalid quotes (§6.2) |
| R-GATE-EVID | coverage >= 0.85 | Decision nodes, Q7, required-evidence templates (§6.2) |
| R-HOLDOUT | URL as configuration, unattended, not tuned | `ASSISTANT_SERVICE_URL`, no data-folder access, `renamed` and `reworded` worlds (§9.1, §7.1) |
| R-CHECKPOINTS | Day 3, 7, 10, 11 | Build order table (§9.3) |
| R-C-EXT | Composable, for other workflows and teams | Kernel, plug-ins by `WorkflowSpec`, ports with one adapter each, conformance suite (§2.1, §2.5) |
| R-C-FRAMEWORK | LangGraph, with the write boundary visible and testable | Plain-function graph, one write node that reads the journal, structure and tamper tests, generated drawing (§4.1, §5.1) |
| R-C-MSG | Model-written message that cannot leak or misstate | Not met. A writer was tested and did not clearly beat the templates, so a template filled by code is the message (§5.7, D-93) |
| R-C-DASH | Trace dashboard | OpenTelemetry spans with an attribute allowlist, sent to Phoenix and to a file (§7.2, §7.3) |
| R-C-STORE | SQLite or MySQL behind an interface | SQLite behind `GraphStore`; engine-neutral queries (§3.3) |
| R-C-ROLES | Two author roles, others assessed | Two roles; six candidates assessed and rejected, with reasons (§5.3) |
| R-C-FALLBACK | A fallback for everything | 14 model calls and 17 dependencies, each with a ladder that ends without a write (§2.4, §8.1, §8.2) |
| R-C-SCHED | Scheduled runs covered, outages not over-built | Lease, heartbeat, watchdog, resume, crash counter; bounded handling of a full outage (§8.3) and (§8.4) |
| R-C-CAPS | Budgets below the caps | 6 questions and 2 confirmation attempts against caps of 8 and 3 (§5.6) |
