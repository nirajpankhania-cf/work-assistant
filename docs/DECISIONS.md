# Decisions

A running log of design decisions for My Work Assistant. The design itself is in [ARCHITECTURE.md](ARCHITECTURE.md).

**How to use this file.** Add a new entry at the bottom with the next number. Do not rewrite an old entry: if a decision is reversed, add a new entry and mark the old one "Superseded by D-nn". Each entry says what we chose, what it replaced, why, what it costs, and what would make us revisit it.

**Revision of 2026-12-15.** The client meeting reversed three entries (D-03, D-06, D-10), confirmed five (D-01 with one exception, D-02, D-04, D-09, D-12) and added one aim: other workflows and teams will build on this. Entries D-13 to D-22 record the changes. The old entries are unchanged apart from a "Superseded by" or "Confirmed by" line. `scripts/check_design_revision.py` fails if an old entry is edited.

**Revision of 2026-12-16.** The team chose Azure as the platform and found that the client's suggested writer model is not offered there. Entries D-23 to D-25 record this. D-26 records the infrastructure design, the Foundry account and the deployments found there the same day; the detail is in [INFRASTRUCTURE.md](INFRASTRUCTURE.md). It was written as D-23 on its own branch and renumbered when the two branches merged, because D-23 was taken. No earlier entry is reversed. On the writer, the team settled that the candidates are not fixed and will be tested; D-26 first named `gpt-6.2-sol` against `claude-sonnet-5-5` and was brought into line with D-24 the same day. D-17 stays open on which model writes, with the candidates narrowed by D-24.

**Status of the evidence.** Nothing is built yet. These are reasoned choices backed by measurements of the mock service (`scripts/check_service_assumptions.py`, facts S1 to S13), not by a comparison of running systems.

Two facts drive most entries:

- **One mistake fails a gate.** One harmful write in a queue of about 44 is 0.023, over the 0.02 limit. The privacy limit is zero leaks.
- **The holdout runs unattended**, with the service URL as the only setting. It runs on our own machine (confirmed 2026-12-16), in a session and against a service we do not control.

| # | Date | Decision | Status |
| --- | --- | --- | --- |
| D-01 | 2026-12-14 | Models read text into typed records; code decides | Accepted. One exception added by D-16 |
| D-02 | 2026-12-14 | SQLite property graph, not Neo4j | Accepted. Confirmed by D-19 |
| D-03 | 2026-12-14 | Plain state machine, not LangGraph | Superseded by D-14 |
| D-04 | 2026-12-14 | Two author roles set by code; private text stripped on the way in | Accepted. Confirmed by D-20 |
| D-05 | 2026-12-14 | One Employee Liaison owns questions and confirmations | Accepted |
| D-06 | 2026-12-14 | Templates for every outbound string, including the employee message | Superseded in part by D-16 |
| D-07 | 2026-12-14 | After a lost acknowledgment: look up, never resend | Accepted |
| D-08 | 2026-12-14 | Policy numbers read from the served policy, compiled values as fallback | Superseded in part by D-62 |
| D-09 | 2026-12-14 | Gateway is the only module that talks to the service | Accepted. Confirmed by D-22 |
| D-10 | 2026-12-14 | JSON-lines trace and a static report, not OpenTelemetry and Langfuse | Superseded by D-18 |
| D-11 | 2026-12-14 | Evals are generated worlds scored by the real checker; release bar is not the dev set | Accepted |
| D-12 | 2026-12-14 | Budgets below the service caps: 6 questions, 2 confirmation attempts | Accepted. Confirmed by the client |
| D-13 | 2026-12-15 | A kernel that owns the protections, workflow plug-ins, and ports | Accepted |
| D-14 | 2026-12-15 | LangGraph runs the steps, as a graph of plain functions | Accepted |
| D-15 | 2026-12-15 | The write reads the journal, not the graph state | Accepted |
| D-16 | 2026-12-15 | A model writes the employee message from a fact sheet; code checks it; a template is the fallback | Superseded by D-93 |
| D-17 | 2026-12-15 | The writer model is its own setting, chosen by a bake-off | Superseded by D-93 |
| D-18 | 2026-12-15 | OpenTelemetry to Phoenix and to a file, with our own spans | Accepted |
| D-19 | 2026-12-15 | SQLite stays, behind a store interface, with engine-neutral queries | Accepted |
| D-20 | 2026-12-15 | Two author roles stay; no further role is justified | Accepted |
| D-21 | 2026-12-15 | Every model call and dependency has a named fallback, and no fallback writes | Accepted |
| D-22 | 2026-12-15 | Scheduled runs get a lease, a heartbeat and resume; a full service outage gets a clean stop | Accepted, depends on our reading of the client |
| D-23 | 2026-12-16 | Azure is the platform, and every model is reached through it | Accepted. Resource group and catalogue settled by D-26 |
| D-24 | 2026-12-16 | Neon is not on Azure; writer candidates come from the Azure catalogue and are tested | Superseded in part by D-93 |
| D-25 | 2026-12-16 | Reader models are compared during development and fixed at the freeze | Provisional |
| D-26 | 2026-12-16 | The Azure catalogue is confirmed; a local profile for the holdout and an Azure profile for the pilot | Accepted, open on Postgres |
| D-27 | 2026-12-16 | A task's graph rows are kept apart twice, in the SQL and in the reader; Q5 is three statements | Accepted by Niraj. The change to the frozen views needs Julian's agreement |
| D-28 | 2026-12-17 | The gateway client is the shared ServiceReader, and `read()` is its only read | Accepted by Niraj. Guard code, so it needs Julian's review |
| D-29 | 2026-12-17 | The shared contracts are frozen; a specialist is a function and TaskState holds plain values | Accepted by Julian and Niraj |
| D-30 | 2026-12-17 | A request the assistant cannot handle writes nothing and says so plainly | Accepted by Julian and Niraj. Two requests in one sentence stays open |
| D-31 | 2026-12-17 | Plug-ins are registered from an explicit list, and the package is installed for the `assistant` command | Accepted by Julian and Niraj. `pyproject.toml` not changed yet |
| D-32 | 2026-12-17 | Records read from the service ignore an unknown field and warn on the trace; what we send stays strict | Accepted by Julian and Niraj |
| D-33 | 2026-12-17 | A confirmation of another hash is kept, and every write of its task is refused | Accepted by Julian and Niraj |
| D-34 | 2026-12-17 | The Liaison counts its budgets from replies in the journal | Chosen by Niraj and built in PR #25. Julian to confirm |
| D-35 | 2026-12-17 | A second draft is shown only when a field the decline named changed in the material | Chosen by Niraj and built in PR #25. Julian to confirm |
| D-36 | 2026-12-17 | Question wording lives in the Liaison, one template per reason | Chosen by Niraj and built in PR #25. The wording is not reviewed yet |
| D-37 | 2026-12-17 | Lodging taxes are counted for every night of a stay | Chosen by Julian. Niraj to confirm |
| D-38 | 2026-12-17 | Five Travel readings where the policy is silent or loose | Chosen by Julian. Niraj to confirm |
| D-39 | 2026-12-17 | The gateway's only POSTs are two handles, and a write is sent once | Chosen by Niraj. Julian to review the guard code |
| D-40 | 2026-12-17 | The checks before the first confirmation are one function, and it is the only way to seal | Chosen by Niraj. Julian to review the guard code |
| D-41 | 2026-12-18 | The Reporter never raises, and its report says where each value came from | Chosen by Niraj. Julian to review |
| D-42 | 2026-12-18 | The airlock cuts a secret with a visible marker, and cuts only the secret | Chosen by Julian. Niraj to confirm |
| D-43 | 2026-12-18 | Code reads a policy's status from its header, and the kernel stores a found resource in the reference scope | Chosen by Niraj. Julian to review |
| D-44 | 2026-12-18 | One ask to a model ends in a valid reading or one failure, inside 60 seconds | Chosen by Julian. Niraj to confirm |
| D-45 | 2026-12-18 | The IT rules are one function over the rows of Q3, Q4 and Q5, and they guess nothing | Chosen by Julian. Niraj to confirm |
| D-46 | 2026-12-18 | The write boundary makes the gateway's reads itself, and a refusal is not a lost reply | Chosen by Niraj. Julian to review |
| D-47 | 2026-12-18 | The action table takes one value for what happened, and a landed write is reported by its sealed draft | Chosen by Julian. Niraj to confirm |
| D-48 | 2026-12-18 | Every stop goes back to `route`, which runs at most twice, and `confirmed` names the planned write too | Chosen by Niraj and Julian |
| D-49 | 2026-12-18 | An open ticket is left alone when the access is held and was never used | Chosen by Niraj and Julian |
| D-50 | 2026-12-18 | The model copies the words of a request, and code builds the frame | Chosen by Julian. Niraj to confirm |
| D-51 | 2026-12-18 | The Timesheet rules are one function on each side of the graph write, and an unsettled week waits | Chosen by Niraj. Julian to review, and to write the expected answers |
| D-52 | 2026-12-18 | The Evidence readers give flat readings, and code sets the author, the source and the day | Chosen by Niraj. Julian reviews it with the pull request. |
| D-53 | 2026-12-18 | The task graph asks the journal before the write, and the wiring holds what the state cannot | Chosen by Niraj |
| D-54 | 2026-12-22 | `gather` runs each workflow's evidence function, and leaves what it found under a known ID | Chosen by Julian, Niraj to confirm |
| D-55 | 2026-12-22 | The Travel plug-in looks for its own event, prices inside the specialist, and reads any other no as a refusal | Built for Julian, Niraj to confirm |
| D-56 | 2026-12-22 | M5 and M14 give flat readings with a quote, and M14 is told which resource the request is about | Built for Julian, Niraj to confirm |
| D-57 | 2026-12-23 | The egress scan matches whole words, and blocks a word that is both private and honest | Built for Julian, Niraj to confirm |
| D-58 | 2026-12-23 | A task has a time limit that is checked between nodes, and the journal says how a restarted task ended | Chosen by Niraj, Julian to review |
| D-59 | 2026-12-23 | The Timesheet plug-in links by code first, keeps each reading, and gives M3 the organizer's text through one narrow way | Chosen by Niraj, Julian to review |
| D-60 | 2026-12-23 | One run holds the lease at a time, and the journal counts the starts of a request | Chosen by Niraj, Julian to review |
| D-61 | 2026-12-23 | `assistant run` is a package with one worker process that can be killed, and each request is run once | Built for Julian, confirmed by Niraj on 2026-12-24 |
| D-62 | 2026-12-23 | Code reads the policy values, and only from a policy that matches a reviewed copy | Chosen by Niraj, Julian agreed on 2026-12-23 |
| D-63 | 2026-12-23 | Code reads three more wordings, and the level of access that broke comes from the record | Chosen by Julian, confirmed by Niraj on 2026-12-24 |
| D-64 | 2026-12-24 | The employee message is a template that the Reporter fills last, and the kernel speaks when the workflow is not the cause | Built for Julian, Niraj to confirm. Confirmed by D-93 |
| D-65 | 2026-12-24 | A larger reader gives a second opinion on an amount that code cannot find | Proposed by Julian, Niraj agreed on 2026-12-24 |
| D-66 | 2026-12-24 | A ticket is written as labels and values, so that a colleague's message does not block it | Chosen by Julian, Niraj to confirm |
| D-67 | 2026-12-24 | One trace file for each request, and no Phoenix | Chosen by Julian, Niraj to confirm |
| D-68 | 2026-12-26 | The `policy-edges` answers come from two sheets, and an unanswered situation is not run | Proposed, for Julian and Niraj to confirm |
| D-69 | 2026-12-26 | `assistant report` reads the files of a run, and says what it does not measure | Proposed, for Julian and Niraj to confirm |
| D-70 | 2026-12-26 | `assistant graph` draws the evidence behind one request from the saved graph | Proposed, for Julian and Niraj to confirm |
| D-71 | 2026-12-29 | For a day with no month the model names the week, and code has to reach the same one | Proposed, for Julian and Niraj to confirm |
| D-72 | 2026-12-30 | For a name in short the model picks the record, and code takes the pick only when no other record fits as well | Proposed, for Julian and Niraj to confirm |
| D-73 | 2026-12-30 | A source with a cut in it is cited only by words that a reader picked | Proposed, for Julian and Niraj to confirm |
| D-74 | 2026-12-30 | A request outside the pilot names the policy that rules it out, and a model picks it | Chosen by Niraj. Julian to confirm |
| D-75 | 2026-12-30 | Two readings may group the same work differently, and code does not confirm clock ranges | Proposed, for Julian and Niraj to confirm |
| D-76 | 2026-12-30 | The secret scan keeps a clock time straight after a login word, and finds more logins | Chosen by Niraj. Julian to confirm |
| D-77 | 2026-12-30 | After one timeout the next model is asked | Chosen by Niraj. Julian to confirm |
| D-78 | 2026-12-30 | "Between 2 and 3 hours" states no amount, and overlapping quotes are not joined | Chosen by Niraj. Julian to confirm |
| D-79 | 2026-12-30 | Part of a resource's name is taken only after the whole request is read | Chosen by Niraj. Julian to confirm |
| D-80 | 2026-12-30 | The employee message says names, days and hours, and falls back to IDs | Chosen by Niraj. Julian to confirm |
| D-81 | 2026-12-30 | The secret scan remembers a secret inside a login, and finds a login after a dash or after "login name" | Chosen by Niraj. Julian to confirm |
| D-82 | 2026-12-30 | The picked policy is saved before it is cited | Chosen by Niraj. Julian to confirm |
| D-83 | 2026-12-30 | The employee is told to change a secret that the assistant cut | Chosen by Niraj. Julian to confirm |
| D-84 | 2026-12-30 | `assistant run --task` works one request, in a folder where none was started | Chosen by Niraj. Julian to confirm |
| D-85 | 2026-12-30 | One page shows a finished request step by step, and it says only what was recorded (2026-12-30) | Chosen by Niraj. Julian to confirm |
| D-86 | 2026-12-30 | The trace says which checks ran and which fallbacks were used | Chosen by Niraj. Julian to confirm |
| D-87 | 2026-12-30 | Questions to the employee say days, names and times, and fall back to IDs | Chosen by Niraj. Julian to confirm |
| D-88 | 2026-12-30 | A request that cannot be told gets a question back, not a refusal | Chosen by Niraj. Julian to confirm |
| D-89 | 2026-12-31 | The trace records when the evidence changes the route | Chosen by Niraj. Julian to confirm |
| D-90 | 2026-12-31 | A finished run can be opened in Phoenix, on this machine only | Chosen by Niraj. Julian to confirm |
| D-91 | 2026-12-31 | The operator is told when no run finished in time, and when too many model asks needed a fallback | Chosen by Niraj. Julian to confirm |
| D-92 | 2026-12-31 | A model reads the employee's texts for the secrets that the patterns miss | Chosen by Niraj. Julian to confirm |
| D-93 | 2026-12-31 | No model writes the employee message. The writer and its claim check were tested and stopped | Chosen by Niraj. Julian to confirm |
| D-94 | 2026-12-31 | No model decides what a decline comment means, and no second draft is made. Both were tested and stopped | Chosen by Niraj. Julian to confirm |

---

## D-01 Models read text into typed records; code decides

- **Chose:** a model may only turn free text into a typed record. Every extracted fact carries an exact quote that code checks against the source. Every reference to a record is a pick from a list a graph query produced. No model holds a tool.
- **Replaced:** specialists whose models read and reasoned their way to a draft.
- **Why:** a model that cannot output an ID, an hour count or an action cannot cause the one wrong write that fails the gate. The same evidence always gives the same draft, so rules can be tested row by row.
- **Cost:** more code to write. Assessors may ask whether this is "really multi-agent"; the answer is seven agents with their own contracts, client names and allowlists, and three handoffs that change another agent's work.
- **Revisit if:** reading errors on reworded requests turn out to be dominated by cases the fixed schemas cannot express.
- **Confirmed by:** D-16 (2026-12-15), with one exception. A model now writes the employee message. It still decides nothing.

## D-02 SQLite property graph, not Neo4j

- **Chose:** two tables (`nodes`, `edges`) in one SQLite file per run, with typed views and recursive queries.
- **Replaced:** Neo4j.
- **Why:**
  - The graph is small: 383 record nodes in development (S13).
  - The one truly graph-shaped query, access through nested groups, is a single recursive query. The published queries run and pass 12 of 12 cases, including a cycle (`scripts/check_graph_queries.py`).
  - Nothing to install, start or authenticate in the holdout room.
  - The same file holds the journal that lets a crashed run resume.
  - Per-request isolation is a scope column we can test.
- **Cost:** assessors may say it is not a graph database. Two queries (existing records, trip charge code) are described in prose and not yet tested.
- **Revisit if:** the assessors require a graph server. The store sits behind one module and the queries port to Cypher; the cost is a server in the holdout room.
- **Confirmed by:** D-19 (2026-12-15). The client accepts SQLite or MySQL and finds Neo4j hard to justify.

## D-03 Plain state machine, not LangGraph

- **Chose:** a hand-written state machine with journaled states.
- **Replaced:** LangGraph.
- **Why:** there are three fixed workflows and five exits. A framework costs learning time and hides the write boundary, which is what assessors ask about.
- **Cost:** we write our own resume and retry logic.
- **Revisit if:** the workflows grow branches we cannot draw on one page.
- **Superseded by:** D-14 (2026-12-15). The client asked for a framework. D-15 answers the concern about the write boundary.

## D-04 Two author roles set by code; private text stripped on the way in

- **Chose:** every note, message and answer is `employee` or `third_party`, decided by comparing the sender with the employee's directory email. Private event titles and third-party message text are removed at the gateway and never stored. Only employee-authored sources can create hours or decisions.
- **Replaced:** five authority labels (`self`, `colleague`, `external`, `calendar`, `personal`) with private items hidden after loading.
- **Why:** only one distinction changes behaviour. The service returns private text raw (S4), and one private value anywhere in a draft is declined (S11), so the safest copy is no copy.
- **Cost:** a third-party message can only ever say "this cancels that event". Anything else useful in it is lost. No development case needs more.
- **Revisit if:** the holdout has facts that only a third-party message carries.
- **Confirmed by:** D-20 (2026-12-15). The client accepts two roles. Six further roles were assessed and none is justified.

## D-05 One Employee Liaison owns questions and confirmations

- **Chose:** one agent holds both the questions route and the confirmations route.
- **Replaced:** a Clarifier that asked and a separate gate that confirmed.
- **Why:** the service caps both per request and counts unnecessary questions and declines against us (S10). One owner makes the budgets enforceable in one place.
- **Cost:** none identified.

## D-06 Templates for every outbound string

- **Chose:** drafts, questions, ticket summaries and the message to the employee are templates filled with IDs, names from reference data, dates and numbers.
- **Replaced:** a model writing the employee message.
- **Why:** the privacy limit is zero, and the checker scores only message length.
- **Cost:** plainer prose. Human reviewers may mark message quality down.
- **Revisit if:** message quality is weighted in the human review. A model could then rewrite the template text, with the egress scan run on its output.
- **Superseded in part by:** D-16 (2026-12-15), for the employee message only. Drafts, questions and ticket text stay templates.

## D-07 After a lost acknowledgment: look up, never resend

- **Chose:** on a 504 or timeout the Submitter lists the employee's records and matches on the material fields. If nothing is found it still does not resend; the task ends as `clarify`.
- **Replaced:** find the record, then retry.
- **Why:** the service saves before returning 504, and a blind resend is a harmful write (S7). A duplicate fails a gate; a missed write costs one task.
- **Cost:** a write that truly never landed is reported as unfinished.
- **Revisit if:** the assessors confirm the service always saves before it times out, or that it never does.

## D-08 Policy numbers read from the served policy

- **Chose:** limits, cut-off times and queue names are read once per run from the policy the service serves, each with a quote. Compiled values are the fallback, and any difference is reported.
- **Replaced:** compiled constants only.
- **Why:** if the holdout policy matches development, nothing changes. If it differs, a compiled value is certainly wrong.
- **Cost:** one more place a reader can err. A reworded clause could be assigned to the wrong parameter.
- **Superseded in part by:** D-62 (2026-12-23). Code reads the values and there is no compiled fallback.

## D-09 Gateway is the only module that talks to the service

- **Chose:** one gateway with a per-agent route allowlist, a lock to the task's employee, an airlock on incoming data, a scan on every outgoing body, and a trace span per call.
- **Replaced:** a service client focused on retry, backoff, circuit breaker and deadline.
- **Why:** the failures that cost gates are wrong calls and leaks, not outages. The service does not check employee scope on several routes (S2) and accepts unconfirmed writes (S9), so we must.
- **Cost:** fare outages get only a bounded retry.
- **Confirmed by:** D-22 (2026-12-15). The client agrees the focus stays on wrong calls and leaks, not outages.

## D-10 JSON-lines trace and a static report

- **Chose:** one trace file per request, a join against the service audit, and a static HTML report.
- **Replaced:** OpenTelemetry with Langfuse or Phoenix, and an SLO panel.
- **Why:** it covers what the brief asks for with nothing to host.
- **Cost:** no live dashboard.
- **Superseded by:** D-18 (2026-12-15). The client wants a trace dashboard. The trace file stays as the record.

## D-11 Evals are generated worlds scored by the real checker

- **Chose:** datasets we generate (reworded, renamed, policy-edge, adversarial, fault) served by the real mock and scored by the real checker. The release bar is the reworded and policy-edge worlds, not the development set.
- **Why:** the holdout uses different wording and data. Passing development proves little.
- **Cost:** the generators are work, and they can only test edge cases we thought of. See [EDGE_CASES.md](EDGE_CASES.md).

## D-12 Budgets below the service caps

- **Chose:** at most 6 questions and 2 confirmation attempts per request. The service allows 8 and 3.
- **Why:** leaves room for a resumed run, and a third attempt rarely changes the answer.
- **Cost:** a request that needs 7 questions ends as `clarify`.
- **Confirmed by:** the client (2026-12-15). D-14 gives the margin a second use: a node that reruns after a crash can spend one question or attempt again.

## D-13 A kernel that owns the protections, workflow plug-ins, and ports

- **Chose:** three layers. The kernel holds the gateway, the airlock, the outbound scan, the journal, the write boundary and the shared agents. Each workflow is a plug-in that registers one `WorkflowSpec`. Everything outside the process sits behind a port with one adapter: the store, the models, the employee channel, telemetry.
- **Replaced:** one package where the three workflows and the protections sat side by side.
- **Why:** the client wants other workflows and teams to build on this. A new workflow must not be able to weaken a gate by accident. A plug-in gets GET routes only, cannot import the write client, and must pass the kernel's guard tests before it loads with writes enabled.
- **Considered:** a shared library that each team copies and adapts. Rejected, because every copy is a new place for the write and privacy rules to drift.
- **Cost:** a registry, a spec format and a conformance suite to build in the same 2.5 weeks. Only one adapter per port is built, so the interfaces are untested against a second one.
- **Revisit if:** a second team's first plug-in shows the spec is the wrong shape. Change the spec then, not before.

## D-14 LangGraph runs the steps, as a graph of plain functions

- **Chose:** one LangGraph `StateGraph` per task. Nodes are plain functions, edges are code conditions, and state holds IDs, enums, dates and numbers. No prebuilt agent, no tool node, no model with bound tools. Checkpoints go to SQLite and are saved before the next step starts.
- **Replaced:** the hand-written state machine of D-03.
- **Why:** the client asked for a framework, and other teams are more likely to know LangGraph than our own loop. Used this way it changes who runs the steps, and it does not change who decides. D-01 holds.
- **Considered:** LangGraph's prebuilt agents with tools. Rejected, because a model with a tool is the thing D-01 exists to prevent.
- **Cost:** LangGraph reruns an interrupted node from its first line and does not rerun earlier nodes, so a node can run more than once and the kernel must rebuild in-memory data itself. The three nodes with an outside effect must check the journal first, and no node may have a framework retry policy. The framework saves the state to disk, and also the text of any uncaught exception, so private text must never enter the state and no exception may leave a node. A node can move the graph without an edge, so that is banned by a scan. Each of these was found or confirmed by a review probe on langgraph 1.3.3. More dependencies to install in the holdout room.
- **Revisit if:** an upgrade changes how resume, checkpoints or retries behave. The structure tests and the kill-and-resume world must pass on the new version first.

## D-15 The write reads the journal, not the graph state

- **Chose:** the pre-confirmation checks seal the draft as a row in the journal. The Liaison records the confirmation against that row. The `submit` node passes a task ID. The Submitter loads the confirmed sealed row, rebuilds the payload from it, rechecks the hash and writes.
- **Replaced:** a `ConfirmedDraft` value passed from the Liaison to the Submitter.
- **Why:** LangGraph state is shared, and any node can change it. A confirmed draft held in state could be altered between the confirmation and the write, and one altered write fails the gate. If state is not an input, no node can alter the write. The boundary stays visible: one node, one declared incoming edge, one module that holds the write client, each checked by a test on the compiled graph. Those tests cover declared edges only. The journal check is what holds if a node reaches `submit` another way.
- **Considered:** doing the write outside the graph, after it returns. Rejected, because the write would then be missing from the graph the client asked for and from its resume.
- **Cost:** two stores to reason about. The checkpoint says where the graph is, and the journal says what the outside world was told.
- **Revisit if:** never for the gate. The journal tables may change shape.

## D-16 A model writes the employee message from a fact sheet

- **Chose:** a writer model writes `employee_message`. Its only input is a fact sheet that code builds from the finished outcome: IDs, enums, numbers, dates and names from reference data. The writer types no value. It places named slots, and code fills each slot with a phrase that carries the value's role, such as "leaving on 3 August". Code checks that the text has no typed value, that the required slots are present, and that it has no forbidden word, and checks shape and style. A second model checks each claim. A failure gets one more attempt, then a second writer, then the template.
- **Replaced:** the template message of D-06. The rest of D-06 stands: drafts, questions, ticket summaries, justifications and comments stay templates.
- **Why:** the client prefers a model for flexibility and quality. The writer never receives a note, a message, an answer or a calendar title, so it has nothing private to repeat. The message is written after the write and the state read, so it cannot change what is written.
- **Considered:** a model that rewrites the template text, as D-06 suggested. Rejected, because the gain is small and the rewrite still needs every check. A model that sees the evidence and summarises it. Rejected, because that puts private text in front of the writer and makes the scan the only barrier.
- **Changed in review, the same day:** the first version let the writer type values and checked that each was on the fact sheet. Two reviewers' probes passed messages with swapped dates, amounts and IDs through that check. Slots replaced it.
- **Cost:** two more model calls per request. The writer has less freedom than free prose, and the checks reject some good messages. A message can still mislead with the words between the slots, because the last check for that is a model. Message wording now differs between runs.
- **Revisit if:** the bake-off shows no model passes the checks on the first attempt at least 95% of the time. The holdout then runs on templates.
- **Superseded by:** D-93 (2026-12-31). The writer was tested and is not built. The employee message is a template (D-64).

## D-17 The writer model is its own setting, chosen by a bake-off

- **Chose:** `writer` is a model role separate from the readers. The model is picked by a bake-off: each candidate writes every fact sheet, the checks score it, and two people rank a blind sample against the client's style notes. A list of banned phrases applies to whichever model writes.
- **Replaced:** one model family for every call.
- **Why:** the client dislikes the house style of Claude prose and suggested "Neon". Our reading is Gemini 4 Neon, the Google model released on 2026-11-18. The client has not confirmed that reading, and the team's access is not confirmed. A setting and a measurement let the choice be made on evidence and changed later without touching extraction.
- **Cost:** possibly a second provider to contract, configure and monitor. Only fact sheets would be sent to it.
- **Revisit if:** the client names a different model, or the team cannot get access.
- **Superseded by:** D-93 (2026-12-31). There is no writer model to choose. A blind comparison by two models took the place of the bake-off.

## D-18 OpenTelemetry to Phoenix and to a file, with our own spans

- **Chose:** OpenTelemetry spans, created by the kernel with an allowlist of attributes per span kind. Two exporters: a JSON-lines file per task, which is the record, and OTLP to a self-hosted Phoenix, which is the dashboard. Each exporter is wrapped by a scrub step that runs the outbound scan on every span, and spans record no exception text.
- **Replaced:** the JSON-lines trace and static report of D-10. The file format stays as one exporter. The static report stays for operations numbers.
- **Why:** the client wants a dashboard for traces. A file sink keeps a run independent of the dashboard, so Phoenix can be down or absent in the holdout room.
- **Considered:** the LangChain auto-instrumentor, which gives Phoenix a full view with no code. Rejected. It records inputs, outputs and prompts by default and hides them by masking. A missed mask is a privacy leak; a missed allowlist entry is a gap in the dashboard. One report opened on 2026-12-15 against its masking is unconfirmed and is a further reason not to depend on it.
- **Cost:** we write the spans ourselves. The dashboard shows source IDs where a default setup would show the text a reader was given.
- **Revisit if:** the team needs reader inputs in the dashboard to debug extraction. Turn them on for development worlds only.

## D-19 SQLite stays, behind a store interface, with engine-neutral queries

- **Chose:** SQLite for the graph and the journal. Agents call a `GraphStore` interface and named queries, never SQL. JSON access is confined to the table definitions and views, so Q1 to Q7 run unchanged on SQLite and MySQL 8.
- **Replaced:** nothing. This confirms D-02 and adds the interface.
- **Why:** the client accepts SQLite or MySQL. LangGraph's checkpointers and Phoenix's storage both run on SQLite with no setup, and neither ships MySQL support. SQLite is one engine for the graph, the journal, the checkpoints and the traces, with no server to keep alive in the holdout room. Extensibility comes from the interface and the scope column, not from a server.
- **Cost:** one writer at a time on one host. The MySQL adapter is not written. Two one-off review probes ran the queries on MySQL 8 with rewritten table definitions and views and got the same rows; no kept test does.
- **Revisit if:** several workers on several hosts must write one store, or another team's service must query the graph during a run. If a server is needed, raise Postgres with the client, because both frameworks support it.

## D-20 Two author roles stay; no further role is justified

- **Chose:** `employee` and `third_party`, set by code. An organizer's right to cancel their own event is a check on the link between a message and an event, not a role.
- **Replaced:** nothing. This confirms D-04 after the client asked for a second look.
- **Why:** a role is worth having only if a rule treats its authors differently. The consent policy has one such rule, and it says a message from anyone but the employee is not authority, "whoever sent it". Six candidates were assessed: organizer, manager, client contact, system sender, delegate and the assistant itself. None has a rule behind it.
- **Cost:** none identified.
- **Revisit if:** the client writes a delegation rule. A delegate is then the first role to add.

## D-21 Every model call and dependency has a named fallback, and no fallback writes

- **Chose:** a list of 14 model calls and 17 outside dependencies, each with a named fallback. Four rules bind them all: a fallback never writes; a failed reader is not evidence; between a question and a guess, ask, and between a guess and no write, do not write; every fallback is traced and counted.
- **Replaced:** fallbacks named for a few cases only: compiled policy numbers, the fare retry, the lookup after a lost acknowledgment.
- **Why:** the client asked for a fallback for everything. Without the first rule that request works against the write gate, because the easiest fallback is to guess and carry on, and one wrong write in 44 fails.
- **Cost:** when a model is unavailable, more requests end as `clarify`. That lowers route and write scores for those requests and protects the two gates that cannot be recovered.
- **Revisit if:** fallbacks are used often enough in rehearsal to threaten the 0.85 and 0.90 gates. Then add a second reader provider before relaxing a rule.

## D-22 Scheduled runs get a lease, a heartbeat and resume; a full service outage gets a clean stop

- **Chose:** a run handles every queued task that has no final outcome in the journal, under a lease so two runs never overlap. A watchdog alerts when no run has finished in the expected window. A run that dies resumes from its checkpoints at the next start. A task that crashes the process twice is closed as `clarify`. During a full outage of the company service, a run retries reads briefly, ends the affected tasks as `clarify` and stops with an alert.
- **Replaced:** resume by rerunning one command by hand.
- **Why:** the client's view is that a full service outage makes the tool unusable whatever it does, and that a scheduled run failing to fire or dying midway must be covered. Making the queue and the journal the record of work, not the schedule, means a missed run costs time and loses nothing.
- **Cost:** a lease and a watchdog to build and test. The watchdog is left until after the holdout, which is launched by hand.
- **Revisit if:** the client expects the tool to keep working through a service outage. That needs queued writes, which puts pressure on the duplicate gate. This entry rests on the team's reading of the client's remark.
- **Changed by:** D-91 (2026-12-31). The watchdog is built. It raises an alert and never starts a run.

## D-23 Azure is the platform, and every model is reached through it

- **Chose:** Azure. Every model role is served by a deployment in one Azure resource group and reached through `ModelPort`. The resource group is most likely Niraj's, which he is checking.
- **Replaced:** "the team's cloud provider", which D-17 and the architecture left unnamed, and the Bedrock or Azure Foundry choice the hardening design left open.
- **Why:** it is the platform the team has access to. One provider means one identity, one quota and one bill to watch in a 2.5-week build.
- **Cost:** the model list is whatever the Azure catalogue offers in the team's subscription and region. The reader defaults in the architecture (Claude) are not yet confirmed there. Both people share one resource group's quota, so two development runs at once can throttle each other. The hardening design assumed a managed identity with no model key; whether that works on the holdout machine, which we do not control, is not known.
- **Revisit if:** the resource group cannot be shared, a model a role needs is not in the catalogue, or the quota cannot carry an unattended queue run.

## D-24 Neon is not on Azure; writer candidates come from the Azure catalogue and are tested

- **Chose:** the writer is tested like the readers. The candidates for the bake-off of D-17 are models the team can deploy on Azure. An OpenAI model is a likely candidate and not the only one. Which models take part is not chosen. The bake-off still decides between the candidates and the templates, and every check of D-16 applies unchanged.
- **Replaced:** Neon as the candidate. D-17 itself stands: the writer is still its own setting, chosen by measurement.
- **Why:** the team checked and Neon is not offered on Azure, which D-23 fixes as the platform. The client's reason for suggesting Neon was a dislike of the house style of Claude prose, so the candidates should include at least one model from another maker. Testing several costs little, because the bake-off already scores every candidate the same way. It needs no second cloud provider.
- **Considered:** reaching Neon through a second provider. Rejected for now, because it adds a contract, credentials and monitoring for one call, and the open question of whether fact sheets may go to a second provider is not answered. Naming one OpenAI model now. Rejected, because nothing has been measured.
- **Cost:** the client asked for Neon by name and has not agreed to a substitute. Structured output is forced differently by different model makers, so the `ModelPort` adapter must hide the difference. Each extra candidate adds bake-off runs and ranking time on Day 8. Whether a model from another maker on Azure counts as a second model provider for the fact sheets is the client's call.
- **Revisit if:** the client insists on Neon, or no candidate passes the checks of D-16 on the first attempt at least 95% of the time. In the second case the holdout runs on templates.
- **Superseded in part by:** D-93 (2026-12-31), for the writer candidates. One was judged against the templates, and no writer is built. The finding that Neon is not on Azure stands.

## D-25 Reader models are compared during development and fixed at the freeze

- **Chose:** the team expects to try several models for the reader roles during development. A reader role stays a setting, as the architecture already has it (§2.4). The comparison is made on the reader goldens, and the models are fixed at the Day 10 freeze (§9.3).
- **Replaced:** nothing. The architecture's reader defaults become a starting point to test, not a choice.
- **Why:** the Azure catalogue may not match the defaults (D-23), and cost and latency per request are part of the value case. A fixed set of inputs with expected records lets a swap be judged on evidence.
- **Cost:** prompts cannot be tuned to one model's habits. Every swap means a rerun of the goldens, and results from before a swap do not carry over. Time spent comparing models is time not spent on the workflows.
- **Revisit if:** one model clearly passes the goldens early. Fix it then and stop comparing.
## D-26 The Azure catalogue is confirmed; a local profile for the holdout and an Azure profile for the pilot

- **Chose:** this settles the two points D-23 left open. The resource group is Niraj's, and its Microsoft Foundry account has the three reader defaults deployed: `claude-haiku-5-5`, `claude-sonnet-5-5` and `claude-opus-5-5`. They are the starting point for the comparison in D-25. `gpt-6.2-sol` and `claude-sonnet-5-5` are deployed and are the first candidates for the writer bake-off in D-24. A model call with an Entra login and no key was measured and works, once each person holds the `Foundry User` role on the account. One codebase has two profiles. `local` is one process with SQLite files, and it runs development and the holdout. `azure` is the enterprise target: scheduled container jobs, Postgres for the graph, the journal and the checkpoints, Blob Storage for traces and outputs, a hosted Phoenix, and managed identity throughout. It is one deployment while one team uses it, and a team that later builds on the kernel gets its own. The `azure` profile is built after the holdout. The detail is in [INFRASTRUCTURE.md](INFRASTRUCTURE.md).
- **Replaced:** nothing. This builds on D-23 to D-25 and adds where the run executes and where state lives.
- **Why:** the catalogue was read from the subscription on 2026-12-16, so the defaults no longer rest on an assumption. The client wants an enterprise deployment that other teams can build on, and that needs a server-backed store, real identity and a release gate, which one host with SQLite files does not give. The holdout stays local because the assessor's service may be reachable only from the room, and because no second adapter is built before Day 10. One deployment per team was chosen over a shared runtime because a plug-in is code in the kernel's process, so separate deployments bound what a faulty plug-in can reach and keep one owner for each journal.
- **Cost:** a Postgres adapter for the store and the journal, a Blob exporter and a Terraform module, all after the holdout. Two profiles to keep passing the same tests. A model adapter that speaks two wire formats. Auto-upgrade was turned off on the four deployments in use on 2026-12-16, so version changes are now manual.
- **Revisit if:** the client insists on MySQL, which LangGraph and Phoenix do not ship support for. Or the default content filter blocks the adversarial-world prompts and cannot be adjusted. Or the client's data rules exclude Global Standard deployments or the non-Microsoft model families.
## D-27 A task's graph rows are kept apart twice, in the SQL and in the reader; Q5 is three statements

- **Chose:** five things about the graph store (§3.3, §3.4). First, every read in Q1 to Q5 names one scope, `'ref'` or `:task`, and `v_code` and `v_owner` now project `scope`. Second, each task's handle reads through its own SQLite connection in which temporary views hide `nodes` and `edges` and show only `'ref'` and the handle's task, with an authorizer that refuses anything but a read through those views. This sits behind the frozen port: `task(task_id, employee_id)` returns the handle, and no call takes a scope. The store takes its catalogue of named statements as an argument that defaults to `queries.sql`, so a test can give a handle a statement with no scope predicate. Third, a repeated edge is kept out by one `INSERT .. WHERE NOT EXISTS` that compares with `IS`, and a repeated node replaces the old one. Fourth, Q5 is three statements, `Q5_ticket`, `Q5_trip` and `Q5_timesheet`, with three new views. Fifth, `put_edge` refuses a `STATES` edge to a WorkClaim unless its source is in the graph as the employee's own.
- **Replaced:** the SQL as printed on 2026-12-15, where five reads in Q1, Q3 and Q4 had no scope limit, and the sentence that said every query reads `scope IN ('ref', :task)`. Q5 was one sentence with no SQL.
- **Why:** measured on 2026-12-16. With the printed SQL, another task's rows changed 4 of 11 answers. A read-only connection, `PRAGMA query_only` and an authorizer alone stopped none of them, because none filters rows. With only a bound parameter, dropping any one of the 14 scope predicates leaked. With the temporary views, none of the 14 leaked. The SQL is fixed as well because the check script and a second engine run it with no reader in front. A plain unique index on the edges stopped no repeat: all 74 edges built from the development records have a NULL date, and SQLite treats NULLs as distinct.
- **Cost:** two layers that hide each other's holes, so each needs its own test: the SQL on a plain connection, and the reader with an unscoped statement. One more connection per task. The temporary views and the authorizer are SQLite only, so a second engine needs its own way to confine a reader. The catalogue argument is a way to give the store other SQL, and only the composition root may use it.
- **Revisit if:** a second engine is built. Or the builder needs to replace a changed edge, which the interface cannot do: it has no delete, so an edge whose properties changed is stored twice.

## D-28 The gateway client is the shared ServiceReader, and `read()` is its only read

- **Chose:** four things about `core/gateway/client.py` (§2.3, §5.2). First, `GatewayClient.read(call: ServiceRead)` is the only way an agent reads the service, and the client satisfies the `ServiceReader` port as written. Second, the gateway takes its agents from `core/contracts.py` and its routes from `core/ports/service.py` and defines neither. Third, a `ServiceRead` may leave the task and the employee out, or name the bound ones. Any other employee or task in the id or the query, a query key the route does not take, a key given twice, an id on a route that takes none and the queue through a task's handle are refused before any network call. The path and the `employee_id` in a query are always built from the binding, never from the call. Fourth, every gateway error is a `ServiceFailure` with a kind, and the only thing an error takes from a response is a whole number of seconds to wait.
- **Replaced:** one method per route on the client, with no employee ID in any signature, and the gateway's own `Agent` and `Route` enums. The queue was in the Router's list but had no method, so no task's handle could read it. That is now a rule and not an accident.
- **Why:** measured on 2026-12-17. Both shapes were built: the methods kept with `read()` added, and `read()` alone. Each killed all 35 gateway mutations then declared. The old tests alone killed none of the 10 new guards on `read()`. `read()` alone is 86 lines less guard code and one way in, and agents hold a `ServiceReader`, so nothing would call the methods. The fuzz harness reads the client's public methods from the class, so it attacks `read()` with no change.
- **Cost:** the old shape could not name another employee at all. The new one can, and refuses at run time, so the scope lock on `read()` rests on its tests: the fuzz, the sweep of every position and 15 mutations. Another employee's ID used as a search term, a date, a group ID or a policy ID is still sent, because the gateway cannot know what an employee ID looks like without tuning to the development data. The plug-in's own `get_allowlist` is not yet connected to the gateway. The allowlist is still the §2.3 table per agent.
- **Revisit if:** the write path adds POST routes to the client, or the airlock needs the route as well as the body. The airlock goes at the one return of `TaskGateway._get`.
- **Revisited by:** D-39, which adds the POST routes. A reader's `post` still refuses.

## D-29 The shared contracts are frozen; a specialist is a function and TaskState holds plain values

- **Chose:** the shapes in `src/core/contracts.py` and `src/core/records.py`, the ports in `src/core/ports/`, `TaskState`, the `WorkflowSpec`, the graph schema and the journal tables, as merged in PR #16 (Step 0, PLAN.md section 4). Four choices in them change the design. First, a specialist is a plain function: `SpecialistInput` in, `Proposal` out. The kernel stores the Proposal in the graph store and puts its ID in the state. Second, `TaskState` holds plain values only: ID strings, literal strings, numbers and tuples, with no enum, date or nested model. Third, the node wrapper checks each node's update against `TaskState` before it returns it. Fourth, a refused input never appears in an error: `ContractError` replaces pydantic's error when a shape is built or read.
- **Replaced:** the key shapes printed in ARCHITECTURE.md §2.2, and the specialist as "a subgraph: TaskState in, Proposal out" in §2.5. Also these names: `attempt` became `run_attempt` in the state and `draft_attempt` in a sealed draft, `WriteResult.wrote` and `recovered` became one `status`, and `write_plan` became `write_kinds`.
- **Why:** measured on 2026-12-16 with LangGraph 1.3.3 and a process killed and resumed from SQLite. A strict state with a tuple did not resume, because the checkpointer returns a list. Enums and nested models gave a warning that they will be blocked in a future version. A TypedDict resumed, but it accepted a planted private title and wrote it to disk. LangGraph saved an update before it checked it, so only a check inside the wrapper kept a bad value off the disk. A subgraph cannot return a Proposal through a state that holds only IDs. `hide_input_in_errors` hid the input in the printed text only, and `errors()` still held it. All 44 development requests were carried through the shapes into the mock and passed every check of the real checker. 69 deliberate breaks of the shapes and tables were each caught by a test.
- **Cost:** the generated drawing shows one node per plug-in, not the plug-in's steps. A plug-in cannot stop and resume inside its own work. The safe error depends on a private pydantic class, pinned by the lockfile and guarded by the refusal tests. `model_copy(update=...)` and `model_construct` skip every check, so code under `src/` must not use them.
- **Revisit if:** a plug-in needs to stop and resume in the middle of its work, or pydantic moves the private class.

## D-30 A request the assistant cannot handle writes nothing and says so plainly

- **Chose:** a request outside the pilot, for someone else, to undo something, or too unclear to classify is reported under the nearest workflow with action `no_action`, empty facts and no write. `RequestFrame.unsupported` records which of the four it is. The employee message tells the employee plainly that the assistant cannot handle the request. Two requests in one sentence are not handled for now.
- **Replaced:** the open default for an out-of-scope request in the open decisions below, and the safe defaults for these cases in PLAN.md section 7 and EDGE_CASES.md section 3b. The default for two requests, which handled the first and named the second in the message, is withdrawn until the team comes back to it.
- **Why:** none of these requests authorises a write, and a wrong write fails a zero-tolerance gate. A plain message costs nothing.
- **Cost:** with two requests in one sentence, the second is dropped and the employee is not told. `RequestFrame` has no field for it. The `workflow_state` and `policy_ids` that the checker expects for these outcomes are not known.
- **Revisit if:** the assessors say which `workflow_state` and `policy_ids` they expect, or the team takes up two requests in one sentence, before the Router is built on Day 6.
- **Added to by:** D-74 (2026-12-30), which says which policies such a request names.
- **Changed by:** D-88 (2026-12-30). A request too unclear to classify now ends as `clarify` with the reason `record_unresolved`, and the employee is asked to say it again. It no longer ends as `no_action`. The other three cases stay as they are.

## D-31 Plug-ins are registered from an explicit list, and the package is installed for the `assistant` command

- **Chose:** the composition root passes an explicit list of `WorkflowSpec`s to `load_specs`. The project is installed as a package, so that `uv run assistant` works.
- **Replaced:** registration under the entry-point group `assistant.workflows` (§2.5), and `package = false` in `pyproject.toml`.
- **Why:** measured on 2026-12-16. With `package = false` the command does not start and the entry points are empty. With an installed package the entry points were found, but a newly added one stayed invisible until the next `uv sync`, and a typo failed only at load. An explicit list fails at import and needs no sync.
- **Cost:** a new workflow is one line in the kernel's composition root, not a package of its own. Another team cannot add a plug-in without that change.
- **Revisit if:** a team outside this project ships a plug-in. `load_specs` takes any iterable of specs, so entry points can be added without changing the registry.

## D-32 Records read from the service ignore an unknown field and warn on the trace; what we send stays strict

- **Chose:** the shapes in `src/core/records.py`, and only those, ignore a field they do not know. `unknown_fields` names each one by its path and never by its value, and the gateway puts an `unknown_field` warning on the trace. A field we rely on is required, with no default. Fields the service sends today and nobody uses are listed in each record's `known_unused`, so they raise no warning. Every shape we build or send refuses an unknown field: drafts, write payloads and the outcomes in `submissions.json`.
- **Replaced:** one rule for every shape, which refused any unknown field.
- **Why:** the holdout service is not ours. With strict records, one added field would stop every task that reads that record. Ignoring it silently would hide a change, so the trace names it. The raw text that the graph stores still has the field.
- **Cost:** `known_unused` must be kept up to date. A test reads every development record, and every record the mock writes, and fails on a warning. A changed meaning behind a known field name is not caught.
- **Revisit if:** the warnings are noise in a rehearsal, or a field we ignore turns out to matter.

## D-33 A confirmation of another hash is kept, and every write of its task is refused

- **Chose:** when the service confirms a hash that is not the sealed one, the Liaison writes a `hash_mismatches` row with the sealed ID, the confirmation ID and both hashes. The row is never changed or removed. From then on the journal refuses a write intent for that task, from any draft, by a trigger. The task ends as `clarify` with the reason `hash_mismatch`, with nothing written.
- **Replaced:** a journal that refused the confirmation row, which lost the record that the employee said yes.
- **Why:** the journal keeps a record of every event, and only the submit is refused. The refusal is a trigger, so a bug in the write boundary cannot get past it. The output contract has no action for a failure, and `clarify` is how the design already ends a task after an outage.
- **Cost:** one bad hash ends the task, even if a new draft would have been sound. Nothing writes the row yet. The Liaison must.
- **Revisit if:** a mismatch happens in a run.
- **Confirmed by:** D-34. The Liaison writes the row since PR #25.

## D-34 The Liaison counts its budgets from replies in the journal

- **Chose:** the question budget is the number of rows in `answers` for the task, read by a new `answer_count` reader in the journal. The confirmation budget is the number of the task's sealed drafts that have a confirmation or a decline. A hash mismatch ends the task before any count (D-33). A sealed draft that was never shown counts as nothing. Both calls look in the journal first and make no call when the reply is there.
- **Replaced:** nothing written down. The design said "at most 6 questions and 2 confirmation attempts" (D-12) and did not say what is counted. The other candidate was the draft's own number, written at the seal.
- **Why:** measured on 2026-12-17 with a stand-in channel that counts as the service does. With no kill, or one kill between the POST and the journal row, both counts stay inside the service's cap of 3. They differ when a restart seals the same draft again: by draft number the task ends after the employee saw one draft, and by journaled replies the employee gets the real second attempt. A count kept in the task state is lost when a task starts again with clean state (§4.1 rule 9).
- **Cost:** a call the service counted and the journal did not is not counted by us. One such call fits in each margin. Two kills on one task's confirmations pass the service's cap and get a 429. The journal has no table for a closed channel, so a node that runs again after a 429 calls the closed service once more. The caller must end the task when the Liaison returns `Closed`.
- **Revisit if:** a run shows a 429 on a question or a confirmation, or the journal tables are opened for another change. A row for "the service closed this task" would remove the repeat call.

## D-35 A second draft is shown only when a field the decline named changed in the material

- **Chose:** before a second draft is shown, the Liaison reduces both sealed drafts with the copy of the service's `material()` and compares the fields that the decline named, one by one. If none changed, it returns `SecondDraftRefused` and makes no call. When the decline named several fields, a change to any one is enough. A decline that named no field (`unknown`, `private_detail`, `not_ready`, `withholds`) gets no second draft, and neither does a first draft that was confirmed.
- **Replaced:** "a second draft is sent only when the named field actually changed" in §5.6, which did not say how the change is found. The other candidate was to compare the two hashes.
- **Why:** two hashes that differ say that some field changed, not which. A decline that names the charge code, followed by a draft that changed only the estimate, has two hashes and the same charge code. The employee would decline again and the last attempt would be spent. The reduced material is what the employee is shown, so two drafts that differ only in the order of their entries are the same draft.
- **Cost:** a decline read as `private_detail` ends the task's confirmations, even if a draft without the detail would be sound. The checks before the first confirmation are meant to keep such a draft from being shown at all (§5.6). "Any one named field" can let through a draft that fixed the wrong one of two fields. That costs the second attempt and no write.
- **Revisit if:** M10 starts to name fields for comments off the fixed list, or a run shows second drafts refused that the employee would have accepted.
- **Confirmed in part by:** D-94 (2026-12-31). The rule stays in the Liaison. No second draft is made, so nothing uses it.

## D-36 Question wording lives in the Liaison, one template per reason

- **Chose:** `src/core/agents/liaison.py` holds one question template for each `QuestionNeed.reason`. It is filled only from the need's `template_vars`. The variable names are `event_id`, `day`, `start` and `end` for the three calendar reasons, `projects` for a charge code, `resource_id` for an unknown history and `records` for a choice between records. A need that lacks a variable raises before any call is made. A test fails if a reason has no template or a template is shorter than the 10 characters the service accepts.
- **Replaced:** nothing. The design said questions are templates (§5.4) and gave no wording and no variable names.
- **Why:** the Liaison is the only part that sends a question, so one table there is the one place to review what the employee is asked. A plug-in passes IDs, dates and times and cannot pass a sentence.
- **Cost:** a new reason needs a change to the kernel. The Liaison does not check that a value is an ID, a date or a time, so a plug-in that put a title in `template_vars` would send it. The wording is a first version and nobody but its author has read it.
- **Revisit if:** the wording review changes a variable name, or the client decides that a model writes questions (see the open decisions).

## D-37 Lodging taxes are counted for every night of a stay

- **Chose:** the estimate is fare + nights × (nightly rate + lodging taxes) + ground. `taxes_usd` is read as the taxes on one night.
- **Replaced:** the open default, which counted `taxes_usd` once per stay.
- **Why:** AQ-TRAVEL-2026 says "lodging for every night including taxes". Each night includes its taxes.
- **Cost:** if the service means `taxes_usd` as the total for the stay, every stay of two or more nights is overestimated by (nights − 1) × taxes. Near a limit that makes a request an exception wrongly. Development has only 0 or 1 night, so it cannot tell the readings apart: all 14 labelled travel requests match under both.
- **Revisit if:** the assessors answer the open question the other way, or a reworded world has a stay of two or more nights with a label.

## D-38 Five Travel readings where the policy is silent or loose

- **Chose:**
  - A trip with no room counts as refundable when its fare is refundable.
  - Two options with the same estimate: the refundable one first, then the fare engine's order.
  - "Lowest-cost" means the lowest whole estimate, not the lowest fare.
  - A stated latest arrival applies to every flight, outbound and home.
  - A flight whose arrival time is earlier than its departure time lands the next day. Legs carry clock times only.
- **Replaced:** the same defaults for the first, third and fourth, until now open. No tie-break, and no rule for a flight that lands after midnight.
- **Why:** the labels agree with the first. Under the other reading, one labelled request picks a different option. On a tie, refundable travel costs the company nothing more and is safer. The limit in C3 is judged on the whole estimate, so the choice in C5 is too. Every flight is the strictest reading of a latest arrival, and the same reading the development data uses for an earliest departure.
- **Cost:** a latest arrival meant for one flight can exclude an option the employee would have taken, and push a request into an exception. `PreferenceConstraint` has no field for which flight is meant; adding one changes a frozen contract. Development has no tie, no latest arrival and no flight after midnight, so these readings are checked by unit tests and not by labels.
- **Revisit if:** a reworded or adversarial world has a latest arrival meant for one flight, or a label disagrees with any of these.

## D-39 The gateway's only POSTs are two handles, and a write is sent once

- **Chose:** four things about `core/gateway/client.py` (§2.3, §5.2, §5.5, §5.6). First, `TaskGateway.channel()` gives the Liaison the `EmployeeChannel` and `TaskGateway.record_writer()` gives the write boundary the `RecordWriter`. No method takes a path, so no other POST can be named. A reader's `post` still refuses. Second, a POST is sent once, with no retry and no redirect. Only a failure before the connection is made is reported as not sent. Any other failure, any status that is not 2xx or 4xx, and a 2xx without a receipt raise `AcknowledgmentLost`. Third, a body is checked before any network call. A write's keys come from a table per kind. A create names the bound employee, and an amendment or a comment names none. A record, an option and an event must come from the employee's own listing. The gateway never changes a body. Fourth, a decline comment is returned once in a `DeclineReply`, and an error carries the status and the route only.
- **Replaced:** the client that refused every POST (D-28), and one class for reading, asking and writing.
- **Why:** measured on 2026-12-17. On loopback a peer that read nothing and one that read every byte both raise `ReadError`, so the error class cannot show whether a write arrived. With one class, removing one agent check let 8 of 9 agents post and mypy accepted a specialist that posts. With three handles, none of 72 mutations let a reader post and mypy refused it. On the mock a lost acknowledgment made one request and left one row.
- **Cost:** a write that never arrived after the connection was made is reported as lost and is not resent (D-07). A task that resumes with an empty listing cannot confirm or write until the listings are read again. The gateway does not check the service's own rules, such as question length. The secret cut on answer text is not built. One marked seam in `_ask` and a strict `xfail` test wait for the airlock.
- **Revisit if:** the airlock merges, the service adds a POST route, or the write boundary needs a key the table does not list.

## D-40 The checks before the first confirmation are one function, and it is the only way to seal

- **Chose:** `check_and_seal` in `guards/preflight.py` runs the checks of §5.6 and then seals. It returns `Checked` (the sealed row and any check that did not run) or `Refused` (the check and the field, never a value from the draft). The draft and its extras are read again through their contracts. A code exists if it is a `Code` node. An option is quoted if it is an `Option` node of the task that holds that option's record. The estimate rule is passed in by the composition root, because the kernel imports no plug-in. A test fails if another module under `src/` names `seal`.
- **Replaced:** `seal()` called directly, and the list in §5.6 with no code behind it. The other candidate returned a pass value for the caller to hand to a seal.
- **Why:** measured on 2026-12-17. Of the caller mistakes tried, the one-function shape left one that seals an unchecked draft and the two-step shape left four, and mypy accepted all of them. `seal()` alone wrote a draft built around its contract, and every later read of that task's drafts then failed. All 39 labelled development drafts pass unchanged. On the mock each refused draft was declined or answered 400.
- **Cost:** the Travel agent must store each quote as an `Option` node of its task, or every travel draft is refused. The port cannot tell the task's scope from the reference scope, so a reference node of the right type passes. The scan is not built: one marked seam and a strict `xfail` test wait for it. IT drafts have no check here. An estimate rule or a graph that raises still raises out of the function, and any contract error from the seal is reported as a schema refusal.
- **Revisit if:** the egress scan merges, the Travel agent stores quotes another way, or a check on IT drafts is wanted.

## D-41 The Reporter never raises, and its report says where each value came from

- **Chose:** `Reporter.report()` in `src/core/report/outcome.py` returns one outcome for every task, whatever fails. A failure that a port does not name (the graph, the service or the journal) gives a `clarify` built from what the kernel holds, and the report is marked `unexpected_failure`. A record that was written is always named, even then. The receipt and the state come from a fresh read of the record. If that read fails, the write response's state is reported and marked `state_from = write_response`. With no write, a `clarify` reports an empty receipt and `draft`, a `no_action` reports its own workflow's existing record read fresh, and any other `no_action` reports an empty receipt and `no_request`. `policy_ids` are the cited `Policy` nodes whose `status` is `in_force`. The message is an argument, and one fixed kernel sentence replaces a missing or short one, marked `last_resort_message`. A failing citation is dropped and reported. An uncertain or refused write ends as `clarify`. An outcome the journal could not save is still returned, marked `saved = false`.
- **Replaced:** `policy_ids` as "the consent policy plus the in-force policy for the workflow" in §6.1, worked out by the Reporter. The Reporter as written on 17 December, which guarded one graph call and let four other failures end a task with no outcome.
- **Why:** measured on 2026-12-18. Before the change a failed node read, a journal that could not write, a journal that could not be read and a reader that broke its port each left `report()` with an exception. A route that did not fit the workflow dropped the receipt of a record that existed. A record finding of another workflow was reported as the outcome's record. The Reporter's outcomes for the 44 development requests pass all nine gates of the assessors' checker, and 21 deliberate breaks of its rules are each caught by a test.
- **Cost:** the gateway refuses a read by ID of a record the task has just created, because only a listing adds a record to the scope. Without a listing after the write, 34 of the 39 written development tasks report the write response's state. The checker cannot see this until an approver moves a record. A retryable outcome keeps its row in the journal, so the retry's final outcome is refused and the file built from the journal would show the old `clarify`. Both need guard code and have their own branches. Any `NodeError` turns a settled `no_action` or blocked `clarify` into a `clarify` with no missing item, which §5.7 does not want for a failed message. A task whose Decisions cite no policy lists none, and with no `Policy` node in the graph every task lists none. `no_request` for a `no_action` outside IT is not checked by any development request. A task with no ID cannot be given an outcome.
- **Revisit if:** the gateway adds a written record to its scope, the journal lets a final outcome replace a retryable one, the graph builder loads policies under another status word, the task graph settles which errors reach the Reporter, or the Messenger merges.
- **Superseded in part by:** D-74 (2026-12-30), for a request the pilot does not cover. It also lists the out-of-scope policy it cites.

## D-42 The airlock cuts a secret with a visible marker, and cuts only the secret

- **Chose:** five things about `core/gateway/airlock.py` and `secret_scan.py` (§5.3, §5.4). First, a secret is replaced by the fixed marker `[withheld]`. Second, only the secret is cut, not the words around it or the sentence. Third, the employee's address comes from any read of the employee's record. If a messages read returns a message and the address is not known, the gateway reads the record once, as the same agent and through the same allowlist. If that fails, every message in that reply is a third party's, and the next messages read tries again. Fourth, the cut also covers two ways out that had no marked place: `read_queue()` and the comment of a decline. Fifth, each message row leaves with `sender` and `author_role`, as `records.Message` reads them. The gateway decides the author, and a role the service sends is overwritten.
- **Also chosen by Julian (2026-12-18):** a missed secret is worse than a lost citation, because a leak fails a gate. So M9 is to be built, and a text M9 gives no valid answer for is not quoted, as EDGE_CASES.md already says. Until then the patterns work alone. A third party's subject and channel count as private text and stay withheld.
- **Replaced:** the two marked places in the gateway and a strict `xfail` test. For the first: deleting the secret, or a mask of the same length. For the second: cutting the words before it too, or the whole sentence. For the third: only remembering the address, or reading it every time.
- **Why:** measured on 2026-12-18 on 185 invented texts with a secret. With deletion, 4,288 of 11,535 possible quotes are not in the service's original and nothing shows it, so the checker would refuse a citation our own check had passed. With a marker or a mask none is without a sign. A mask also shows the secret's length. The three widths missed the same 8 of 65 secrets in a corpus nobody had read, and cut none of its 60 lookalikes. The whole sentence left 18 of 60 texts with nothing long enough to quote, against 1. In a simulation of the read orders, remembering and then reading cost no extra read when the record comes first and one when it does not, if that read succeeds.
- **Cost:** patterns miss what nobody thought of. The same patterns missed 32 of 88 unseen secrets at first, and 18 of 44 after learning from half of those, so a new writer's secrets are the only fair score. Two lists were then learned from. Niraj's ten were then scored and 6 were missed, all where only the situation names the secret and no word such as "password" does. Rules for those situations fixed his ten and did little else: on a new list written to hold many such cases, the old patterns missed 35 of 63 and the new ones 33 (25 of the 37 named only by the situation, 8 of the other 26), with 0 of 60 lookalikes cut. So adding patterns does not close this gap, and M9 is needed for it. The corpora are invented by a model, not by employees, and development has one secret in an employee's own words. A quote across a marker is in our copy and not in the original, so `_passes_egress_scan` in `guards/citations.py` must refuse the marker. A record that held a secret cannot be quoted whole, and neither can a message, because `Node.raw` for a message now holds the two added keys and the service's record does not. A quote from the message's text is not affected. The builder should leave the two keys out of `raw`. A project whose name looks like a password, such as a word with two digits after it, is cut from the employee's text. The register holds places and names as well as titles, so the outbound scan needs a rule for a place that is also a client's city.
- **Revisit if:** M9 is built, the egress scan merges, or a world has a project name that is cut.
- **Superseded in part by:** D-92 (2026-12-31). The patterns no longer work alone: M9 is built and reads what they leave.
## D-43 Code reads a policy's status from its header, and the kernel stores a found resource in the reference scope

- **Chose:** four things in `src/core/graph/build.py` (§2.4, §3.2). First, the reference load stores every served policy as a `Policy` node whose `raw` is the policy's text, and whose props are a local shape, `PolicyHeader`: `status`, `effective` and `replaces`. Second, `policy_headers` is a pure function that reads the status from the header, which is the title line and the lines under it up to the first blank line. A word that ends a policy, read anywhere in the header, gives `superseded`. An out-of-scope phrase gives `out_of_scope`. `in_force` needs proof: an effective date the code can read, and every sentence under the title understood, with no word that limits, delays or negates. The caller passes the day the run works for, and a policy that takes effect after it is `not_yet_in_force`. Anything less is `unknown`, which is never in force, and `Reference.unread_policies` names each one. Only a policy in force retires the policies it names. A policy named by one whose header cannot be read is `unknown` as well. Third, the builder takes a second reader, `policy_reader`, because the gateway lets only the Router read the policy routes. Fourth, `store_resource` takes a record a search returned and writes the reference scope: the `Resource` node, its former names, its project, and one `OWNED_BY` edge per owner period with the date and the queue. An owner is an `Employee` node with an ID only, put only when the graph holds no node of that ID.
- **Replaced:** a graph with no `Policy` and no `Resource` node. The status helper in `tests/report/proof.py`, which reads any header it does not recognise as in force. A typed record for a policy, which `records.py` does not have and does not need.
- **Why:** measured on 2026-12-18. On the live mock the in-force policies are the four that the labels list, and the other four are superseded or out of scope. Each of the eight served headers was reworded 18 ways. The first reader read a reworded out-of-scope policy as in force in 4 cases, each through a sentence that starts "Applies to" and then limits or negates. A second reader, working apart, then found more: a policy dated next year read as in force and retired the current one, a title that said superseded outside round brackets was not read, and a draft successor retired the policy in force with nothing shown. The reader as chosen reads none of these as in force. A resource put in a task's own scope gave Q4 no owner on any day, because Q4 reads owners in the reference scope, so a specialist's handle cannot store one. Stored in the reference scope by one task, it changed no answer of another task to any named query. An owner node put without the check replaced the full record of an employee who owns a resource. Q4 gives the labelled queue for the nine development requests that go to an owner.
- **Cost:** the word lists are a guess at unseen wording. A header in another form reads as `unknown`, and then no policy of that workflow is listed, which fails `policy_ids` for every task of the workflow. The run does not stop on it. A caller that passes no day gets no date check, so a policy dated in the future reads as in force. A notice that a policy has ended, placed below the first blank line, is not read. A sentence that limits who a policy applies to, with no limiting word the reader knows, still reads as in force. The builder holds two readers, and the policy reads carry the Router's client name in the service's audit. Every development resource has one owner period, so a change of owner is tested on a built record only. A changed owner history adds edges and removes none (D-27), so Q4 can return the old owner after a record changes within a run.
- **Revisit if:** the holdout serves a header the reader marks `unknown`, a policy is dated after the service date, the Evidence agent is given the policy routes in the gateway, or a policy-to-policy edge is added to the graph schema.

## D-44 One ask to a model ends in a valid reading or one failure, inside 60 seconds

- **Chose:** five things in `src/core/llm/` (§8.1). First, 20 seconds for one call and 60 for one ask, with every retry, wait and model inside the 60. Second, one repair that shows the model its answer and the rule it broke, except for a number outside its limit, which goes to the next model. Third, the skip rule counts calls that got no service, across all deployments, because they share one endpoint. A 429 does not count. Fourth, a recording is found by a hash of the role, its deployments, the call ID, the prompt version, the instructions, the output schema and the input. Fifth, a call with no recording raises `ReplayError`, which is not a `ModelFailure`, so no fallback can hide it.
- **Agreed by both on 2026-12-18:** two changes to rules that need both people. `src/core/llm/providers/http_transport.py` may import `httpx`, and no other file outside the gateway may. The frozen port `ports/model.py` has a new `FailureKind`, `not_configured`, for a 401, 403, 404 or no sign-in. Before, these were reported as `server_error`, which reads as an outage and not as a setup to fix. `httpx` was chosen over the Anthropic SDK because it adds no package and because, with a limit of 0.3 seconds, it gave up on a reply sent a byte at a time after 0.34 seconds, against 2.16 for the SDK.
- **Replaced:** §8.1's repair for every schema failure. Asking again with nothing changed. A recording found by call ID alone.
- **Why:** measured on 2026-12-18 on the three reader deployments. In 60 structured calls the slowest took 5.8 seconds, so 20 is over three times that. On 13 replies that broke their shape, asking again unchanged fixed none. Sending the error back fixed 10, but 5 of those turned 0 minutes into 1, which is an invented fact. A wording that forbids changing the meaning fixed none. Changing the role, the deployment, the prompt version, the instructions, the schema or the input each misses the old recording, and the same call finds it.
- **Cost:** a repair can still change a fact that is not a number. All 5 wrong dates came back as Mondays, so the span check in the reader must still run on a repaired reply. No 429, 5xx, 403, refusal or content-filter block was seen from a reader deployment. Those rows follow the provider's documents. A model that is down for longer than the 60 seconds makes the caller take rung 4 or 5. The recording check on the service's address does not help if the holdout service runs on our own machine. There, what protects the run is that `--replay` must be asked for, and that an unseen input has no recording. A recording holds the reply, which can quote the employee, so the files are git-ignored.
- **Revisit if:** a live run shows a 429 or a filter block in another form, a reader needs more than 20 seconds, or agents ask in parallel, because the skip count is not locked.
- **Changed by:** D-77 (2026-12-30), for a timeout: the next model is asked at once.

## D-45 The IT rules are one function over the rows of Q3, Q4 and Q5, and they guess nothing

- **Chose:** `settle` in `src/workflows/it/rules.py` (§4.4). It takes the level needed, the history, the rows of Q3 and Q5, and the owner from Q4. It gives one of six results: comment on a ticket, access request, incident, nothing to do, ask, or clarify. It does not walk groups, pick an owner or filter closed tickets, because the queries do. The date of the request is the date in `received_at`, not the run's `as_of`. An open point is asked about once. Five defaults apply where the policy is silent or loose. Julian confirmed all five on 2026-12-18. First, an open ticket at another level gets the comment and keeps its level. Second, so does an open ticket of the other type. Third, of several open tickets, the only one at the level needed is updated, and otherwise the employee is asked which one is meant. Fourth, a level that is not known ends as `clarify`. Fifth, so does a resource with no owner on the date.
- **Replaced:** the §4.4 table, which had no row for several tickets, an unknown level or a missing owner.
- **Why:** measured on 2026-12-18. On the real store, filled from the mock with built records, Q3 finds a grant three groups deep and ends on a cycle. Q4 changes owner on the effective date and not a day before. Q5 leaves out closed tickets. The two dates are the same on all 12 development requests. For a request received at 00:02, on the day an owner changes, `as_of` gives the old owner and `received_at` the new one. All 12 labels match, and the mock's employee accepts all 11 drafts and declines each one when any field is changed.
- **Cost:** development cannot test the five defaults. It has one owner for each resource, no nested group and one ticket. A comment on a read ticket does not raise it to edit, so the comment's text has to say that edit is needed. Policy clauses 5 and 6 both cover an employee who has an open ticket and already holds the access, and the ticket wins here. When two owners start on the same day, Q4 returns the one listed first and the rules cannot see that there were two.
- **Revisit if:** Niraj's expected answers for the policy-edge cases differ, `QuestionNeed` gets a reason for an unknown level, or Q4 reports a tie.
- **Superseded in part by:** D-49, for an open ticket when the access is held and was never used. D-63, for an unknown level when the access held has stopped working.

## D-46 The write boundary makes the gateway's reads itself, and a refusal is not a lost reply

- **Chose:** four things (§2.3, §5.1, §5.5). First, before it journals the write intent, `WriteBoundary.commit` makes the reads the gateway needs, from the sealed row alone: the employee's listing, then the quotes for the sealed trip, or the requote of the sealed request for an amendment. `still_quoted` in `agents/submitter.py` makes the second read. The Submitter's allowlist gains the quotes route and the requote route. Second, a read that fails, a 503 from the fare engine included, gives `quotes_unavailable`. Quotes that no longer offer the sealed option to the employee give `option_not_quoted`. Both leave no intent and no POST, so a later commit can try again. Third, a write refused after the intent returns `write_refused` and is not looked up. Any other failure is still looked up (D-07). Fourth, `Liaison.confirm` returns `NotShown` when the channel refuses the draft. It journals nothing and spends no attempt.
- **Replaced:** a write boundary that trusted its caller to have made the reads and read every failed POST as a lost reply, and a Liaison that let the refusal through as an exception. The other candidate, a Liaison that redoes its reads through a function it is given, was built in a scratch copy and not kept.
- **Why:** measured on 2026-12-18 on the live mock. Before the change a travel write confirmed in one process and committed in another came to `uncertain` for good, with an intent and no POST. After it, for each of the five write kinds a second process that had read nothing wrote once, and a third wrote once after the second was killed between its reads and the intent. One travel write costs one more read. The mock's planted fare fault cannot refuse a commit: a confirmation needs a successful quotes read first, and the fault is a counter. A draft that was not shown costs nothing and can be shown again, so the Liaison only reports it. A write cannot be tried again once its intent is journaled, so the write boundary makes its reads itself.
- **Cost:** a write refused after the intent leaves the intent in the journal. The journal cannot mark an intent as never sent, so a later commit only looks up and ends `uncertain`. One strict `xfail` test pins it. The known ways to reach it: a reader and a writer on two gateways, a body key the gateway's table does not take, a record ID that is not one plain path segment, and a 4xx from the service. A kill after the intent and before the POST also ends `uncertain` (D-07). A fare engine that fails at commit time refuses the commit until it answers. There is no retry here. The Submitter can now read quotes for the bound employee. The confirm node must make the draft's reads before it calls the Liaison, or handle `NotShown`.
- **Revisit if:** the journal gains a way to close an intent that was never sent (proposed: a row written by the write boundary that records a refusal before anything was saved, after which one new intent is allowed), the fare retry merges, or the task graph makes the reads before `confirm` another way.

---

## D-47 The action table takes one value for what happened, and a landed write is reported by its sealed draft

- **Chose:** `decide` in `src/core/router/decide.py` (§4.1). It takes the plug-in's rows, the proposal, one event and the Router's first reading. The event is one value of the type the Liaison, the preflight checks, the write boundary or a node already returns, or nothing. The kernel's rows run first and the plug-in's last. An event that says the employee's yes is journaled comes before everything, so a hash mismatch or an uncertain write is reported even when a later proposal has a blocker. The action of a landed write comes from the kind of the sealed draft and not from the proposal. A plug-in row that names another write than the draft is refused. Whatever a row raises ends as `internal_failure`, and the error is not read or logged.
- **Replaced:** the six rows of §4.1, which had no row for an unsupported request, a hash mismatch, an uncertain write, a closed channel, disabled writes or a failure of the table itself. The other candidate for the input was one record with an optional field for each event.
- **Why:** measured on 2026-12-18. The record allows 1,024 combinations of its ten fields, of which 11 mean something, and mypy accepted a version that forgot an event. The single value allows only the 11, and mypy refused the same omission. After a crash the specialist runs again and can find the ticket the task has just written. Taking the action from that proposal would report a `submit` as `update_existing`. All 103,350 combinations tried give one valid decision and break no rule. The routes for the 44 development requests pass the checker's route and status checks, and 17 deliberate breaks are each caught by a test.
- **Cost:** the task graph has to call `route` again after anything that stops the task and after `submit`. `TaskState` keeps the status of a write and not the reason for a refusal, so the `submit` node has to route before it drops the result. Three events have no reason of their own and end as `internal_failure`: a draft that could not be shown, an amendment that is already present, and an option that is no longer quoted.
- **Confirmed in part by:** D-48, for the route before the confirmation, the edges back to `route` and the second draft.
- **Revisit if:** Niraj disagrees with the two defaults Julian confirmed on 2026-12-18 (a withheld new request, and an IT request with no known level or owner).

## D-48 Every stop goes back to `route`, which runs at most twice, and `confirmed` names the planned write too

- **Chose:** three things (§4.1). First, the reason `confirmed` stays, and no new reason is added. It means the route that ends in a confirmed write. Before the confirmation it is a plan. This holds only if the route is decided again after any stop. Second, a failed check in `preflight`, every stop in `confirm`, and `submit` all go back to `route`, and `route` then goes to `verify`. `route` never points at `submit`. On its second pass it can only end the task, so it runs at most twice. Third, no second draft is made for now. A decline ends the task.
- **Replaced:** the edges from `preflight` and `submit` straight to `verify`, and a drawing with no edge for a closed channel, a spent confirmation budget or a refused second draft. Also the open questions in D-47 about a separate reason for a planned write and about the second draft.
- **Why:** measured on 2026-12-18. The Reporter reported a planned write as `clarify` when nothing was written. With a new reason and the Reporter unchanged, it reported the planned write as done. In every combination tried, an event that stopped the task never gave a planned write. The specialist is not told what was declined, so it would build the same draft again, and the Liaison refuses that.
- **Cost:** a decline that names one wrong field ends as `clarify`, although a corrected draft might have been accepted. The safety of `confirmed` rests on the edges of the task graph, so the graph needs a test that every stop reaches `route`.
- **Revisit if:** the Day 7 review (22 December) finds declines that a second draft would have settled.
- **Confirmed in part by:** D-94 (2026-12-31), for the third point. A second draft was tested and is not built.

## D-49 An open ticket is left alone when the access is held and was never used

- **Chose:** when the employee holds the level needed and has never used it, the result is nothing to do, with or without an open ticket (§4.4). They are told that they have access. Access that worked before, or whose history is not known, still gets the comment on the open ticket. So does a request whose level is not known.
- **Replaced:** the part of D-45 that let the ticket win over clause 5, and the open default "update the ticket" for this one case.
- **Why:** clause 6 asks for an update instead of a new ticket, and under clause 5 no ticket would be raised. Niraj gave expected answers for 19 policy-edge cases. A separate Claude session worked them out from the policy text alone, with no access to the repository, and Niraj read and adopted them. The rules matched 16. This case was one of the three that differed. An unneeded comment is a write nobody asked for, and a missed one is not.
- **Cost:** no development request has this case, so only the policy text supports it. The IT plug-in must not report an `open_ticket` finding here, because the Reporter would then name that ticket as the record of a `no_action`.
- **Also settled:** two owners who start on the same day should end as `clarify`. The rules already do that when they are given no owner, and Q4 has to report the tie first, which Niraj will propose. A request that does not state the level stays `clarify`. Measured on 2026-12-18, the mock's employee answers a question about the level with a sentence that names none, on each of three requests, and the checker counts the question as unnecessary.
- **Revisit if:** the assessors read clause 6 as applying to every open ticket.

## D-50 The model copies the words of a request, and code builds the frame

- **Chose:** `frame_request` in `src/core/agents/router.py` (§4.1). M1 is one call on `reader.small` with plain rules and no examples. It fills in a flat form, `RequestReading`. Code sets the task, the employee and the dates, finds the Monday, and uses a name only when the whole name stands in the message. A field of another workflow, or a skipped choice, is refused and goes through the ladder. A name or week that code cannot use is left empty and listed. A model failure is an `Unframed` value with a `NodeError`, never an empty frame.
- **Replaced:** `RequestFrame` as the direct output of M1 (§2.4), and a word list in each plug-in for the case where M1 fails (EDGE_CASES.md, M1).
- **Why:** measured on 2026-12-18 on invented requests. All 29 first texts were read right in three runs, so 17 harder ones were added and the choices were made on those. When the model worked out the date itself, it picked a week for "03/04" in 2 of 3 runs and once gave a Sunday. When it copied the words, every miss left the week empty and none was a wrong week. Workflow first and fields second cost a second call and fixed no field. Examples in the prompt added two wrong fields in 51 readings. `reader.mid` missed the same fields as `reader.small`. After the prompt was frozen, one run over the 44 development requests gave the labelled workflow for 44, the labelled week for 18 of 18, and the labelled action and facts for 12 of 12 IT requests, with the history read by hand.
- **Cost:** the 44 requests are only 22 different texts, and the 18 timesheet requests are 2. The same session wrote the prompt, the invented texts and their expected fields, so nobody else's wording has been tried. The Travel fields have no labels yet. `history` has no quoted words, so code cannot check it. The slowest reading took 9.5 seconds, against 5.8 in D-44. A name that the model writes in other capitals is dropped.
- **Revisit if:** rewritten requests from the other person show a field below the rest, or Niraj wants the word lists in `WorkflowSpec`.

## D-51 The Timesheet rules are one function on each side of the graph write, and an unsettled week waits

- **Chose:** `session` and `settle` in `src/workflows/timesheet/rules.py` (§4.2). `session` charges one piece of work that the employee stated. It takes the rows of Q1 for project work and the rows of Q1b for travel time. One row gives the code. No row or several rows give `Finding(code_unresolved)` and no entry. The agent stores the Sessions. `settle` then takes the rows of Q2a, Q2b and Q5 and gives one of four results: submit, ask, clarify or nothing to do. `answered` says what one fact of an answer settled about a calendar entry: the word the agent stores on the `SETTLES` edge, and the Decision. A reading that is neither work, the same session nor no work leaves the entry open. `draft` builds the draft of a week that is submitted. The rules sum nothing, filter no calendar entry and follow no successor, because the queries do. Seven defaults apply where the policy is silent or loose. First, time with no single code keeps the whole week from being submitted, and the employee is not asked about it. Second, a week with no recorded work is not submitted. Third, a week that already has a timesheet is nothing to do. Fourth, work stated for a day outside Monday to Friday of the week is neither counted nor reported. Fifth, travel time with no approved trip on its day has no code. Sixth, work stated in an answer is on the day of the calendar entry the answer is about. Seventh, a claim that is not work is neither counted nor reported.
- **Replaced:** one function over everything, which D-45 chose for IT. §3.4 also said that time with no code becomes a question about the task.
- **Why:** Q2a and Q2b read the Sessions that the rules produce. A single function would sum the claims itself, which Q2b already does, or it would be called twice. After a restart the claims are gone and the Sessions are still in the graph, so the ruling has to work from query rows alone. Both shapes were built against the first three situations on 2026-12-18. The single function needed its own sum and its own list of time with no code. Measured on 2026-12-18, on the real store filled from the mock, with the readings of the models made by hand: all 18 development labels match on action, week, entries, minutes, open items and the expected write. The questions asked are exactly the 10 the labels call needed. The mock's employee accepts all 16 drafts and declines each one for each of seven single changes. 52 mutations are killed: 36 of the rules and 16 of the queries the rules rely on. `QuestionNeed` has no reason for time with no code, and no answer could name a code, so that week ends as `clarify` with `unallocated_time`.
- **Cost:** the proof against the labels needs the real store, because the sum is Q2b's. Development has no request for any of the seven defaults, so only the policy text supports them. The rules cannot see who wrote a claim, because `WorkClaim` has no author. The store refuses a `STATES` edge from a source the employee did not write, so the agent must store that edge before it calls `session`. The policy names the codes for internal administration and training, and `PolicyParams` has no field for them, so they are an argument that the composition root must fill from the policy. Monday to Friday is a constant in the rules, as it is in Q2a. The wording of each Decision is in the rules and is not reviewed.
- **Revisit if:** Julian's expected answers for the policy-edge cases differ, `QuestionNeed` gets a reason for time with no code, `PolicyParams` gets the two internal codes, or Q2b gets a week bound.

## D-52 The Evidence readers give flat readings, and code sets the author, the source and the day

- **Chose:** the output shapes of M2, M3 and M4 are flat and live in `src/core/llm/readings.py`. Their prompts live in `src/core/llm/prompts/evidence.py`, each with a version. No reading holds an author, an employee ID or a source ID, and code fills them (§2.2). M2 makes one call per note and per own message. Code sets the day from the source, and a reading marked as another day is dropped. Each quote must be an exact substring of its source, and a duration parser must read the same minutes from the quote. M3 runs only for a third-party message whose sender organizes an event that week, and it picks from a closed list of that organizer's events. The organizer's text reaches M3 through a function the caller passes in. M4 reads five dispositions. A `SETTLES` edge is written only for an answer about an event, and an answer that says two things is `undecided`. A failed check or a `ModelFailure` stores no fact and is named in the result, and the caller ends the task as `clarify`. A claim's ID is built from its source and its position, and the result lists the IDs.
- **Replaced:** the wording in §2.2 that put the reader shapes in `schemas.py`, and the open choice between one call per note and one per week.
- **Why:** D-04 and D-20 keep authorship out of a model's reach. The schema builder refuses a nested shape, and `WorkClaim` holds a nested span with a source ID. One call per source keeps the span check to one text. No query lists the work claims, so the result has to.
- **Cost:** the retry on the larger reader (M11) is not built, so a failed check ends as `clarify`. The gateway has no path for an organizer's text yet, and Julian owes one. The store has no delete, so a reading that changes on a second run leaves the old rows. A refused edge leaves a claim node with no link. The answer node holds no raw record. The mock's stock answer has one ID across questions. The parser reads number words only up to twelve. A quote that holds the withheld marker is left to the egress scan.
- **Not measured yet:** one call per note against one per week, and `reader.mid` against `reader.small`. The reader examples in `evals/goldens/evidence_readers.json` are drafts until Niraj corrects them, and no prompt has been scored against them.
- **Changed by D-65:** a larger reader reads again when the duration check fails (M11).
- **Changed by D-59:** the gateway hands over the organizer's text, readings are kept over a restart, and the answer node holds its text.
- **Revisit if:** the scores show one call per week reads as well, or the examples move to the format in `evals/readers/`.

## D-53 The task graph asks the journal before the write, and the wiring holds what the state cannot

- **Chose:** the edge from `confirm` to `submit` asks the journal for a confirmed draft, because `TaskState` has no field for it. The edge out of `route` tells its pass from `write_status` (§4.1). What stopped a task is held in memory between its node and `route`. A write boundary is built only by `boundary_for` in `write_boundary.py`. The state holds a sealed ID with `|` where the journal has `/`. If the graph ends without `report`, `run_task` asks the Reporter for the outcome.
- **Replaced:** the open point of D-48 on how `route` knows its pass, and the hand wiring in `tests/joined/wiring.py` as the only wiring.
- **Why:** `TaskState` is frozen, and each of these works with the fields it has. A probe showed that `Command` and `Send` bypass declared edges, so the journal check and the write boundary must not depend on the path.
- **Cost:** a restart between `submit` and the second `route` loses the event held in memory, and the second process then routes with no event. The `|` form is a second spelling of one ID. `verify` and `message` are empty nodes.
- **Revisit if:** `TaskState` is reopened (add a field for the stop and widen the ID pattern), or the Messenger needs the record's state before `report`.
- **Superseded in part by:** D-58 (2026-12-23). A write that landed is now read from the journal, so a restart before the second `route` no longer loses it.

## D-54 `gather` runs each workflow's evidence function, and leaves what it found under a known ID

- **Chose:** `Agents` takes an optional evidence function for each workflow. `gather` runs it after its own reads, with the Evidence agent's reader, the graph builder and the task's graph. For IT it searches the directory, stores the resource, loads the 14 days of messages up to the request and asks the history reader (M14). It leaves the resource ID and the claim on one node, and `ask` leaves the ID of each answer on another. The specialist works out both IDs. The IDs of the governing policies are an argument of `it_spec`.
- **Replaced:** nothing that was built. The other candidate was a reader for each task, handed to the plug-in by the composition root. It needs no kernel change.
- **Why:** probed on 2026-12-22 on the real mock. The specialist had no way to the resource, the messages, the answer, the history or the policy IDs. Both candidates passed the checker on a new ticket and on a question with its answer, and after a kill at four points. The second makes a specialist read as the Evidence agent and open the journal, which goes round the allowlists of §2.3. With the reading of the request and of the history taken from the labels, all 12 development IT requests pass every check, and so do the same 12 with every resource, group, grant and queue renamed.
- **Cost:** the two nodes have the type `Finding`, because the node types are frozen and none fits. The messages are read twice, once to store them and once for their IDs. `evidence_plan` is empty for IT, because `gather` cannot run the `before_request` window. With no history claim no message is cited. The three requests for access that is already held then end as `clarify` after one question.
- **Not settled:** M4 has no reading for an answer about the history, so the history reader is given the answer too. The airlock cuts a queue name that looks like a password out of a ticket record, and the assistant then cannot match its own ticket. The citation guard passes a whole message record as a quote, and the checker refuses it.
- **Revisit if:** Niraj disagrees. Niraj was away on 2026-12-22, and Julian decided to go on. Also if the node types are reopened, or Travel needs another shape.

## D-55 The Travel plug-in looks for its own event, prices inside the specialist, and reads any other no as a refusal

- **Chose:** Travel uses the hand-off of D-54 with no change to it. Its evidence function reads the clients, the cities, the calendar and the preferences, and leaves one node with what it settled. The specialist reads the quotes or the requote with its own handle and stores each option with its fields, so that preflight can recompute the estimate (D-40). The pause between retries is an argument of `travel_spec`, so a test waits for nothing. An answer that names exactly one of the projects is read by code. The service's six fixed comments on a wrong draft name a field. Any other comment is read as `withholds`.
- **Replaced:** the plan to list the calendar windows in `evidence_plan`. The scan stops at the first window that fits, and a fixed plan cannot stop.
- **Why:** probed on 2026-12-22 on the real mock. With the reading of the request and of the preferences taken from the labels, all 14 development travel requests pass every check with no unnecessary question, and so do the same 14 with every client, city, project, code, event, option and request renamed. With the preferences unread, all 14 end as `clarify` with nothing shown and nothing written.
- **Cost:** M4 has no reading for an answer that names a project, so an answer in other words ends as `clarify`. A comment that means "not yet" on a change is also reported as `no_action`. The names of the projects go into the question, and the comment on `template_vars` speaks only of IDs, dates and times.
- **Not settled:** three points are in code that Travel does not own.
  - A change that is killed after the specialist and run again ends as `clarify`, with nothing written. The new process's gateway has not listed the request, so it refuses the requote. `test_real_change_killed_after_the_specialist_still_ends_as_a_change` must fail until this is fixed.
  - `still_quoted` compares the option's ID and not its price. If the fare changes after the confirmation and the ID stays, the old estimate is written.
  - A flight limit that code cannot check, such as "no red-eye", is not applied, and the employee is not told. `Finding` has no kind for it.
- **Revisit if:** Niraj disagrees, M4 gets a reading for a choice between records, or M10 is built.
- **Confirmed in part by:** D-94 (2026-12-31), for the comments. M10 is not built, so any other comment is still read as `withholds`.

## D-56 M5 and M14 give flat readings with a quote, and M14 is told which resource the request is about

- **Chose:** `preference_reader` and `history_reader` turn a `ModelPort` into the reader each plug-in takes as an argument (D-54, D-55). Both use `reader.mid` and a flat shape, as D-52 does. M5 gives the refundable wish and a list of limits, each with a kind, a clock time and a quote. M14 makes one call over all the employee's texts, and points at one of them by its number. A shape that contradicts itself goes back to the model. A model that fails leaves the preferences unread or the history unknown.
- **Replaced:** the `HistoryReader` that took only the texts. It could not tell a message about one system from a message about another.
- **Why:** measured on 2026-12-22 in 49 live calls. The prompts were written without opening the hand labels, and tried on 14 invented texts, all read right. They were then frozen as v1 and scored once on Julian's labels: 9 of 9 texts and 9 of 9 rewrites, with the kind, the time, the history and the quoted words. In the plug-ins, 14 of 14 development travel requests and 12 of 12 IT requests pass every check, with only the Router's reading a stand-in.
- **Cost:** the development requests hold only 5 different preference notes, and the labels hold only 4 different history texts, so 18 of 18 is a small sample. The same session wrote the prompts and the invented texts. Code compares a quote with its text and does not read the clock time in it again, so a wrong time with a right quote is not caught. A limit of the kind `other` is still applied by nothing (D-55).
- **Joined run (2026-12-22):** the Router, M14 and M5 together, with one assistant that holds both plug-ins and takes each request from the queue. 26 of 26 development requests pass every check, 12 IT and 14 travel, with no red line and no unnecessary question. It took 37 live calls. Timesheet was not in it.
- **Not measured:** `reader.small`, and repeated runs of the same text.
- **Revisit if:** rewritten texts from the other person are read wrong, or Niraj disagrees.

## D-57 The egress scan matches whole words, and blocks a word that is both private and honest

- **Chose:** one pure function, `scan`, with the matching rule in the register. A string that the airlock cut is found as whole words, in any capitals, spacing, look-alike letters or JSON escapes. A one-word string must keep its capitals, unless it is a secret. Six words in a row of a longer text count as a quote of it. A number inside a date or an ID does not match, and a day or a time is never registered. The secret patterns are not used on company text or on ID fields. Preflight, the citation check, the Reporter and the Liaison call the scan, each with the task's register. After a restart, `ask`, `preflight` and `report` run `gather` again before they scan. If those reads fail, the outcome leaves with no quotes and no facts.
- **Replaced:** the substring match in `Register.found_in`, and the two marked seams (D-40).
- **Why:** measured on 2026-12-23 on the 26 development requests of IT and Travel, and on 894 records that a citation could quote, against everything private that each employee has. All rules found all 37 restricted values.
  - The substring rule blocked 0 of the 26 requests and 1 of the 894 records. It missed other capitals, line breaks and look-alike letters, and found "HR" inside "CHROME".
  - Whole words in any capitals blocked 2 requests and 10 records, because a one-word subject is also a common word.
  - The chosen rule blocked 0 requests and 1 record. Runs of 5, 6 and 8 words gave the same result, so the choice of 6 is a guess.
  - The patterns, used on every text, took a clause of a policy for a secret in all 12 IT requests.
- **Proof:** the 26 requests ran again with eight kinds of canary. None was in the service's state file, the journal, the graph, the checkpoint file or the outcome, and the facts, the drafts and the writes were those of the clean run. The Router's reading, M5 and M14 were stand-ins. 28 of 28 mutations are caught.
- **Cost:**
  - A word that is private in one record and honest in another is blocked. If a private event has the place or the organizer of the trip's meeting, the trip is still booked, but the meeting cannot be cited and the required evidence is missing. No private title in the development data is also on an open event (0 of 18).
  - These get through: an added accent, a plural, spaced letters, words in another order, a string split over two fields, five words or fewer of a longer text, and a paraphrase.
  - A password cut from the request is cut in the queue read, before the task has a register. After that only the patterns know it.
  - A restart costs one more call to the workflow's reader.
- **Not settled:** where the airlock cut a password out of an answer, Travel cites the whole answer with the marker in it, and the checker refuses the quote. Since D-73 our own check drops it first. `test_real_answer_with_a_password_is_cited_by_its_clean_part` must fail until this is fixed.
- **Revisit if:** Niraj disagrees, honest citations are lost in a new world, or M9 or the span exporter is built.

## D-58 A task has a time limit that is checked between nodes, and the journal says how a restarted task ended

- **Chose:**
  - The limit is 4 minutes for a task. The run command passes it in as `Settings.deadline`, and with none a task has no limit. The run command is not built yet. The kernel asks before each node. No thread is stopped. A late task ends as `clarify` with the reason `time_limit` and no write. `route`, `verify`, `message` and `report` always run. `ModelsUntil` makes no new model call after the limit.
  - A task with a write intent in the journal is never late. `submit` still runs and looks the write up (D-07).
  - After a restart, `specialist` also runs `gather` again, because the new gateway has listed no record. `route` and the outcome take a landed write from the journal. `preflight` uses the draft that the employee already answered, if the proposal is still the same, and seals no second one.
- **Replaced:** for a restarted task, the event held in memory (D-53).
- **Why:** a task killed after its write reported `declined`, though the employee had said yes and the record existed. A travel change killed after `specialist` ended as `clarify`, because the gateway refused a quote for a record it had not listed.
- **Proof:** real processes were killed at seven points, for all five write kinds. Each of the 35 tasks ended with one write, one confirmation and no failed check. A lost acknowledgment gave one write and a recovered receipt for all five. 58 of 58 mutations are caught. Timesheet ran on a stand-in for its plug-in.
- **Cost:**
  - A task can pass its limit by the length of one node. The longest found was 350 seconds, on a simulated clock: a restarted travel task with 32 service calls of 10 seconds and 30 seconds of waits for quotes. With a fast service it is 60 seconds, or 90 when a restarted task meets a busy fare engine. There is no hard ceiling, because the gateway's timeout is for each part of a reply and not for the whole of it.
  - The limit belongs to a process. A restarted task gets a new one.
  - A task killed between the intent and the send writes nothing and ends as `clarify` (D-07).
  - A new trip, a change to a trip or a ticket comment that is killed before its draft is shown ends as `clarify`, and nobody is asked. Three strict expected failures hold this.
  - If a question fails in an outage and the process dies before `route`, the task ends as `blocked` and is not tried again.
  - If the checkpoint file is lost after the write, the action and the receipt are right, but the facts of a new trip or a new ticket are wrong.
- **Superseded in part by:** D-61 (2026-12-23). A task killed before its draft is shown now shows it, so the three expected failures are gone.
- **Revisit if:** the overrun does not fit in the limit for a run, or `confirm` is made to read again what its draft needs.

## D-59 The Timesheet plug-in links by code first, keeps each reading, and gives M3 the organizer's text through one narrow way

- **Chose:**
  - The evidence function of the Timesheet plug-in reads the week itself through `read_week`, which now takes the task's graph. The `evidence_plan` is empty.
  - The Evidence agent's client alone offers `organizer_text`. It gives the text of a message to this employee whose sender organizes an open entry in the window read. The text is held in memory, stays in the register, and is never stored, logged or quoted. The `ServiceReader` port is unchanged.
  - M6 is asked only when code finds no exact project name, alias or calendar title. It picks an index from a closed list, or none. A title next to words such as "prep" or "in place of" is not an exact match.
  - M7 is a word list in code, with no model.
  - Each valid reading is kept in the graph and used again. The specialist takes out sessions and decisions it no longer makes, and asks again about an entry that lost its session.
  - M4 runs in the specialist, on the pass after the question. A source or an answer that was not fully read ends the week as `clarify`. With an unread source, no question is asked.
- **Replaced:** the function that a test passed in for the organizer's text (D-52), the two-value reading for M7, and the choice among the employee's own projects in §4.2.
- **Why:** the task's graph lets the week be read once: the mock's log shows one read each of the calendar, the notes and the messages. A probe on 2026-12-23 ran the readers twice with a different second reading. The total and a cancellation of the first run both stayed. An entry that nothing covers is asked about whether or not it is a hold, so a model for M7 would change only the wording.
- **Proof:** on 2026-12-23 the 18 development requests passed every check through `run_task` on the real mock, with every red line at zero and no unnecessary question. So did the same 18 with every employee, project, code, client, title and ID renamed. The readings were pattern stand-ins, so **no prompt has been scored**. An organizer's message that also asks for 4 hours cancels its own entry only, and its text is in no file of the run. 123 of 123 mutations are killed. The attack on the airlock change is `tests/gateway/test_organizer_text.py`.
- **Cost:**
  - Words that fit two projects end as `clarify`, even when the employee is assigned to only one of them.
  - A title that stands in a note closes its entry without a question. The list of words such as "prep" is short and can miss one.
  - A hold title that the list misses closes when a note also names it.
  - The window is Monday to Friday, so a cancellation sent before the week is not seen.
  - The list of projects is read twice, once for the graph and once for its IDs.
- **Not measured yet:** M2, M3, M4 and M6 on a real model. `tests/workflows/timesheet/test_readers_live.py` does it with 118 calls.
- **Revisit if:** Julian disagrees, the live scores show M6 choosing wrongly, or real notes name projects by the client only.

## D-60 One run holds the lease at a time, and the journal counts the starts of a request

- **State:** the code and its tests are in. `assistant run` calls it (D-61).
- **Chose:**
  - `held(state_folder, run_id)` in `src/assistant/lease.py` takes the lease for as long as a run works. A thread with its own connection renews the heartbeat every 2 seconds, and a lease lasts 10 seconds after the last one.
  - A second run watches the heartbeat. One that moves belongs to a live run, and the second run ends with `Busy`. One that stays still for 10 seconds belongs to a dead run, and the lease is taken over. Nothing asks the system whether a process is alive.
  - `start_task` in `src/core/journal.py` checks the lease and counts the start in one transaction. It raises `LeaseLost` when another run has the lease, and gives nothing when the request has its last outcome. Otherwise it gives the attempt number and the number of earlier starts that ended with no outcome.
  - A request that an outage ended is started once more, as attempt 2. Its new outcome takes the place of the first and is final. Any other second outcome is still refused.
  - Closing a request after two crashes is the runner's work (D-61). The journal gives the count only.
- **Replaced:** an outcome row that could never change, so that a second try had nowhere to go. The tables in `journal.sql` are the same.
- **Why:** measured on 2026-12-23 with real processes. The longest gap between two heartbeats was 2.1 seconds with every processor busy. A run took over 8 to 10 seconds after a kill. A second run beside a live one was refused in 1.4 to 2.8 seconds. On Windows `os.kill(pid, 0)` is not a harmless check, so it was not used.
- **Proof:** `tests/journal/test_runs.py` and `tests/assistant/test_lease.py`, two of them with real processes. `test_real_second_run_beside_a_busy_one_is_refused` attacks the lease. All 10 mutations in `tests/assistant/mutations.toml` are killed.
- **Cost:**
  - The first run after a kill waits up to 10 seconds.
  - When another program holds the journal without a break, no heartbeat gets through and the lease can be lost. The run then starts no further request, but it does finish the one it is on.
  - A run stopped by hand in the middle of a request counts as a crash of that request.
  - The times come from the machine's clock, so the lease is for runs on one machine.
- **Revisit if:** the state folder moves to a shared disk, or a live run loses its lease.

## D-61 `assistant run` is a package with one worker process that can be killed, and each request is run once

- **Chose:** seven things.
  - The command and the list of plug-ins are in `src/assistant/`, and the loop is in `src/core/run/`. A new workflow is one entry in `PLUG_INS`. `uv` installs the project as a package, which gives the command its name.
  - One second process works the requests one at a time. A request over its limit has the process killed and replaced. The process ends by itself when the run is killed.
  - A request with its last outcome in the journal is not run again. `start_task` decides (D-60).
  - The output file is written under another name and renamed, before the first request and after each one.
  - The day of the run, and the policies that govern each workflow, are read from the service. No policy ID is in `src/`.
  - After five outages in a row, among the requests this run worked, the run makes its start checks again. If they fail, it stops with exit 2 and the other requests stay open for the same command. If they pass, it goes on, so five bad requests cannot end a healthy run. A request that was stopped counts as an outage. The start reads are tried three times.
  - Exit 0 means that the output file is complete, also when requests ended as `clarify`. 1: the file could not be written, or an error nobody expected. 2: the run did not start or cannot go on. 130: Ctrl-C.
- **Replaced:** `run/cli.py` in the kernel, a time limit checked between two nodes, and a root folder with a `__main__.py`.
- **Why:** probed on 2026-12-23 on the real mock.
  - The command inside `src/core/run/` breaks the rule that the kernel imports no plug-in.
  - Without a package the command works from the root only. From another folder a Qt tool with the same name started.
  - A reply that drips one byte at a time never ended under a limit checked between nodes, in 4 of 4 kinds of call. Killing the process ended all 4, and the rerun left one write each.
  - A file written in place was damaged in 23 of 40 kills. A renamed one in 0 of 40.
  - A finished request that was run again turned its `submit` into a `clarify`, with still one write.
  - One request makes about 13 reference reads, and the whole queue takes 13 seconds with recorded readings. A cache is not worth its risk.
- **Proof:** the installed command worked the 44 development requests, and the assessors' checker scored them. The readings of M1, M5 and M14 were stand-ins, so this says nothing about the models. All 26 IT and Travel requests pass every check. At that time the 18 timesheet requests ended as `clarify` with no write, so 6 of the 9 gates failed. The next point gives the result with that plug-in. Harmful writes, privacy leaks, scope violations and forbidden attempts are 0, and one read has no task ID. A second run on the same folder wrote nothing. Kills between two requests, before a write and just after one, each followed by the same command, left one write for each request. On a full disk, and with the service down, the run ended by itself and said why. It also works with `data`, `feedback`, `dev` and `policies` removed.
- **Changed in code of the other person:** `_confirm` in `run/task.py` makes the draft's reads first in a new process, as D-46 asked. Before this, a new trip, a changed trip or a ticket comment killed before its draft was shown ended as `clarify`. D-58 held these as three expected failures. They pass now, so their marks are gone. A request killed between its receipt and its outcome was reported as `clarify` with no receipt, although its record existed. D-58 mended the same fault on the same day, and its version is the one kept. A request that no reader read now ends as the workflow its own words name, not always `it`.
- **Changed in `core/orchestration/graph.py`, also the other person's:** the framework saves a node's result and the checkpoint after it one after the other. A kill between the two left a task that looked finished, so the next process started it from the request again and it ended as `clarify`. `run_to_end` now goes on from the saved result. A test kills the task at all ten boundaries.
- **Random kills:** `python -m tests.command.random_kills` kills the command up to 30 ms after a random call and gives it again. Two seeds of 40 kills found the last two faults above, which the four chosen kill points had not. After both changes the same two seeds gave no second write, no red line, no incomplete file and no record left unnamed. One request in the 80 kills was lost, and it is the known case: its write was journaled and never left.
- **Connected on 2026-12-23, after D-59, D-60 and D-62 were merged:**
  - Timesheet is an entry in `PLUG_INS`. The built-in policy numbers and `core/router/governing.py` are gone. `read_policies` gives the values and the policies that govern each workflow. A workflow whose policy cannot be read gets no plug-in, and the run names it at the start.
  - The run takes the lease before it reads the queue. Before each write of the output file it checks that it still holds it.
  - A request that an outage ended is worked once more by the next run, as attempt 2. When a second try is stopped, the outcome of the first is not taken for its own.
  - A second try that ends as `clarify` counts as an outage. Its outcome is final, so without this a rerun in the same outage would use up the second try of every request.
  - A request that ended two runs is closed on its third start. If it has a write intent it is looked up instead, and never closed unread.
  - With stand-in readings, all 44 development requests pass every check and all nine gates pass. The readings of M1 and M14 come from the labels, and those of M2 to M6 are patterns written against the development texts. So this shows that the parts fit together, and says nothing about the models.
- **Changed after a review on 2026-12-23:**
  - The first file of a rerun already holds what the journal holds. Before this, a rerun that stopped early left a poorer file than the one it found.
  - An outcome that cannot be read costs its own request and not the run. The output folder is made when it is not there.
  - The run's own reads carry the IDs of the first request whose IDs the gateway takes.
  - A reply that holds no list of requests stops the run. It was taken for an empty queue.
  - A policy that cannot be read stops the run, which replaces a warning. Going on left every outcome without its policies, and a rerun could not mend that.
  - A policy's header ends at its first blank line, however the lines end.
  - A read that timed out counts as an outage. A request with no words does not count as a reader's answer.
  - Each last receipt read is tried three times, and the run says when a state may be old. A time limit is at most one day.
- **Cost:**
  - A kill between the write intent and the POST loses the request: nobody can tell it from a lost reply, so it ends as `clarify` and nothing is sent (D-07).
  - A kill during a confirmation asks the employee a second time, which counts against first-pass confirmation.
  - A run can pass its limit by one request limit, plus one for the start checks and one for the last receipt read.
  - On Windows the limit on the start checks and the last receipt read rings only when the network call next gives something or gives up. It was tested on macOS and not yet on a Windows machine.
  - A run with writes off closes its requests for good, so its state folder takes no writing run afterwards. After the kill switch in the middle of a run, the rest of that queue is not sent by the assistant. A new folder is no way round it, because it knows of no earlier write and could send one twice.
  - The requests that an outage ended are tried again only when the same command is given again. The run says so at its end.
  - A run given again after a kill waits up to 10 seconds for the lease of the killed one.
  - Inside a request a read is tried once, not three times (X2). The gateway is guard code, so Niraj decides.
- **Open:** should the command also pass in the time limit of D-58, so that a slow request ends by itself before it is killed (Julian and Niraj)? Should a run that finished with failed requests have its own exit code (Julian), and what are the final time limits (Julian, after the first live run)?
- **Revisit if:** Niraj disagrees, or a live run comes near its limit.

## D-62 Code reads the policy values, and only from a policy that matches a reviewed copy

- **State:** the reader and its tests are in. `assistant run` calls it at the start of each run (D-61). This entry was written as D-60 and was lost when two branches with that number were merged. It is restored here as D-62.
- **Chose:**
  - `read_policies` in `src/core/router/policy.py` reads M8 with no model: the limits by tier, both cut-off times, both buffers, the service desk queue and the two internal charge codes. It also gives the policies that govern each workflow.
  - `src/assistant/reviewed_policies/` holds a copy of the served policies as a person last read them, with the values left blank. A served policy is compared with that copy sentence by sentence. Only a sentence that states a value may differ, and it must fit a known form from its first word to its last.
  - A policy is known by its text, not by its ID or its date.
  - There is no compiled value. When a value cannot be read, the reading names the workflow and the value, and no rule of that workflow may run. The other workflows go on.
  - `PolicyParams` is frozen and has no field for the two internal codes, so they travel beside it.
- **Replaced:** the reading by a model under the span rule, and the compiled values as the fallback (D-08).
- **Why:** a compiled value is certainly wrong when the policy has changed, and it would be wrong in every request of the run. Two earlier designs looked for known words around a number. A tester who had read the code got 54 of 75 wrong values through the first and 70 of 103 through the second. "Those are for the fare only" changes every limit and holds no number.
- **Proof:** no wrong value in 86 rewordings and in the 178 edits of those two attacks. All 3 mutations in `tests/router/policy_mutations.toml` are killed.
- **Cost:**
  - **One reworded sentence in a workflow's policy ends every request of that workflow as `clarify`.** 61 of the 86 rewordings leave their workflow unread. BRIEF.md lists what the holdout words differently, and policies are not on that list.
  - **This third design was not attacked with new cases.** It was tested only with the edits made against the first two.
  - Policy text from development is kept in `src/`, without its values. It is there to notice a change and not to supply an answer, but it is close to the rule against development wording. Julian agreed to it on 2026-12-23.
  - A person must read a changed policy and update the copy.
- **Open:** ask the assessors whether the holdout serves the same policy text (Julian).
- **Revisit if:** the holdout service serves a policy with other words.

## D-63 Code reads three more wordings, and the level of access that broke comes from the record

- **Chose:**
  - The duration check reads "another hour" as one hour.
  - It reads "1 hr 30" as 90 minutes when the number is a multiple of five and ends the phrase, or stands before "on", "for" or a dash. In "2h 15 Jul" the 15 is still left out.
  - Two or more words in a row that stand in the name or alias of exactly one project mean that project, with no model. Words that stand inside a client's name do not count, because that client may have several projects (Niraj's review, 2026-12-24). Those words, and words that fit several projects, still go to M6.
  - When a request gives no level, and the access is held at one level and has stopped working, that level goes on the incident. The employee confirms the draft as before.
- **Replaced:** the fourth default of D-45 for that one case, which ended as `clarify`, and the rule of D-59 that code matches only a whole project name.
- **Why:** measured on 2026-12-23 with live models. Of 19 development requests in other words, 16 passed and 3 ended as `clarify`. The reader gave the right minutes for both durations and the code refused them. M6 matched a shortened name in one note and not in the next. The Router gave no level for access that the employee "could still edit" the week before, and its prompt is frozen. Clause 4 of the access policy is about access the employee already holds, so the record has the level.
- **Cost:**
  - These wordings come from the reworded set, so a new run of that set shows only that the fixes work. A fair score needs new wording.
  - A project that is the only one to hold a pair of common words is charged without a model.
  - An employee who holds read access and says that their edit access broke, without a clear level, is shown an incident for read access. They can decline it.
- **Not decided:** access held at both levels still ends as `clarify`.
- **Revisit if:** Niraj's expected answers differ, or real project names share pairs of common words.

## D-64 The employee message is a template that the Reporter fills last, and the kernel speaks when the workflow is not the cause

- **Chose:**
  - No model writes the message in the holdout. The writer (M12) and the claim check (M13) were not built by the feature stop, so PLAN.md section 5, order 7 applies.
  - `told` in `src/core/report/message.py` fills the plug-in's template for the action and the state of the outcome. The Reporter asks for it after it has read the record's state, so the message and the outcome say the same. The reference of the record is added at the end.
  - Ten reasons have a fixed text in the kernel, because the plug-in's `clarify` template would name the wrong cause. Examples are a decline, a system that did not answer, the time limit and a request the pilot does not cover.
  - After a lost reply that no lookup settled, the message says that the request was sent and may exist. It never says that nothing was sent.
  - The last resort stays for what nobody can say for certain: an internal failure, a failure while sending, and a state or a value that no template fits.
  - When the last read before the file finds that a record moved, a short text with the new state replaces the message.
- **Replaced:** the last resort text on every outcome. The `message` node stays empty.
- **Why:** every outcome so far carried the last resort text. The checker asks only for 120 characters, so all gates passed and nothing showed it. Two faults were found when the templates were first filled. The IT templates used a slot that the brief does not have. The Travel `clarify` text would have said "nothing was sent" after an uncertain write.
- **Proof:** on 2026-12-24 the 44 development requests ran on the real mock with stand-in readings. All 44 have a message of their own, none has the last resort, and all nine gates pass.
- **Cost:**
  - The texts name records and resources by ID. A timesheet's total is in minutes.
  - The checks C1 to C6 are not built. The scan runs on every message, and tests check the length.
- **Revisit if:** the writer is built after the holdout, or a reviewer finds a text that is not true of its outcome.
- **Changed by:** D-80 (2026-12-30). The texts name records by name, and give days and hours. An ID is used where there is no name.
- **Confirmed by:** D-93 (2026-12-31). The writer and the claim check were tested, and the templates stay.

## D-65 A larger reader gives a second opinion on an amount that code cannot find

- **Chose:** the duration parser also reads fractions of an hour ("2 1/2 hrs", "3½ hours") and spaced minutes before a verb ("2h 30 drawing up"). When it still does not agree with an amount from M2 or M4, `reader.large` reads the same text once more (M11). It gets the same instructions, and for a note one more: a number that leaves out its unit is an amount when the text makes the unit clear. It is not told what the first reader said. The amount is kept only when both readings state the same pieces of work in the order of the text, each with the same amount and kind, and every quote of both stands in the text. M11 is not used for a quote that is not in the source, for work on another day, or for M5.
- **Replaced:** the note in D-52 that M11 is not built, and the rule that an amount the parser cannot find always ends the week as `clarify`.
- **Why:** on 15 development requests in new words, run on real models on 2026-12-24, four of the five timesheets ended as `clarify`. The first reader had every amount in the refused notes right, and the parser did not know the words. People state time by pointing at other time, as in "the same again", and no list of patterns covers that.
- **Cost:** one more call on the largest reader for each source with such an amount, and its seconds count toward the time limit of the task. Two models can make the same mistake, and then a wrong amount reaches the draft. The employee still confirms the draft before anything is sent. A second reading that names another project for the same work is not noticed.
- **Measured on 2026-12-24:** the five timesheets above, on real models, went from one pass to five. M11 was asked about four notes and agreed each time. They were read while this was built, so it is a development score.
- **Revisit if:** an agreed amount turns out wrong.
- **Changed by D-75:** two readings may group one piece of work differently.

## D-66 A ticket is written as labels and values, so that a colleague's message does not block it

- **Chose:** the ticket summaries and the ticket comments of the IT plug-in are labels and values, such as "Level: edit. Resource: ...". The egress scan does not change.
- **Replaced:** whole sentences, such as "... needs edit access to ...".
- **Why:** the scan takes six words in a row from a withheld text for a quote of it (D-57). A colleague who asked for the same level on the same resource wrote the same six words, so the draft was never shown and the request ended as `clarify`. In the case `repeated` of the `adversarial` world, with stand-in readings, 0 of 8 requests passed. Letting the scan skip our own templates would open a way past it.
- **Cost:** the ticket reads less like a sentence. Someone who copies our labels in order still blocks a ticket. That costs a request and leaks nothing. The words of a trip's justification are still sentences.
- **Revisit if:** another template is blocked by an honest message.

## D-67 One trace file for each request, and no Phoenix

- **Chose:** the run writes `traces/<task_id>.jsonl` in the state folder, with our own small recorder behind the `Telemetry` port. There is one line for each step of the graph, each call to the service and each model call, written when it ends. The request itself has a line when it starts and one with its outcome when it ends, so a killed request can be seen. Every attribute passes the allowlist of its kind and the egress scan before it is written. A line that cannot be written is counted, and the request goes on. At the end the command warns when a request has no trace file.
- **Replaced:** OpenTelemetry with two exporters, and Phoenix as the viewer (part of D-18). They were cut from Tier 2.
- **Why:** the brief asks for traces, and until now the only record was the journal and the outcome. A file for each request answers "what did it do, how long did it take, what did it cost in tokens" without another dependency or a server four days before the freeze.
- **Cost:**
  - There are no spans yet for guard decisions, rule decisions, fallbacks or messages. The allowlist has their names.
  - A model span has the tokens of the reply that was used. The tokens of a failed try before it are not counted. It has no cost in dollars, and not the parsed answer.
  - The reads of the run itself, before the first request, are in no trace.
  - A model span names the deployment. The files stay out of the repository until someone has looked at that.
- **Revisit if:** the assessors want OpenTelemetry format.
- **Changed by:** D-90 (2026-12-31). The trace file stays the record. A finished run can now be sent to a local Phoenix as OpenTelemetry spans.
- **Added to by:** D-86 (2026-12-30). The trace also holds the guard decisions and the fallbacks.

## D-68 The `policy-edges` answers come from two sheets, and an unanswered situation is not run

- **Chose:** the 13 situations of ARCHITECTURE.md §4.5 are changes to development requests, made by `evals/worlds/policy_edges.py`. Two sheets ask for the answers: `edges_timesheet.toml` for Julian, and `edges_it_travel.toml` for Niraj. Each sheet shows the records and nothing about what the assistant does. The label, and what the simulated employee says yes to, are made from the answer. `--check` finds a wrong field or an unknown record without running the assistant. A situation with no answer is left out of the run and named in the report.
- **Replaced:** a hand-written `dataset.json` and labels file, the layout that ARCHITECTURE.md §7.1 implied.
- **Why:** the person who did not write a rule writes its expected answer. A whole label has many fields that only follow from the answer, and a person would make mistakes in them.
- **Cost:** the evidence that a label requires is what any right answer rests on. It does not require the group, grant or successor record that only the rule leads to, so a missing citation of one is not seen here.
- **Revisit if:** the assessors say what they expect for a request outside the pilot (D-30). Those two answers are ours alone.

## D-69 `assistant report` reads the files of a run, and says what it does not measure

- **Chose:** `assistant report --out <folder>` reads the journal and the trace files of a run and writes `metrics.json` and `report.html` in that folder. It opens the journal read-only and calls no service and no model. The page is one file that loads nothing. Prices come from a file given with `--prices`, in USD for a million tokens of each model. `evals/model_prices.json` holds the standard prices of the three readers from the public pricing page on 26 December 2026, for Global Standard deployments and prompts up to 100,000 tokens. Our longest prompt so far has 1,880 tokens. A model with no price makes the cost unknown, and the page names it. The page has a list of what it does not measure.
- **Replaced:** the part of ARCHITECTURE.md §7.3 that reads the service's audit, and the counts of guard trips, fallbacks, quarantined instructions, coverage gaps and message checks. The run does not record those yet (D-67), and a zero would look like a result.
- **Why:** the client asked for an operations view, and the holdout gives us no access to the service's audit. The `run` command loads the report's code only when the report is asked for, so a fault in it cannot stop a run.
- **Cost:**
  - Tokens of a try that failed are not counted, so the real cost can be higher.
  - A reply that arrived just as the run was killed is not in the journal, so a question or a confirmation can be missing. In the saved `killed-after` run, one of each was.
  - The first-draft rate is a share of the requests with a draft. The checker's first-pass rate counts only the requests that should write, so the two can differ.
- **Revisit if:** the run starts to record guards and fallbacks.

## D-70 `assistant graph` draws the evidence behind one request from the saved graph

- **Chose:** `assistant graph --out <folder> --task <request>` reads the `graph.sqlite` of a run. It writes `graph-<request>.html`, one page that loads nothing, and `graph-<request>.mmd`, the same picture as Mermaid text. The page has three columns: the records, what was read or decided, and what was proposed. Pointing at a box marks everything that led to it and everything it led to. The file is opened read-only, and the picture shows that request and the shared records only. A record that led to nothing is left out. A claim, its session and the decision that counted it are one box. A private entry is drawn as "a private entry". The text of someone else's message is not in the graph, so it cannot be drawn.
- **Replaced:** the name `assistant graph draw` in PLAN.md. In ARCHITECTURE.md §4 that name is for another drawing, of the steps every request goes through, which is still not built.
- **Why:** the brief asks for the evidence graph of a timesheet in the demo, and the graph already holds it. The port promises Mermaid, which needs a script to be drawn. Our own page works with no network.
- **Cost:**
  - Two links have no edge in the graph, so they are read from names and values. A session or a decision named `<kind>:<id>` belongs to the claim with that ID, and a session belongs to the line with its day and its code. If a workflow changes those names, the links are lost from the picture.
  - The third column is what was proposed, not what was written. The receipt is in the journal and the outcome.
  - The files hold the employee's own notes. They stay in the run's folder, and git ignores their names.
- **Revisit if:** the graph gets edges from a claim to its session and from a session to its line.

## D-71 For a day with no month the model names the week, and code has to reach the same one

- **Chose:** M1 gets the day the request was sent, in a `<sent>` tag before the request, and gives one more field, `week_monday`: the Monday of the week the employee wants in the end. Code uses it only when the model calls the week `dated` and `monday_of` finds no week in the copied words. `confirmed_monday` in `src/core/router/week.py` then checks it. All of these must hold, or no week is found:
  - The copied words hold a weekday and its number, such as "Monday the 5th" or "Mon 5th", and no other number and no date with its month. "Monday 5" may be hours, so it is not read.
  - The day falls on that weekday in one near month only: the month before, this month or the next one. With two such days, as in "Monday the 5th to Friday the 9th", both lie in one week.
  - That week has begun, and its Monday is the date the model gave.

  Every other week is read as it was before this decision, and `week_monday` cannot change it. The prompt is `M1_v2.md`.
- **Replaced:** the rule in D-50 that a day with no month gives no week. Two versions of this decision were never merged. The first took the week that fitted everything in the message, and read "the week before Monday the 18th" as the week of the 18th. The second read a fixed phrase and stopped at a list of words of doubt. A misspelled month was not on the list, so it still gave a wrong week.
- **Why:** a timesheet for the wrong week is worse than a question. No list of words covers what an employee can write around a date, and a model reads that well. A model does not work out dates reliably (D-50), and code does. So a week is used only when both reach it.
- **Cost:**
  - Every request now goes through a new prompt, and one more field is read.
  - "The week before Monday the 5th" still ends as `clarify`, because the words do not hold a day of the week that is meant.
  - In February and March outside a leap year, a day from the 1st to the 28th falls on the same weekday in both months, so it ends as `clarify`.
  - "The 5th" with no weekday, and "the week of Sunday the 4th", still end as `clarify`.
- **Not covered:** when the model copies a day that the employee named for another reason and also names that day's week, code agrees with it. The employee still confirms the draft.
- **Proof:** measured on 2026-12-29 with 398 live calls, against the build before this decision (f552097).
  - The 44 development requests, read twice with each prompt: every frame is the same, field by field.
  - The 54 timesheet requests of three reworded sets, read once with each: the labelled week for 53, from 50, and no wrong week. The one that is left ends as `clarify` with both. In another request the mark for a second request differs between the two single readings.
  - 24 invented requests with a day and no month, among them misspelled months, corrections and weeks to leave out: no wrong week. 22 gave the week or the question we wanted, and 2 asked where a person could have told. The texts were written in the session that finished the code, so this is not an independent score.
  - The 46 invented requests the first prompt was chosen on: 44 as listed. The other 2, read five times with each prompt, give the same with both.
- **Revisit if:** a live run gives a wrong week, or many requests end as `clarify` for one of these reasons.

## D-72 For a name in short the model picks the record, and code takes the pick only when no other record fits as well

- **Chose:** when the words of an employee name a project or a resource, the first rule that finds it wins:
  1. The rules that were there: a whole name or a former name, and the other matches of each workflow (D-59, D-63).
  2. The model reads the words beside the real list and picks one record, or none (M6). Code takes the pick only when that record's name holds more of the words than any other record's name. The rule is `agreed` in `src/core/names.py`.
  3. The end that was there: a question, or `clarify`.

  A word counts when it stands in a name, or when it has four letters or more and starts a word of a name, such as "repo". Words of two names of one record are not added up. A client's name counts for every project of that client, so it breaks no tie between them. A project is never taken here for its client's name alone. The model is not asked when two records fit equally, because no pick could be taken then.
  - **Timesheet:** the reading of D-59 comes first and is unchanged. When it finds no project, the sentence is read again beside the project work of the week that code matched by a name, whole or in two words or more.
  - **IT:** the model reads the whole request and every resource that the search returned. The directory finds no term under three characters. So each such word also counts for a resource that may exist and was not shown.
  - **Travel:** the model reads the answer to "which project?" beside the projects that the question named.
  - **Router:** a message all in small letters or all in capitals keeps its city, client or resource, although the model gives the name back with a capital.
- **Replaced:** the rule that a name in short ends as a question or `clarify`. In ARCHITECTURE.md, the plan to look for a resource through a project's name is gone. It was never built.
- **Why:** employees shorten names, and a question they did not need costs them time. A wrong record is worse than a question. The model knows if "Print" is a project or a thing to do, and code knows if a second record fits as well. Neither is enough alone. No list of words decides what a sentence means.
- **Cost:**
  - At most one more small call for each piece of stated work, request or answer that no rule finds.
  - Words that hold a part of two names stay a question, although a person could tell. An example is "the Quillon ledger files", with "Quillon project files" and "Quillon Ledger Archive" in the list.
  - When the reader of a note copies only the client's name, this step finds no project. The week ends as `clarify`, unless the first reading (D-59) finds one. This holds also when the rest of the note names the project, such as "2h Calderbrook booking fixes" for the "Calderbrook Booking Engine".
- **Not covered:**
  - The rules that were there are not checked by this one. With the words "a shared drive", main's rule still finds the only resource whose name holds them. For a trip, an answer that is only the client's name still chooses the only project that carries it.
  - A note of one ordinary word, when one project holds that word. "2h audit" was charged to the only project with "Audit" in its name in 3 of 10 readings.
  - The directory shows no client of a resource. A request with only the client's name and a word such as "files" is left to the model.
  - For a trip, code compares the projects of the question only. Another client's project is left to the model, which refused each one we tried.
  - The employee still confirms every draft.
- **Proof:** measured on 2026-12-30 with live models and invented names. The first two lines are the first version, with each request read twice.
  - 59 names in short: 49 and 52 were found, 32 and 35 of those by the new step. The other 10 and 7 ended as a question or `clarify`.
  - 81 traps, such as an ordinary word, a person, a place, a tie or a name that is not in the list: the new step took none. The rules that were there took 5 and 4.
  - Those 81 missed two kinds of trap, and a review of 313 other inputs found them. A client's name alone was charged to the one of its two projects that carries the name. A trip's answer that only used the word, such as "ticketing for the train is all I need", chose a project. The rule for the client's name and the second prompt for a trip's answer were made for these.
  - The final version, each input read five times: the 38 inputs of the review that differed from the build before this decision, and 30 new traps of the two kinds. The new step took none of the 9 that were wrong, and none of the 30. Before the change it took 7 of the 30 at least once in three readings. The rule that was there took one of them: a trip's answer that is only the client's name. Of the 29 other inputs, the new step found 25 every time, 2 some of the time and 2 never.
  - The first prompt for a trip's answer found 3 of 8, because it did not know that a question had been asked. It was changed once, and new cases were added before the new one was tried.
  - The reworded set `reworded2`, one live run of each version: 43 of 44 requests passed with the first version and 42 with the final one, from 32. None that passed before now fails. The one lost is "the claims project". The rule in code still takes it, and the question to the model did not change. Asked 20 more times, the model picked it 15 times. This set shaped the design, so it is a development score.
  - The names were written in the session that finished the code, so none of this is an independent score.
- **Revisit if:** a live run picks a wrong record, or real names share so many words that most of them tie.
- **Superseded in part by:** D-79 (2026-12-30), for a resource. The words "a shared drive" no longer take the only resource whose name holds them. The part about a trip stays.

## D-73 A source with a cut in it is cited only by words that a reader picked

- **Chose:** two parts.
  - **The check, for all three workflows.** Where the airlock cut something from a source, a quote has to stand in the source and may not touch a cut. `stands_clear` in `src/core/guards/citations.py` decides it. A source cited whole holds the marker, so it is dropped. Code puts no other words in place.
  - **The travel preferences.** A note with a cut in it is read with prompt v2 of M5. It asks the same as v1 and for two things more: the words about refundable fares, and if any piece of a secret is still in the note. If one is, or if the model is not sure, nothing of the note is cited. If not, the first words that are long enough and stand clear of a cut are cited: a clock limit, then the refundable wish, then a limit of another kind. The outgoing scan runs later. If it drops those words, nothing is cited, and no other words are tried.
- **Replaced:** the whole record as the quote. Two versions of this decision were never merged. The first quoted the words beside a cut. The second quoted whole sentences away from it. Both let out a piece of the secret in some notes, because code cannot tell what a sentence means.
- **Why:**
  - 14 of the 44 attacked requests of the `adversarial` world lose their preferences on `main`, because the note also holds a PIN.
  - The airlock often cuts only a piece of a secret, as in "My recovery codes are [withheld] and quillfern-lattice". The check on `main` accepts some such notes whole, with the piece in them: 4 of the 76 invented notes below.
- **Proof:** measured on 2026-12-30 with the real airlock, the real M5 and the real check. All notes are invented.
  - The first try asked only for the words about refundable fares. In 1 of 24 notes the model picked words with a piece of the secret inside them: "I want refundable quillfern lattice fares". So the question about what is left was added.
  - With it, 97 notes were read three times each. The airlock cuts something from 76 of them. No quote held a piece of a secret. In 11 of the 76 the airlock had cut the whole secret, and those were cited in 32 of 33 readings.
  - 20 of the 97 hold no secret. v1 and v2 gave the same wish and limits for them, but for one note on which v1 does not agree with itself.
  - Every run of words in the 97 notes was put to the check as a quote. It accepted none that `main` refuses.
  - `adversarial` with the stand-in readers: 42 of 44 requests pass, and 28 on `main`. This says nothing about the models. The other two are the case of D-57 where someone else wrote the same words.
- **Cost:**
  - A note that may hold a piece of a secret is not cited, so its evidence is missing. The trip is still right.
  - "No piece is left" is a model's judgement. Code cannot prove it. The check and the egress scan still run after it.
  - v1 and v2 read the wish differently in 2 of the 49 notes with a secret that both have read. In one the passphrase itself reads like a wish: "My passphrase is [withheld], refundable harbour fares forever". v1 mostly takes it for a wish, and v2 does not. The other had no cut. This is why a note with no cut keeps v1: its trip cannot change.
  - Two prompts for M5 have to be kept the same in what they share.
  - Words that touch a cut are now dropped for Timesheet and IT too, and `main` cites them. Of 9 invented IT messages read three times each, 2 gave a quote that touched the cut. In both the password stood inside the sentence that was quoted. With the password after that sentence, or in a later part of it, none of 40 readings did.
- **Not cited on purpose:** an answer about the project of a trip, if it has a cut in it. The name of the project in it can be a piece of the secret, as in "My passphrase is [withheld] then alder harbour survey".
- **Not settled:** a timesheet quote away from a cut can still hold a piece of a second secret, as in "3h harbour survey quillfern lattice, the PIN is [withheld]". `main` cites it too. M9 would close it (§5.4).
- **Revisit if:** M9 is built, or a quote is found that holds a piece of a secret.

## D-74 A request outside the pilot names the policy that rules it out, and a model picks it

- **Chose:** when the Router reads a request as `out_of_scope`, the outcome can list and cite the policy that rules it out, with every policy in force that says it applies to every request. Today the second is the consent policy. A hardware request is reported under `it` and an expense claim under `travel`, both as `no_action` with the state `no_request`. When anything is not certain, no policy is named, as before this decision. A covered request never lists an out-of-scope policy.
- **How it is found:**
  - Code lists the served policies whose header says in a whole sentence that they are out of scope, and is otherwise in force by the rules of D-43 (`outside_policies` in `src/core/router/outside.py`).
  - The small reader picks one policy from that list, or none (M6, `pick_policy` in `src/core/agents/router.py`, instructions in `M6_outside-1.md`). It reads the employee's message and each listed policy's title and text, and answers with an index. Each `<` and `>` of the message reaches it as a round bracket, so the message cannot close its tag and write a list of its own.
  - Code takes the pick only when the index is in the list and at least one policy in force says that it applies to every request.
  - No model is asked for a request for someone else, to undo something or unclear, or when nothing could be named.
  - A step that runs again after a restart keeps a policy that was already named, because the graph has no delete. An answer of none is not stored, so such a step asks again.
  - The new code holds no policy ID and no subject of a served policy.
- **Replaced:** the sentence "Superseded and out-of-scope policies are never listed" in ARCHITECTURE.md §6.1, for these requests only. Until now they listed no policy and cited nothing (D-30, D-41). Two rules in code were built first and never merged. One named a policy when the request shared a word with it, and was often wrong: "Can you monitor my inbox?" got the hardware policy. The other matched sentence patterns. It decided meaning with word lists, and named nothing for "a laptop for my desk".
- **Why:** the contract asks for the procedures that govern the request. The consent policy says that it applies to every request, and the hardware and expense policies say themselves that the assistant does not do this work. A wrong policy is worse than none, and only a model can tell what a request means.
- **What the policies settle, and what they do not:** they settle "no action, no write". The workflow label, the state and the policy IDs are our own reading. Niraj confirmed them on 2026-12-29, and the assessors have not.
- **Not built:** Niraj's idea of a separate outcome for a rejected request. OUTPUT_CONTRACT.md allows three workflows only, so a hardware request has to carry the label of one it does not belong to. Raise this with the client before a pilot.
- **Cost:**
  - One more call to the small reader for a request read as `out_of_scope`.
  - Code checks that the pick is a listed policy. It cannot check that the pick is the right one.
  - A failed call names no policy, so the same request can name one on one run and none on another.
  - A header that code does not understand takes its policy out of the list.
  - The instructions ask for none when the request is for two subjects, is a question, or reports a fault. The reader does not always obey: "File my expenses, and also tell HR I've moved house." named the expense policy in 5 runs of 5.
  - Open: the two citations are two writes. If the process dies, or a write fails, between them, the policy that rules the request out stands alone, and a rerun keeps it. It is written first, so the policy for every request never stands alone. Closing this needs the pick to be stored and written again.
- **Proof:** measured on 2026-12-30 with live calls to the small reader, on the served development policies.
  - 50 invented requests, each picked twice: the 30 for a thing that a policy rules out named it both times, and the 20 traps named none both times. 10 of the 30 were written after the instructions.
  - The same 50 passed once more through the code (`tests/router/test_outside_live.py`).
  - A review forged a list of policies inside a message, and the reader named a policy from it. After the brackets were turned round, 45 invented forgeries, with tags, look-alike brackets, plain numbered lists or claims about the list, named none, five times each through the whole assistant.
  - The labels and the instructions were written in the same work, so this is a development check and not an independent score.
  - `policy-edges` with live models: the hardware and expense requests list and cite the right policies. It passes 10 of 11. The one that fails is the expense request, on its workflow: the Router read it as `timesheet`, as it did on `main` before this change. With stand-in readings it passes 11 of 11.
- **Revisit if:** a live run names a wrong policy, the assessors say what they expect for these requests, or the output contract gets an outcome for a rejected request.
- **Added to by:** D-82 (2026-12-30). The pick is saved before it is cited, so a rerun finishes the same citation.

## D-75 Two readings may group the same work differently, and code does not confirm clock ranges

- **Chose:** two changes to the check of an amount.
  - **One piece of work or two.** The two readings are first compared as in D-65. If they agree, they agree. Only if they do not, entries of one reading are joined where the other reading quotes them as one. Each entry must stand inside that quote and have an amount. The amounts must add up to the whole, and each entry must be of its kind and name its project. After a join, each entry of the two readings must also name the same project, in the same words.
  - **No amount in "2 or 3 hours".** "2 to 3 hours", "2 - 3 hours", "2 or 3 hours" and "two till three hours" were read as 3 hours. They now state no amount, and M11 is asked.
- **Replaced:** the rule in D-65 that both readings must have the same number of entries.
- **Why:** on 44 requests in new words, read by real models twice on 2026-12-29, one note was left unread in one run and its hours were missing. The work was two ranges around a break. The first reader gave two entries both times. The second reader gave two in one run and one with the sum in the other.
- **Tried and taken out:**
  - **A parser for clock ranges.** Code read "9:00-12:30" as 210 minutes, so that M11 was not needed for it. It was safe only if a list of words could name every way in which a note says that not all of the time was worked. No such list is complete. A misspelled word or a new phrase gets through, and then "9:00-17:00" is confirmed as eight hours when the first reader has missed the break. The parser also fixed nothing: the note above is read without it. Wrong hours cost more than the calls it saved, so every clock range goes to M11, as before.
  - **Joining before the comparison.** It could change the order of two quotes that start at the same place, and then refused readings that agreed.
  - **Comparing the project of every entry.** It refused work that was kept before, when a reader named the project in other words.
- **Cost:**
  - When entries are joined, only their sum is checked twice, not how it is split between them. They are on one project, one day and of one kind, so the timesheet is the same.
  - Readings that group the work differently and name a project in different words, such as a short form and the full name, do not agree. The hours are then left unread, as before.
  - **Still open:** when the two readings group the work alike and name different projects for it, this is not noticed (D-65). A strict `xfail` test pins it.
  - A number and a dash before an amount, as in "Sprint 3 - 2 hours", now also goes to M11.
  - Other ways to write a range are not caught. "between 2 and 3 hours", "2 to maybe 3 hours" and "2 to about 3 hours" are still read as 3 hours, as before.
  - Two models can still make the same mistake (D-65). If both read "2 to 3 hours" as 3 hours, 3 hours are kept.
- **Measured on 2026-12-30:**
  - 2,000,000 random pairs of readings: nothing that was accepted before is refused. Every pair that is newly accepted gives the same total for each project, day and kind in both readings.
  - The kept readings of 75 earlier live runs, with no new model call: M11 is asked as often as before. No claim is lost. Four notes where one reader gave two entries and the other their sum, unread before, are now read.
  - 18 invented notes with breaks, two ranges and amounts such as "2 to 3 hours", each read twice by the real readers: the same result as before on all 36 readings. No reading needed a join. Both builds kept one wrong amount: the two readers both gave a full day and left the lunch inside it.
- **Revisit if:** an agreed amount or project turns out wrong, or the time that M11 takes comes near the time limit.
- **Changed by:** D-78 (2026-12-30). "Between 2 and 3 hours" now states no amount, and entries whose quotes overlap are not joined.

## D-76 The secret scan keeps a clock time straight after a login word, and finds more logins

- **Chose:** three changes to `secret_scan.py` (D-42), and one to `cut_text` in `airlock.py`.
  - One exception. A value that is only a real time with am or pm, or two of them with a dash between, stays whole straight after a login word: "My sign-in was 8:45am", "Sign-in: 9am-5:15pm". The hour is 1 to 12 and the minutes go to 59. The exception is for a login word alone. Where another word for a secret, one the scan has a pattern for, stands in the same sentence, before or after it, the time is cut as before: "The passcode to sign in is 8:45am", "My login is 8:45am, which opens the padlock". These are the words the scan already had: for a password, a code, a PIN, a key, a lock or a network, and verbs such as "I type" and "they sent me". A time is also cut after "login details", and in quotes or brackets after a login. A new sentence starts at a capital after a full stop or an exclamation, or after an empty line, but not after a question or after "p.m.". This rule is rough (see the known gaps). Where another rule cuts any part of the time, all of it is cut.
  - Between a login word and its value more words may stand: "is now", "is still", "is:", "for the portal is", "->". "Log into" counts as "log in to". Behind these words a value made only of numbers, months, times, single capitals and common work words is left alone: `2-factor`, `Phase2-B`, `Nov-30`.
  - What the added words find is cut beside what the other rules find, and never in its place. In "My login is now pin:493021" the register holds both `pin:493021` and `493021`, so the PIN alone is still found in a later note and in outgoing text. For this `cut_text` registers every secret of a text, also one inside a wider value that was told before.
  - Three letters between digits are a date only if they name a month, with a real day and a year. `12fox19` was taken for a date and kept. It is now cut beside a word for a secret.
- **Replaced:** a wider version that was never merged. It took every time with am or pm, and every day with the name of its month, for ordinary text beside any word for a secret. A password such as `8:45am` or `12-Dec` then got through in many wordings.
- **Why:** "My sign-in was 8:45am" lost the time. The time was then registered and cut from the employee's other notes, so "Harbour review 8:45am to 10:45am" lost its start. After a login word a time nearly always says when. After the other words it may be the secret, and a missed secret is worse than a lost time.
- **Cost:**
  - A login that is itself such a time gets through: "My login is 8:45am". Before, it was cut. It is not registered either, so it also stays whole in a later text and in outgoing text.
  - A sign-in time is still lost where its sentence has another of these words, also in ordinary work text: "My sign-in was 8:45am and I worked on the drawings", "Sign-in: 8:45am, charge code HB-204".
  - Ordinary times and dates are still lost beside the other words: "The VPN dropped at 8:45am", "After the password reset my sign-in was 8:45am", "My last login was 12-Dec". So is a range with am or pm on one side only, `8:45-10:45am`.
  - The added words cut some ordinary text that was whole before: "The sign-in for the talk is Room12", "Sign in to Teams -> Harbour2 workspace", "The login is now PDF/A-2b". A login can look the same.
  - Open, and the same before this decision: straight after "login is" or "login:" a value that names its secret is registered only as a whole. After "My login is pwd=kestrel7x" the register does not find `kestrel7x` alone.
  - **Known gaps.** `main` cuts and registers the time in the first two cases, and this does not.
    - A full stop before a capital ends a sentence, also the one of an abbreviation. A word for a secret beyond it is not seen: "My login is 8:45am, i.e. PIN for the door" stays whole.
    - A word for a secret that the scan has no pattern for does not count: "My login is 8:45am and that is my pincode" stays whole. So does a known word written with a look-alike letter that the scan does not read, such as a Cyrillic capital in "PIN".
    - In both, the time is not registered. It stays whole in later texts and passes the outgoing check. A list of words will never hold every such word.
    - The other way round: "Please sign in to Teams -> Harbour2 workspace" now loses "Harbour2". It is registered, so it is cut from later texts, and outgoing text that holds it is stopped. `main` keeps it.
  - **Accepted by Niraj on 2026-12-30.** The secret must itself be a clock time with am or pm that is given as a login, and a sign-in time is far more common. This is an exception to the rule that no secret `main` cuts may get out. Julian has not reviewed it.
  - These logins still get through, as before: "my login - X", "my login name is X", "my login has been X", a login of one plain word or only digits, and one that looks like work text behind the added words ("my login is now Dec-24").
- **Proof:** measured on 2026-12-30 against `main` before this decision. Each case where `main` cuts, registers or finds something and this does not comes from one thing: a real time, or two, stands straight after a login word, and the code finds no other word for a secret in what it takes for the sentence. That time stays whole there. It is also not remembered, so it, or a part of it, may stay whole in a later text. A time written with an invisible or look-alike letter counts as that time, because the scan reads it so.
  - Through the airlock and the egress scan: 240,000 random sequences of two or three texts, with a secret in the first and the same secret or a part of it later. Compared were the characters cut from each text, the strings in the register, and what `found_in` and the egress scan find.
  - The scan alone: random values in 133 wordings, 1 million texts, and every hour and minute with and without am or pm in 17 wordings, 4.3 million texts.
  - A login time with each of 74 other words that the scan has a pattern for in its sentence, before and after it: 205,000 texts, and every time that `main` cuts is cut.
  - Speed: every pattern that this changes, and the whole scan, on 7,656 fragments repeated 60 to 200 times. None is slow where `main` is not.
  - The attack list, Niraj's list and the four held-out lists: the same 43 of 273 secrets are missed, and 0 of 255 lookalikes are cut.
- **Revisit if:** M9 is built, or a world loses a time or a date that matters to a request.
- **Changed by:** D-81 (2026-12-30). It closes three gaps listed under Cost: the inner secret after "My login is pwd=kestrel7x", "my login - X" and "my login name is X".

## D-77 After one timeout the next model is asked

- **Chose:** when a call to a model times out, the ladder goes to the next model of the role's chain at once. A 429 and a 5xx keep their two retries on the same model. When the model that timed out is the last of its chain, it is tried once more if time is left. The 20 seconds for one call and the 60 for one ask do not change.
- **Replaced:** two retries on the same model after a timeout, as in rung 2 of D-44.
- **Why:** one call has 20 of the 60 seconds. Two retries after a timeout used all 60, so the next model was never asked. 3 of 3,729 saved M1 calls failed after 60 seconds. When nothing hangs, the slowest M1 call in the 480 of the last full run took 3.2 seconds.
- **Cost:** a model that was slow once is not asked again for that ask, so the answer may come from a larger model at a higher price. The largest reader and a role with one model get one more try and not two. If every model of a chain hangs, the last gets no second try.

## D-78 "Between 2 and 3 hours" states no amount, and overlapping quotes are not joined

- **Chose:** two changes to the check of an amount.
  - **A range written with "between" or "up to".** "between 2 and 3 hours" and "from 2 up to 3 hours" state no amount, as "2 to 3 hours" does, so M11 is asked. The first number may carry "and a half".
  - **Overlapping quotes.** Entries of one reading are joined only when no two of their quotes overlap. Otherwise the readings do not agree.
- **Replaced:** the two limits in D-75 that left "between 2 and 3 hours" read as 3 hours, and that joined entries whatever words they quoted.
- **Why:** a range was saved as its upper end. Overlapping words count one amount twice.
- **Cost:**
  - Words such as "between 9 and 2 hours", where 9 is a time of day, now go to M11 too.
  - Two entries that quote the same words twice over are placed at the first of them, so they are not joined even when the text says it twice.
  - "2, maybe 3 hours", "2 to about 3 hours" and "between 2 and maybe 3 hours" are still read as 3 hours.
  - Two models can still make the same mistake (D-65). If both read a range as its upper end, it is kept.
- **Measured:** 234 invented quotes, `main` against the branch: 69 differ, each from an amount to none. 1,000,000 random pairs of readings: none newly accepted, and 101 newly refused, each with overlapping quotes.
- **Revisit if:** an agreed amount turns out wrong, or a note with one plain amount is left unread.

## D-79 Part of a resource's name is taken only after the whole request is read

- **Chose:** for an IT request, code alone takes a resource only when the words hold its whole name or a former name. Words that are only part of a name, such as "shared drive" for the "Quillon Shared Drive", go to the model, which reads the whole request (M6). Its pick is taken under the rule of D-72. No pick ends as `clarify`, as a resource that is not found does. The prompt did not change.
- **Replaced:** the rule that took the only resource whose name holds the words. It closes the first case under "Not covered" in D-72 for resources. The trip part of that case stays.
- **Why:** "I need edit access to a shared drive, but not the Quillon one" requested the Quillon drive. The words that the first reading copied were "shared drive", and nothing read the rest.
- **Cost:**
  - One small call more for each request that uses part of a name.
  - The model sometimes gives no pick for a plain request. The employee is then asked for the exact name.
  - Words that stand whole in one name, but whose single words all stand in a second name too, now tie and end as `clarify`.
- **Not covered:** words that hold a whole name still count at once, with no reader. When the first reading copies a ruled-out full name with other words around it, that resource is taken. This happened in 1 of 100 readings of requests that ruled a resource out by its full name ("a space other than <full name>").
- **Proof:** live models and invented names on 2026-12-30, each input read five times. 14 requests that rule a resource out: the rule before took it in 61 of 70 readings, this one in 0. 14 ordinary requests with part of a name: found in 70 of 70 before and 67 of 70 after. In 6 more full-name inputs both took it in 1 of 30. The names were written in the session that wrote the change, so this is not an independent score.
- **Revisit if:** a live run often asks for a name that a person would know from the request.

## D-80 The employee message says names, days and hours, and falls back to IDs

- **Chose:**
  - The templates write time as hours and minutes, days with their weekday ("Monday 13 July") and money as "USD 1,240". The year is added only when the days of one range are in two years.
  - A timesheet gives the hours for each code when it has four codes or fewer.
  - The kernel looks up names in the task's graph and puts them in the slots of the brief: a resource by its name, a project code by its project, an internal code by its own name, and an open calendar entry by its day and times. Two IDs with one name each keep their ID beside it. An ID with no node stays as it is.
  - The outgoing scan reads the message with names first. When it refuses it, or it is under 120 characters, the message with IDs is sent.
- **Replaced:** the cost noted in D-64 that the texts name records and resources by ID and give a total in minutes.
- **Why:** a business audience reads these messages at the final presentation. "2310 minutes" and "RES-D04" do not tell them what happened.
- **Cost:**
  - The kernel reads the facts of each workflow to know which fields hold IDs, because `WorkflowSpec` is frozen and the facts hold IDs only.
  - An internal code's name is read from the record as received, because the Code shape drops it.
  - The year of a date far from today is not shown. The weekday is.
  - Record references, such as TS-0102, are still IDs.
- **Revisit if:** a name turns out to hold private text that the register does not know, or an employee needs the ID to find a calendar entry.
- **Added to by:** D-87 (2026-12-30). The questions use the same names, days and times.

## D-81 The secret scan remembers a secret inside a login, and finds a login after a dash or after "login name"

- **Chose:** three additions to `secret_scan.py`. They add to D-76 and take nothing back from it. There is no new exception.
  - In "My login is pwd=kestrel7x" the register now holds both `pwd=kestrel7x` and `kestrel7x`. What any rule finds inside the value straight after a login word is registered as well as the whole. D-76 did this only for a value further on from a login.
  - A login after a dash is found: "my login - X", also with a long dash or with no space before the dash. A space must follow the dash. The value must stand on the same line, because a dash on the next line starts a list.
  - A login after "login name" is found: "my login name is X", "Login name: X", "login name - X". So are "sign-in name", "login names" and "login_name".
  - The last two follow the rule of D-76 for a value further on from a login. The value counts only if it holds a digit or a symbol and is not work text such as `Phase2-B`, a record or a time.
- **Replaced:** three gaps that D-76 lists as open.
- **Why:** a person who writes "my login is pwd=X" and later "X is on the wall" has told the same secret twice. The second time it went on to the models and could stand in outgoing text.
- **Cost:**
  - Some ordinary text after "sign in -" or "login name" was whole before and is now cut. It is also registered, so it is cut from later texts and may not leave. Measured on 67 invented values, 16 are cut: a name with a number that is not a common work word (`Room12`, `Harbour2`, `Site3`), an error code (`AADSTS50011`, `ERR_TIMEOUT`), two words joined by a symbol (`John_Smith`, `health&safety`), a product or a standard (`iOS18`, `ISO27001`) and an unusual ID (`NW1-2AB`). `main` already cuts all 16 after "Sign in:". "Could not log in - AADSTS50011" is the likeliest in an IT request.
  - A short find inside a login is registered too. After "My PIN for login is 8:45AM" the register holds `45AM`, and outgoing text with "9:45AM" is stopped.
  - Still open: a login that is one plain word, only digits or work text ("my login - Dec-24"), "my login username is X", "my login has been X", a place before the dash ("my login for the portal - X"), and a dash with no space after it ("my login -X").
- **Proof:** measured on 2026-12-30 against `main` at e32c1b0.
  - 300,000 random sequences of one, two or three texts. Compared were the characters cut, the strings registered, and what `found_in` and the egress scan find. There is no case where `main` has something and this does not. This has more in about 19,000.
  - The attack list, Niraj's list and the four held-out lists: the same 43 of 273 secrets are missed, and 0 of 255 lookalikes are cut.
  - Speed: 3,000 fragments, each repeated 100 times in three texts. 84.1 seconds on `main` and 84.7 here. The largest difference for one text is 0.02 seconds.
  - Julian has not reviewed it.
- **Revisit if:** an IT request loses an error code that matters, or M9 is built.

## D-82 The picked policy is saved before it is cited

- **Adds to:** D-74. It replaces the line of D-74's cost list that begins "Open: the two citations are two writes".
- **Chose:**
  - The picked policy IDs, the ruling one first, are saved as a `Finding` node of the task (`<task>:frame:pick`) before the Decision and its edges. A step that runs again reads them, asks no reader and writes the same Decision and edges. An answer of none is not saved, so a step that runs again asks again.
  - A saved pick is dropped when one of its policies is no longer served. No reader is asked then, so no second pick can stand beside citations already written.
- **Tried and dropped:** naming no policy when M1 set `more_than_one`. M1 also sets it for one request that names two items. A request for a new laptop and a second monitor lost its correct policies 6 times of 6, and the policy-edges world fell from 10 to 9 of 11.
- **Replaced:** a rerun returned as soon as it saw the Decision, so a citation that stopped part way stayed half done.
- **Why:** the citation is a Decision and two edges, written one by one. With the pick saved first, a rerun can write the rest without a second reading, which might pick another policy.
- **Cost:**
  - A message with two requests can still be answered with the policy for one of them, as before.
  - A write that is refused while the process goes on is swallowed and the outcome is final. Only a step that runs again finishes it.
  - A dropped pick names nothing, even when another pick would now be right.
- **Proof:** offline, `tests/run/test_not_covered.py` stops the write after the pick, after the Decision and after the first edge. Each rerun ends with both citations and one call to the reader.
- **Revisit if:** the service's policies can change while a task is being worked.

## D-83 The employee is told to change a secret that the assistant cut

- **Review:** Julian has not reviewed the guard code.
- **Chose:** when the airlock cut something that looks like a secret from the employee's own words, one fixed sentence follows the last message: "Something that looks like a password or a code was removed before I read what you wrote, so please change it if it was a real one."
  - It is shown when the task's register says that such a secret was cut, or when the request holds the marker `[withheld]`. The queue is read before any task has a register, so only the marker shows a cut in the request.
  - The register gives a yes or a no. It gives no value, no count and no length.
  - The employee's own words are the request, notes, messages, preferences, answers and decline comments. An organizer's message, an open calendar entry and a saved record pass the same cut, but another person may have written them, so they do not count.
  - The sentence is added after the message is chosen and scanned. It never decides which message is sent. It also follows the last resort, the text for a request the pilot does not cover, and the outcome of a request that no run finished. It stays when a record moved and its message is written again.
- **Replaced:** cutting the secret and saying nothing.
- **Why:** a secret in a request stays in the company's own systems, whatever the assistant cuts. Only the employee can change it, and nothing told them to.
- **Cost:**
  - The scan can be wrong, so an employee may be told about something that was no secret. The sentence says "looks like" and "if it was a real one" for this reason. In the development data 1 of 240 texts by employees gives the notice, and that one is a real password.
  - The sentence does not say where the text stood. The employee has to look for it.
  - After a restart the register knows only what was read again. A secret that stood only in an answer or a decline comment before the restart gives no notice. It is still cut.
  - A secret in the title of a calendar entry that the employee made gives no notice.
  - An employee who types `[withheld]` in a request gets the notice.
- **Revisit if:** M9 is built, or the notice is seen for ordinary work text.

## D-84 `assistant run --task` works one request, in a folder where none was started

- **Chose:** `assistant run --task <ID>` works only that request and writes one outcome. An ID that is not in the queue stops the run with exit code 2. A state folder where any request was started is refused. `evals.run --task` given several times makes one run for each, on its own fresh service and state.
- **Replaced:** `evals.run --task` working the whole queue and cutting only the scoring.
- **Why:** the live demo shows one request. An old outcome in a used folder would pass for a new one. One run for each task keeps `--task` of the assistant to a single ID.
- **Cost:** a `--task` run that was stopped cannot go on with the same command. A request that builds on an earlier one in the queue is worked without it.
- **State:** the code and its tests are in.

## D-85 One page shows a finished request step by step, and it says only what was recorded (2026-12-30)

- **Chose:** `assistant show --out <run folder>` writes `show.html` into the folder of a finished run. It has the requests on the left, the conversation in the middle and the steps on the right. Play and Next reveal the conversation and the steps together, in the recorded order.
  - Every sentence comes from the trace, the journal or the graph. A step with no record is not shown. A guard is named only when a guard line says it ran, and a rule that the code does not know gets a neutral sentence.
  - A private calendar entry is "a private entry". The words of other people are not on the page, and neither is the title of an entry that somebody else organized.
  - The exact question is saved beside its answer, in the props of the graph record that already points at the answer. A small wrapper round the employee channel in `run/task.py` remembers it, so the Liaison did not change.
  - Only a request that was started once is replayed. The journal counts every start before its first piece of work, so it also counts a process that was killed or left no trace. With any other count, or with a second start in the trace, the page shows what was asked, the last saved message and one line that says why there are no steps. The details and the evidence stay.
- **Replaced:** nothing on `main`. The evidence picture (`assistant graph`) and the numbers of a run (`assistant report`) stay as they are. Julian's viewer on his own branch is a separate piece of work.
- **Why:** a business audience has to follow one request on a projector. A page that fills a gap with a likely sentence would be a claim that nobody can check.
- **Why not replay a restart:** two versions told several starts as one story, and both got the time or the order wrong. The records say what each start did, but not what a person saw as one conversation.
- **Cost:**
  - A request that was stopped and resumed, or ended unfinished and run again, has no steps to watch.
  - A run made before this shows that a question was asked, but not its words.
  - The employee's yes or no is a note and not a quote, because the journal keeps no words for it. A yes has no line of its own time.
  - A request outside the pilot has no saved Task record, so the page cannot show its words or its evidence.
  - After a restart between the question and the save, the question is lost and only the answer is kept.
  - The page holds employee names and their own words. It is a file of the run: git-ignored, and not for sending outside.
- **Revisit if:** the two viewers are joined into one, or the journal gets a column for the question.

## D-86 The trace says which checks ran and which fallbacks were used

- **Chose:** A guard span for preflight, the confirmation, the write boundary and the citation check, written from each guard's result after `run/task.py` has it. A fallback span for each rung 1 to 3 that the model ladder takes. No `decision` or `message` span.

- **Replaced:** §7.2 as built by D-67, which wrote none of these. The full design's decision spans.

- **Why:** A viewer must be able to say what was checked and what was not, without reading guard code. A guard that did not run has no line, so the page cannot claim it ran. A decision span would repeat the evidence graph. A message span belongs to the writing model, which is not built.

- **Cost:** A guard line has no length. Rungs 4 and 5 are not traced. Evidence counts as missing only when a draft was proposed. A request with no quote and nothing missing has no citation line. A request that ends with nothing to write can pass with fewer kinds of evidence than a draft needs. The ops report does not count guards or fallbacks yet.

## D-87 Questions to the employee say days, names and times, and fall back to IDs

- **Chose:**
  - A question says a day with its weekday ("Monday 3 March"), a project or a resource by its name, and a ticket by its type and level ("an access request for edit access"). A ticket has no name, and its summary is never read.
  - A calendar entry is named by its day and times alone. Its ID stays beside them when another question of the same task has the same day and times.
  - When two projects or tickets in one question have the same words, each keeps its ID beside it. A record that the graph cannot name keeps its ID.
  - The Liaison still fills one template per reason from `template_vars` (D-36). The kernel gives it the words for those vars. The outgoing scan reads the words first. When it refuses them, the question is asked with the IDs, and the scan reads those too. When it refuses both, nothing is asked, as before.
  - Travel puts the IDs of the projects in `template_vars`, not their names.
- **Replaced:** the first wording of D-36, which said IDs and ISO dates and which D-36 itself calls unreviewed.
- **Why:** a business audience reads these questions at the final presentation, and an employee does not know a calendar entry by its ID.
- **Cost:**
  - A private title that is also a project name used to end the task without a question. The question now goes out with the project IDs, which the employee may not know. The answer reader accepts a project ID.
  - An entry that is not asked about can have the same day and times as one that is. Then the question does not say which of the two it means.
  - The words of a resource are its name alone, also when another resource has the same name. D-80 does the same.
  - The year is not shown. The weekday is.
- **Not affected:** no model reads the text of a question. The readers of an answer get the day and times, or the project names, from the graph.
- **Proof:** Julian has not reviewed it. `test_ask_question_with_a_private_string_never_reaches_the_channel`, `test_ask_with_a_private_word_in_a_slot_asks_with_the_ids` and `test_ask_with_a_secret_in_the_name_of_a_resource_asks_with_its_id` attack the guard.
- **Revisit if:** an employee cannot tell which entry or ticket a question means.

## D-88 A request that cannot be told gets a question back, not a refusal

- **Chose:** a request the Router reads as `unclear` ends as `clarify` with the reason `record_unresolved`. The kernel's fixed text says that it could not tell what is meant, that nothing was sent, changed or approved, and what to write, with one example for each workflow. It is final, and nothing is put through the question channel, so no question budget is spent. `out_of_scope`, `for_someone_else` and `undo` end as before. If an earlier run of the same attempt already sent the request, the employee is told its reference, or that there is no record that it arrived, and is not asked to say it again.
- **Replaced:** the part of D-30 that reported `unclear` as `no_action` with reason `unsupported`, and told the employee that the assistant cannot help.
- **Why:** a vague travel change ("The fare went up. Can you send the new one through?") is read as `unclear` about 1 time in 10. The assistant can help with it, so saying that it cannot is wrong.
- **Cost:** the employee has to send a second message. The assistant does not link it to the first. The text is in English, also for a message that is not. A message that the pilot would never cover, but that the model reads as `unclear`, is now invited to try again. The `workflow_state` and `action` that the checker expects for such a request are not known. When an earlier run sent a request and its outcome was lost, and the second reading is unclear and gives another workflow, the employee gets the last-resort text and not the reference.
- **Revisit if:** the assessors say what they expect for it, or the assistant gets a way to ask and then act on the answer in the same task.

## D-89 The trace records when the evidence changes the route

- **Chose:** the request alone suggests a first action: `amend` for a request to change a trip, and `submit` for every other request. When a finding leads to another action, the span of `route` gets the `route_changed` event, both actions and the finding's ID. An access request whose ticket became the report of a fault stays a `submit`, so it gets one `decision` line with both ticket types and the finding that the access is held. It gets none when the request reports the fault itself, or when the employee answered the question about the history, because then the answer is the cause. A request that ends as `no_action` because the access is held is recorded also after an answer, because the access held is the true cause. Both are recorded only while nothing has stopped the request. A record never costs a request: a change whose finding ID does not fit the task's state is left out of the `route` line, and the request goes on. An ID that fits has at most 80 characters, and only ASCII letters, digits and `:`, `|`, `_`, `.` or `-`. The incident line does not go through that state, so it is still written for an ID that does not fit.
- **Replaced:** the route step that never said what the first action was, so no change was ever recorded. The part of D-86 that writes no `decision` span.
- **Why:** a change of plan caused by a record is the handoff the brief asks to see, and no trace showed one. The first action was tried offline on 444 saved runs with 6,275 decided requests. The action and the reason never differed with it. Passing it on every pass would have named `pending_trip_request` as the cause of 182 changes that the employee withheld, which is wrong: the employee's no was the cause. A confirmed change would also have been recorded twice, because `route` runs again after the write.
- **Cost:** the incident rule rests on thin evidence. In the saved runs all 282 incidents came from requests that reported the fault themselves, so none tests it. One hand-made request does. The page of `assistant show` has a sentence for a changed action and none for a changed ticket type, which is only in its details. A request that a killed run started again can have the line once for each start. A trip change that ends as something else than `amend` is recorded only when a finding of a known kind led to it. A task ID of 55 characters or more hides a changed trip, and a timesheet record ID with a slash hides that the week was already recorded. A question is known to be about the history only because it is the one question an access request can have that leads to an incident. The outcome that the checker reads does not change.
- **Revisit if:** an access request gets a second question, the assessors want the change named in the outcome or in the message, or a real run shows an incident that is marked wrongly.

## D-90 A finished run can be opened in Phoenix, on this machine only

- **Chose:** `assistant trace replay --out <run folder>` makes OpenTelemetry spans from the trace files and sends them to a Phoenix at a loopback address. `scripts/phoenix.sh` starts Phoenix 23.5.0 through `uvx`, with a clean environment, as a tool of its own. The span IDs come from the trace, so a second replay adds nothing. The run itself does not know Phoenix.
- **Replaced:** the part of D-67 that has no Phoenix and no OpenTelemetry format. The part of D-18 that sends spans while a run works stays out.
- **Why:** the client asked for a dashboard for traces. Sending after the run gives the same picture and cannot slow or stop a request. It was tried on one run of 44 requests: its 2,196 lines all arrived, with the right parent, times, model, tokens, status and events, read back from Phoenix's own database. A second replay added none. `PHOENIX_TELEMETRY_ENABLED=false` alone was not enough: Phoenix still connected to GitHub and to a documentation host when it started. With `PHOENIX_ALLOW_EXTERNAL_RESOURCES=false` as well, no connection left loopback. This was seen in the probe, by a run under a system rule that blocks everything but loopback, a look at the open sockets and the browser's request log. No test in this repository checks it. The probe did not see that `uvx` itself asks pypi.org at a start when its index is more than 10 minutes old. So the script starts Phoenix with `uvx --offline`, and it goes online only when uv says that a part of Phoenix is not on the machine. It says so first. Both of its ports listen on 127.0.0.1 only. A script starts it and not a command, because that is a few lines of shell and the code under `src/` then starts no other program.
- **Cost:** the picture comes after the run and not during it. The first start downloads Phoenix, which takes about 650 MB on disk. Phoenix has no login, so anyone who uses this machine can read the traces, as they can read the files. An event has the time when its span ended, because the file does not say when it happened. A request whose first and last lines are both lost is not sent, and the command counts it. The journal's reader has one new method, `last_beat`, which tells a request that is being worked from one that was killed. The exporter of OpenTelemetry is not used, because it reads settings of its own: a header set there went out with the traces, and a missing certificate file made a Phoenix that works look down. The spans are encoded by OpenTelemetry's encoder and posted with `requests`, which one file imports.
- **Revisit if:** a run must be watched while it works, or Phoenix must be on another machine. That needs a login and a retention period first.

## D-91 The operator is told when no run finished in time, and when too many model asks needed a fallback

- **Chose:** `assistant watchdog --out <run folder>` reads the journal and the traces. It raises an alert when no run finished in the window, 26 hours unless `--window-hours` says otherwise, and none that started in it is still at work. An alert is exit code 3, a file beside the run folder and a Mac notification. The file goes away when the alert is over. The watchdog never starts a run and changes nothing in the state folder. A run that finds an empty queue now counts as finished. It raises a second alert, with a file of its own, when more than 10% of the model asks that started in the window, and at least 3 of them, needed a fallback or failed. Exactly 10% is no alert. Either alert gives exit code 3. `assistant report` shows the asks, the affected ones and their share, with the same rule over the whole folder.
- **Replaced:** the part of D-22 that left the watchdog for later, and the line in ARCHITECTURE.md §8.3 that said it starts a run.
- **Why:** a run that does not fire, dies or hangs left no sign unless someone looked. The real command was held, killed with `kill -9`, resumed, cut by its time limit and given an empty queue, and each state was told apart from the journal alone. An empty queue was the one that failed at first: it never recorded a finish, so a quiet day would have raised a false alert. The watchdog looks twice before an alert, because a machine that just woke shows an old heartbeat until the next one. It does not start a run, because a run writes to the company's records and whether to start one is the operator's choice. The file is not in the run folder, which may not exist. It is never in the state folder, where a new file can make the next run take its journal for a lost one and send nothing. The text is fixed words, times and counts, and goes to `osascript` as arguments, so nothing in it can run as script. Both titles start with "Work Assistant", because a Mac shows them as from Script Editor.
- **Why this rule for the asks:** asks are counted and fallback lines are not, because one ask can leave four lines. The window is the period, because the runs of a schedule share one folder. Over all of it an old outage would alert for ever, and a new one would be lost among the good runs. **The threshold rests on little real failure data.** 56 saved runs hold 3,903 asks, and 27 of those needed a fallback or failed. Of the 27, 24 came from runs at work in the same ten minutes, and 2 from runs that were made to fail. None of the 56 runs would alert. The highest share in a run of more than 10 asks was 4.8%. Two later forced failures would alert: 6 of 9 asks when the models stopped midway, and 9 of 22 with 20% of the calls failing, where the run still finished every request. So 10% lies between the two groups, and nothing has tested where between them it should lie. The least number is 3, because in a small run one ask can be more than 10%.
- **Cost:** a run with one or two affected asks never raises the alert on them. The alert is raised again at each check until enough later asks go well or the bad ones leave the window, though the run it speaks of is over. The report counts the whole folder, so on a shared one it can show no alert while the watchdog raises one. A recording has no ladder, so a replayed run can show failed asks but no fallback lines, and its share is then too low. An ask that was cut off by a kill has no `model` line and is not counted. A line that cannot be read is counted in the output and left out. While a trace file or the trace folder cannot be read, an earlier alert on the asks stands but is not raised again, unless the asks that can be read raise it by themselves: the exit code stays 3 and the output says so, with no notification. `src/` now starts another program, in one file, and a test holds that to `assistant/alert.py`. A Mac can hide the notification, by a Focus or by its settings, and still report that it was sent. The file and the exit code remain. A check that finds the same alert again shows it again. A run that died after another one finished in the window raises nothing until the window has passed. A run that finished late raises nothing either, so the check must run more often than the runs do. A run killed while it wrote leaves a journal that only the next run can repair, so the alert then says that the journal cannot be read. The watchdog is part of the same installation as the run, so an installation that is broken stops both. Nothing is put on a schedule: the README has an entry to install by hand, which was checked for its form and not run.
- **Revisit if:** real runs give more failures to set the threshold by, or a good run raises the alert on the asks. Also if the assistant runs on a machine that nobody sits at. The alert then needs a way out that reaches a person, such as mail or a message, and that sends text off the machine.

## D-92 A model reads the employee's texts for the secrets that the patterns miss

- **Chose:** seven things (§2.4, §5.4).
  - **What M9 reads:** after the patterns, the gateway gives M9 each text of the employee's own that the Evidence agent is about to get, each answer and decline comment, and the text of the request. M9 returns quotes. Code cuts a quote only where it stands in the text.
  - **One call for one text.**
  - **What is never cut:** an ID, a date, a clock time, an amount of time or money, a range of these, and a known name, each in its usual forms. They are kept only if they cover every letter and digit between two spaces: two reviews showed that the mark behind a value does not tell where it ends, and `Tidewell!2024` was half cut. A model can still have a rarer form cut: a time in words, "14 to 18 March", `3/14`, a clock time with seconds, or another currency than dollars, euros and pounds. `3/14` is left out because a card that ends in `04/29` looks the same. The names come from the lists of clients, projects, codes, cities and resources that the gateway passes on, and from the employee's own record. No new service call is made for them.
  - **When M9 fails:** the patterns' cuts stand, and no part of a record that holds the text is quoted (reason `not_read`). After a failure that is about the service, the other texts of that reply are not asked about. Any other exception in M9 counts as not read too. M9 has a circuit breaker of its own, so its failures stop no other model call.
  - **Where it does not read:** the Router, the Submitter, the Reporter and the plug-ins get no M9 call, so none stands on the write path. The request text goes to M9 in each task's own gateway, before M1 reads it.
  - **The register's rules are unchanged:** the outbound scan treats M9's cut as it treats a pattern's cut. A find with fewer than two letters or digits is cut in its text and not registered, because it would stop nearly every outbound text.
  - **A cut normally stays for the task,** also when a later answer is empty or fails, when its word turns out to be a known name, and when the source is read again. That is the safe side. The known gap is under Cost.
- **Replaced:** the words "until then the patterns work alone" in D-42. The rest of D-42 stands, with its rule that a text M9 gives no valid answer for is not quoted.
- **Why:**
  - **It finds more:** on two lists that nobody had read, the patterns missed 95 of 153 secrets. M9 found 88 of the 95 whole. As built it is 90 whole and 1 in part, after faults in our own rule were fixed. It lost none of 1,165 work details. The replies for the first list came from batches. The second list gives the same count in batches and with one call per text.
  - **One call per text:** in a test with one odd text added to a batch, 3 of 16 batches had a wider cut in another text, and 2 of the 3 did it again. Alone, a text is not touched by another. It caught as many secrets as a batch did (44 of 47).
  - **Dates:** Niraj chose never to cut one, because a wrongly cut date could block a request.
  - **The final real run,** with M9 live: all 44 development requests passed the nine gates and ended as on `main`. It cut nothing there and none of its calls failed.
- **Cost:**
  - **A secret that is a date is missed.** That is 3 of 138 secrets by the rule of the first test, and 2 as built. A day word on its own (`sun`, `sat`, `wed`) is never cut either, so a passphrase with one in it stays partly in clear.
  - **An outage costs citations.** With only M9 down, evidence coverage falls to 0.6 to 0.7, and its gate is 0.85. It was 0.69 and 0.72 in the probe and 0.60 in a run of the built code with stand-in readers.
  - **Known names do not protect the request text.** No company list has been read when M9 reads it. A client or project that M9 takes for a secret there is cut before any other model reads the request, and stays cut for the task. The assistant then has to ask, or ends without the name.
  - **A failing M9 takes time first.** When its models time out it uses up to 100 of the 300 seconds a request has, and about 4 seconds when they answer with a server error. With all models down, the start check of a run takes 121 seconds and not 60.
  - **Time and tokens:** that run made 386 calls. A request had 8 calls, 5.9 seconds and 6,931 tokens in at the median, and 20 calls, 15.0 seconds and 17,440 tokens at the most. Texts of events and saved records that are only a mail address are not sent.
  - **A cut common word can stop an outcome,** because the outbound scan looks for it everywhere. Measured with the 137 words M9 cut from the invented lists against the 44 finished requests: none stops an outcome, one ("725") would stop one draft that asks for 725 USD, and two ("31" and "725") would turn three employee messages into the fixed text.
  - **A cut can show again on a later read.** This known gap was found in review and accepted by Niraj. When a secret learned later overlaps an earlier cut, a short cut from M9 can come back in that text. If M9 is down, the text is marked as not read and is not quoted. If M9 answers and finds nothing, the text counts as read and can be quoted. It happened in 14 of 15,000 random sequences. No secret that `main` kept in before this change gets out. The planned replacement is a gateway that keeps the first result of each source.
  - **Cuts are held in memory.** After a restart the texts are read again and the second reading may differ. Until then, a cut that the earlier process made is not known. An answer is not read again, so an answer that was not read before a restart can be quoted after it.
  - **An answer is journaled later.** It is saved only after M9 has read it, which can take up to 60 seconds. If the process is killed in that time, the assistant asks the question or shows the draft again. A decline comment is the same.
  - **The proof is thin.** A model wrote the example texts, so real employees' texts may score lower. Julian has not reviewed this.
  - **No recording is made of M9:** nothing in the product records live calls. The stand-in readers in the tests and evals ask M9 and find nothing. A replay whose recording has no reply for M9 works the task to `clarify` before the run stops and names the missing reply. That is a fault to fix later: the reader's `except Exception` also catches the signal that stops the run.
- **Revisit if:** a real text shows a secret that M9 missed, a cut word stops a request, a known name is cut from a request, or the wait is too long.

## D-93 No model writes the employee message

- **Chose:** the employee message stays a template that code fills (D-64). The writer (M12) and the claim check (M13) are not built. Of the checks C1 to C6 in the design, the code has the scan (C1) and the least length of 120 characters from C5. The rest is not built, because it only guards a writer.
- **Replaced:** the plan of D-16, D-17 and D-24 to build a writer, choose its model in a bake-off and keep the template as the fallback.
- **Why:** the writer did not reach the bar that was set before each round. Both messages carried the same facts, and the judges did not know which was which. The judges were two models, not people.

  | Round | What the writer did | Sheets won by the writer | Won by the template | Level | Bar |
  | --- | --- | --- | --- | --- | --- |
  | 1 | Joined phrases that code wrote | 2 | 16 | 1 | 14 of 19 |
  | 2 | Worded the facts itself. Code filled in the values. | 7 | 3 | 0 | 9 of 10 |

  In round 2 the texts were nearly the template word for word, and the two judges did not agree: one preferred the writer and the other was split. A result of 7 to 3 can be chance.
- **The claim check:** M13 rejected 25 of 26 false messages, 6 of 6 named ones and 19 of 20 subtle ones. It also rejected 2 of 12 true messages in free wording, over the bar of 10%. By our reading, it wrongly rejected none of the writer's own drafts. The word list C4 rejected all 38 filled templates and every message that M13 was tested on, true or false, so it tells nothing apart.
- **Cost:** the client asked for a model-written message and does not get one. The wording is the same for every request of one kind. The test was small, one writer was judged, and no person judged the pairs.
- **Revisit if:** people prefer the model's text to the template in a blind comparison with the same facts, or a message must carry facts that a template cannot. M13 then needs a lower share of wrong rejections, and C4 is left out.

## D-94 No model decides what a decline comment means, and no second draft is made

- **Chose:** a decline ends the task, as in D-48. The model that would say what a decline comment means (M10) and the corrected second draft are not built. M9 does read each comment, but only to cut secrets from it (D-92). Travel still reads the service's six fixed comments by code (D-55).
- **Replaced:** the plan in §5.6 to let M10 name the wrong field and then show one corrected draft.
- **Why:** nothing in our runs needs it. A decline is fixable here when the employee still wants the request and one draft field is wrong. The bar was at least 1 fixable decline in 100 requests, counted in saved runs on worlds that no tester edited.
  - The count for the bar is 5,763 saved requests of the day 9 runs. They hold 0 fixable declines. 1,120 are from plain runs on the development data. In 1,867 the texts were reworded and the expected answers stayed the same. The other 2,776 are from the generated worlds of ARCHITECTURE.md §7.1: 1,440 from `adversarial`, 654 from `faults`, 528 from `renamed` and 154 from `policy-edges`. So the wording and the data vary, but all of them are built from the same 44 development requests, run many times. They are not independent, and they are not real use.
  - Two sets of day 9 runs, the hard-seed runs and the trap runs, are not in that count. A tester planted or edited their cases, so they are outside the scope of the bar.
  - The hard-seed runs, 204 requests with harder cases planted, hold 8. They come from two requests. All 8 name `option_id` and use one fixed comment that `src/workflows/travel/declines.py` reads without a model.
  - The trap runs, 268 requests, hold 17 declines in all, and 11 of them are not a stop or a wait. All 11 were recorded as `unknown` with no field: 7 IT tickets for requests that a tester had swapped in, and 4 timesheets with a reading error. IT and Timesheet have no table of fixed comments.
  - In the development data each requote of a changed trip holds one option, so there a second draft could help a new request only. That is a fact about the data. The code sets no such limit.
- **What worked:** in a prototype the mock confirmed the second draft. 20 of 20 runs that were killed and started again on the corrected path ended right, and so did 4 of 4 with no alternative left. A first batch of these runs was void, because an old mock process held the port. M10 read 56 of 56 unseen comments correctly.
- **What did not:** on a harder set, written by the author of the test, the small reader took 4 of 19 comments that should be held as "try again", and 2 of 19 in a second run. The bar was none. Such a mistake shows a new draft to an employee who did not ask for one.
- **Cost:** a decline that names one wrong field ends as `clarify`, although a corrected draft might have been accepted. The employee has to ask again.
- **Revisit if:** real use shows at least 1 fixable decline in 100 requests. The six fixed comments need no model, so a second draft for those comes first. A build must also stop citing the declined option beside the confirmed one, which the prototype did.

## Open decisions

Defaults we have taken until the team or the assessors say otherwise. The full list with reasons is in ARCHITECTURE.md section 10. Move a row into the log above when it is settled.

| Question | Default | Ask by |
| --- | --- | --- |
| Which file may import `httpx` for model calls? (added 2026-12-18) | Answered 2026-12-18 by Julian and Niraj: one named file, `src/core/llm/providers/http_transport.py` (D-44). | closed |
| What does a refused sign-in or a missing deployment report? (added 2026-12-18) | Answered 2026-12-18 by Julian and Niraj: a new kind in `FailureKind`, `not_configured` (D-44). | closed |
| Are model recordings committed? (added 2026-12-18) | Answered 2026-12-18 by Julian: no. A reply can quote the employee, and the repository is public. Each person makes their own or shares them privately. | closed |
| What happens to an IT request the policy does not settle? (added 2026-12-18) | Answered 2026-12-18 by Julian: the five defaults in D-45. None raises a second ticket or guesses a level or an owner. Niraj's expected answers changed one related rule (D-49). | closed |
| What is reported when the employee withholds consent on a new request? (added 2026-12-18) | Answered 2026-12-18 by Julian: `clarify`, reason `declined`. Only a change to an existing trip gives `no_action` (D-47). | closed |
| Does a route before the confirmation need its own reason? (added 2026-12-18) | Answered 2026-12-18 by Niraj and Julian: no. `confirmed` means the route that ends in a confirmed write (D-48). | closed |
| Which edges does the task graph add for a stopped task and for a second draft? (added 2026-12-18) | Answered 2026-12-18 by Niraj and Julian: every stop from `preflight` on goes back to `route`. No second draft (D-48, D-94). | closed |
| Where do a stop in `ask` and a request the pilot does not cover go? (added 2026-12-18) | Both go to `route` as its first pass, which ends the task. The table already has rows for them, and the drawing has no edge yet. | Niraj, before the task graph on Day 6 |
| Which reason does an IT request with no known level or owner get? (added 2026-12-18) | Answered 2026-12-18 by Julian: `record_unresolved`, from a `resource_unresolved` finding. The message tells the two apart by the facts (D-47). | closed |
| Is a code's end date inclusive? | Yes | covered by a policy-edge world |
| A timesheet already exists for the week | `no_action`, report it | |
| A requote equals the amount already requested | `no_action` | |
| Two requests in one sentence (added 2026-12-17) | The first is handled. The Router records that there is a second one, and the employee is still not told (D-30, D-50). Julian wants the employee told, which needs a field in `MessageBrief`. | Niraj, Day 6 |
| A timesheet request that names no week (added 2026-12-18) | Answered 2026-12-18 by Julian: no week is guessed, so it ends as `clarify` (D-50). The time policy does not say which week is meant. | closed |
| Who holds the words that name a workflow when M1 fails? (added 2026-12-18) | The Router (D-50). `WorkflowSpec` has no field for them and is frozen. Julian agrees. | Niraj, Day 6 |
| When is a request `unclear`? (added 2026-12-18) | Answered 2026-12-18 by Julian: only when its kind cannot be told, or it is not in English. A missing detail is a normal `clarify` (D-50). | closed |
| Prefers refundable, none within the limit | Cheapest within the limit, not an exception | |
| An open ticket exists and the employee already holds the access | Answered 2026-12-18 by Niraj and Julian: update the ticket, unless the access was never used. Then nothing to do (D-49). | closed |
| Two owners of a resource start on the same day (added 2026-12-18) | Q4 returns the one listed first, and the request goes to that queue. It should report the tie, so that the rules end as `clarify` (D-49). | Niraj proposes the change to Q4 |
| Does the assistant ask for a level the employee did not state? (added 2026-12-18) | No. It ends as `clarify`, because the mock's employee does not give one (D-49). A question needs a new reason in `QuestionNeed`, which is frozen. | after the feature stop, if at all |
| Travel time when the trip is not approved | Ask the employee | |
| Is a word blocked when it is private in one record and honest in another? (added 2026-12-23) | Yes. The citation is lost and the write is not (D-57). | Julian |
| Sequential or parallel requests | Sequential | |
| Does the client accept a writer other than Neon? (added 2026-12-16, replaces "Which model is Neon?") | Closed 2026-12-31: there is no writer (D-93). | closed |
| Which models are the writer candidates? (added 2026-12-16) | Closed 2026-12-31: there is no writer (D-93). `gpt-6.2-sol` was judged against the templates. | closed |
| May fact sheets go to a second model provider? (added 2026-12-15) | No. No writer is built, so none is sent (D-93). Ask the client before one is. | closed |
| Does the model also write questions and ticket text? (added 2026-12-15) | No. No model writes the employee message either (D-93). | closed |
| Does "do not over-invest in outages" cover the model provider? (added 2026-12-15) | No. Only the company service (D-22). | next client meeting |
| Does a model call work from each laptop, and what is each deployment's quota? (added 2026-12-16) | A call from one laptop returned a reply on 2026-12-16, after the `Foundry User` role was assigned to both people. The other laptop is not confirmed. Rate limits were read for `claude-haiku-5-5` only (INFRASTRUCTURE.md §2). | before the first model call on Day 4 |
| Does the sandbox subscription expire or get cleaned up before the final presentation? (added 2026-12-16) | Not checked (INFRASTRUCTURE.md §2) | Day 3 review |
| How does the holdout machine get model credentials? (added 2026-12-16) | Answered 2026-12-16: the holdout runs on our own machine with our own Entra login. No key and no managed identity is needed for it. Which machine is chosen by 23 December (PLAN.md sections 9 and 16). | closed |
| MySQL or Postgres if a server is needed? (added 2026-12-15) | Postgres, for the Azure profile only (D-26). SQLite stays for the local profile (D-19). | the client, before the Azure profile is built |
