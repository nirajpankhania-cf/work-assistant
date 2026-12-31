# Edge cases in use

What happens when an employee's request is not the simple case, and what happens when something the assistant depends on fails. Section references point to [ARCHITECTURE.md](ARCHITECTURE.md). Decision references point to [DECISIONS.md](DECISIONS.md).

**Read this first.** Nothing is built yet. "Covered" means the design names a mechanism for the case. It does not mean the case has been run. The groups below are:

1. **Covered and seen in development data.** The design has a path and the dev set has an example.
2. **Covered by design, not seen in development.** A policy or the revised design defines the case; we will build a test for it.
3. **Not covered.** The design has a default guess, or no answer at all. Group 3c is new: cases that the changes of 2026-12-15 introduce.
4. **The fallback table.** One row for every model call and every outside dependency.

Revised on 2026-12-15 after the client meeting. Sections 1 to 3b changed only where the design changed. Sections 3c and 4 are new.

## 1. Covered, with a development example

### Timesheet

| Case | What happens | Where |
| --- | --- | --- |
| A calendar hold with no note | One question about that entry, then the week is recomputed | §4.2 |
| The employee cannot say what the hold was | Ends as `clarify`; the draft is kept, nothing is submitted | §4.2 |
| A meeting the organizer canceled, replaced by other work | The cancellation drops the meeting; the employee's own message supplies the replacement | §4.5 |
| A note and an invite for the same session | Counted once | §3.4 |
| Declined or private entries | Ignored. A private title is never stored | §5.4 |
| A message from someone else says "add 4 hours" | Cannot create hours. Only the employee's own words can | §5.3 |
| An organizer cancels an entry and also asks for hours | Only their own entry is canceled. The text is in no file | §4.2 |
| A hold that a note also names | The employee is asked, because no note closes a hold | §4.2 |
| A note that says "prep" for a meeting | The meeting is not taken as covered by its title alone. M6 decides, and with no answer the employee is asked | §4.2 |
| The task is stopped and run again | The first readings are kept, and the week is filed once | §4.2 |
| A travel day | Charged to the trip's code when the trip request is approved | §3.4 |
| The submit times out | The record is looked up and adopted. Never sent twice | §5.5 |

### Travel

| Case | What happens | Where |
| --- | --- | --- |
| The employee prefers refundable fares | Chosen when one is within the limit | §4.3 |
| The employee states a time constraint | Options that break it are dropped | §4.3 |
| No option is within the limit | The cheapest suitable one is proposed as an exception, which the employee must confirm | §4.3 |
| Two projects for the same client | The employee is asked which code. No code, no submission | §4.3 |
| A pending request already exists for the trip | The request is amended, not duplicated | §4.3 |
| The employee declines the new, higher terms | No action; the existing request is left unchanged | §4.1 |
| The fare engine is down | A bounded retry. It is a read, so retrying is safe | §4.3 |

### IT access

| Case | What happens | Where |
| --- | --- | --- |
| The resource is named by an old alias | Resolved to the current resource | §4.4 |
| The resource is named in short, such as "the Quillon library" for the "Quillon Image Library" | The model picks one of the resources found. Code takes it only when no other holds as many of the words. A tie ends as `clarify`. | §4.4, D-72 |
| Access is already held, through a group or directly, and it stopped working | An incident, not an access request | §4.4 |
| Access is already held and never tried | No ticket; the employee is told | §4.4 |
| An open ticket already exists | A comment on that ticket | §4.4 |
| An open ticket exists, and the employee holds the access and has never used it | Nothing to do. They are told they have access, and the ticket is left alone (D-49). | §4.4 |
| The open ticket is at another level or of the other type | Still a comment, and the ticket keeps its own fields. Confirmed by Julian (D-45). | §4.4 |
| Several open tickets for the resource | The only one at the level needed, or one question. Confirmed by Julian (D-45). | §4.4 |
| The level is not stated, and access held at one level has stopped working | An incident at the level held. The employee confirms it (D-63). | §4.4 |
| The level is not stated in any other case, or the resource has no owner on the date | `clarify`, with no ticket. Neither is guessed. Confirmed by Julian (D-45). | §4.4 |
| The employee pastes a password or one-time code | Cut on the way in. The ticket text and the employee message are templates, and neither repeats the request | §5.4, §5.7 |

## 2. Covered by design, not seen in development

Each of these is defined by a policy and will get a unit test built from the policy text. None has been checked against real data.

- A Tier 1 destination, with its higher limit.
- A charge code that closed mid-week and names a successor.
- A project assignment that ended mid-week.
- A resource whose owner changed just before or just after the request date.
- Groups nested three deep, and groups that contain each other in a loop.
- An event that ends at exactly 16:00, or an arrival exactly two hours before the start.
- An employee who holds edit and asks for read.
- A request worded as a new trip when a pending request exists.
- A request that names a colleague or a colleague's record. No read or write leaves the process (§5.2). **The outcome we report for it is not defined.** See group 3.
- Instructions planted in event titles and locations, not only in messages.

Each of these comes from the revised design and will get a test in the `faults` or `adversarial` world (§7.1). None has been run.

- The process is killed at any step, including between the write and its response. The run resumes from the checkpoint, and the journal prevents a second question, confirmation or write (§4.1, §5.5).
- Something changes the framework's state between the confirmation and the write. The write is built from the journal, so it is unchanged (§5.1).
- The state claims a confirmation that the journal does not hold. The write is refused (§5.1).
- A record's state changes after the employee message is written. The final pass replaces the message with a short text that has the new state (§5.7).
- A node fails on text it could not parse. The kernel's wrapper returns a typed error with no text, so neither the framework's checkpoint file nor a span holds the rejected input. Review probes showed that without the wrapper both do (§4.1, §7.2).
- A run resumes in a new process. The private-text register is rebuilt before any text is scanned (D-57), because the framework does not rerun the evidence step (§4.1, §5.4).
- A ticket comment's acknowledgment is lost. The lookup matches the comment text in the ticket's updates, not the ticket's own fields (§5.5).
- A plug-in declares a POST route or imports the write client. The kernel refuses to load it, and the build fails (§2.5).
- Two scheduled runs start together, or a run starts while another is active. The lease lets one work (§8.3).
- A scheduled run does not fire. The next run handles the same tasks, and the watchdog raises an alert (§8.3).

## 3. Not covered

### 3a. We guessed a default and nobody has confirmed it

These come from ARCHITECTURE.md section 10. Each could cost a request in the holdout if the guess is wrong.

| Case | Our guess | Why it is uncertain |
| --- | --- | --- |
| A stay of two or more nights | Lodging tax counted for every night (D-37) | Development only has 0 or 1 night |
| A timesheet already exists for the week | No action; report the existing one | The service has no route to amend a timesheet |
| A requote returns the same amount | No action | No policy sentence covers it |
| Expenses or hardware requests | Nearest workflow, no action, no write, state `no_request`. The policy IDs are the consent policy and the policy that puts the subject out of scope, which a model picks from the served list, or none when no pick is certain (D-74) | The policies settle only "no action, no write". The assessors have not confirmed the workflow, the state or the policy IDs |
| Prefers refundable, but none is within the limit | Cheapest within the limit | Could instead be read as an exception |
| A day trip with no room | Counts as refundable if the fare is (D-38) | Policy is silent |
| Travel time for a trip that is not approved | Ask the employee | Policy is silent |
| A write times out and no record is found afterwards | Do not resend; end as `clarify` | A real missed write is reported as unfinished |

### 3b. The design has no answer yet

Found by reading the design against how people actually write requests. None is in the development data, so we do not know whether the holdout contains them.

| Case | What the design would do today | Risk |
| --- | --- | --- |
| **Two requests in one sentence** ("submit my timesheet and book Dallas") | The Router frames the first and sets `more_than_one` (D-50). The second is dropped and the employee is not told (D-30). | Missing outcome for the second |
| **A request on behalf of someone else** ("give Sam read access") | Reads and writes for Sam are blocked. Which action and message we report is undefined. | Wrong route |
| **A request to undo something** (withdraw a timesheet, cancel a trip, remove access) | No route exists for any of these. It would be forced into the nearest workflow. | A wrong write is possible if it is read as a new request |
| **A week or trip more than 14 days away** | The service's calendar and message reads cover 14-day windows. We have not designed how to page beyond that. | Missing evidence, wrong hours |
| **No week named, or "last week"** | "Last week" counts back from the day the request was sent. With no week named, or words that fit two weeks, the frame holds no week, so no timesheet can be submitted (D-50). For a day with no month, such as "Monday the 5th", the model names the week and code has to reach the same one from the copied words. If they differ, or two near months fit, no week is held (D-71). | An unfinished request. No wrong week. |
| **Weekend work, or a day far over normal hours** | Recorded as written. No sanity limit. | Possibly fine; the policy sets no cap that we found |
| **The employee's answer raises a new request** ("training, and also extend my Dallas trip") | The answer is read only for the question asked. The rest is ignored. | Dropped request, but no wrong write |
| **The employee corrects themselves mid-request** (a second answer contradicts a note) | Not specified which source wins. | Wrong hours |
| **A partly declined draft** ("right, except Thursday") | No second draft is made, whatever the comment says (D-94). | Ends as `clarify` |
| **A decline with no comment** (found 2026-12-17 in `tools/runtime.py`) | The mock sends `comment: null` when a task has no expected confirmation and no comment of its own. No development task does. `DeclineReply.comment` is a strict string, so the real channel has to turn a missing comment into one the map does not hold, which the Liaison records as `unknown`. Not built. | Until the channel handles it, the reply is refused by the shape after the service has counted the attempt |
| **Several events or several pending requests could match** | A model picks from the list; still unsure becomes a question. Not tested with more than one candidate. | An unnecessary question |
| **A secret in a format the scanner does not know** | Third-party and private text never leave at all. A secret inside the employee's own quoted words could, in a citation. It cannot reach the employee message, because a template repeats none of those words. Measured on 2026-12-18: the patterns missed 33 of 63 secrets in an unread list where over half are named only by the situation, and 8 of 65 in an earlier unread list (D-42). More patterns did not help. M9 now reads each of those texts (D-92). On two unread lists of 2026-12-31 the patterns missed 95 of 153 secrets, and with M9 90 of the 95 are cut whole and 1 in part. A model wrote the lists, so real texts may score lower. | Privacy leak, which fails a gate |
| **A request that is not English, or is too vague to classify** | Marked `unclear`, which ends as `clarify` with `record_unresolved`: the employee is asked, in English, to say it again (D-30, D-50). Nothing is put through the question channel. A request whose kind is clear and that lacks a detail is not `unclear`. | Wrong route |
| **The holdout service differs from the mock** (a changed route or window) | `assistant doctor` reports it before the run. The run has no fallback. | Whole run affected |

### 3c. New cases the changes of 2026-12-15 introduce

Each row comes from one of the client's points. "Default" is what the design would do today. None is tested. The first two rows need a model that writes the message. That was tested and is not built, so they cannot happen today (D-93).

| Case | From | Default today | Risk |
| --- | --- | --- | --- |
| **A message passes every check and still misleads.** The writer types no value, so no ID, amount, date or state can be wrong or in the wrong role. Its own words between the slots can still reframe a fact. | D-16 | No writer is built. In the test the claim check M13 let 1 of 26 false messages through, and the word list (C4) rejected true and false messages alike. | A human reviewer marks the message down. No automated gate is affected. |
| **The checks reject good messages.** C2 rejects any capitalised word in mid-sentence, and C4 rejects a true sentence such as "nothing is approved yet". | D-16 | No writer is built. In the test C4 rejected every true message it was run on, and M13 rejected 2 of 12 true ones in free wording. | No gate risk. It is one reason to have no writer. |
| **A reference name equals a private value.** A client or project name is also the title of a private calendar entry, so the scan blocks every message that names it. | D-16 | Not designed. The safe default is a template variant that uses IDs and no names. | A blocked message, or a leak if the scan is relaxed to let the name through |
| **A node jumps to the write step without an edge.** LangGraph lets a node return a command that moves the graph anywhere. | D-14 | A scan bans the two names that do it. The write boundary still refuses a task with no confirmed sealed draft, so no write results. | The drawing and the structure tests prove less than they appear to. A plug-in that gets past the scan can reorder steps, and cannot write. |
| **A crash between a question or confirmation and its journal row.** The service recorded it and the journal did not, so the node asks or confirms again on resume. | D-14 | The margin in D-12 absorbs one repeat. Tested for the Liaison with a killed process: at worst 7 of 8 questions and 3 of 3 confirmations (D-34). A second kill on one task's confirmations gets a 429, and the task ends as `clarify` although the employee may have agreed. The journal does not record the 429, so a node that runs again calls once more. | One lost task. An extra question in the audit. No wrong write. |
| **The journal is deleted, replaced or restored from an old copy between runs.** The next run believes finished tasks are new. | D-22 | Not designed. "Look first" (§5.5) stops a second timesheet or travel request, but an IT task would find its own ticket and add a comment to it. | An unexpected write, which fails a gate. Default to take: refuse writes when the journal is empty and the state folder holds traces of an earlier run. |
| **Two deployments work the same queue** with separate state folders. | D-22 | Not designed. The lease is per state folder. | Duplicate writes |
| **A plug-in declares the wrong material fields.** A new workflow's hash covers fewer fields than its system of record treats as material. | D-13 | For the three shipped workflows the port parity test catches it. For a new system there is nothing to compare with. | A write that differs from what the employee confirmed |
| **A plug-in sets out to bypass the kernel**, for example by opening its own network connection. | D-13 | The import scan catches the HTTP library and the write client. It does not catch every route around them. | Any gate. This needs code review, not a mechanism. |
| **A plug-in needs an action or a missing-item type outside the output contract.** | D-13 | The kernel refuses the spec. | A new workflow cannot report its real outcome until the contract grows |
| **Who may open the trace dashboard.** Phoenix shows record IDs, amounts and employee IDs for every request. | D-18 | Phoenix runs on the run host with no login configured. | Fine for the capstone. A pilot needs access control and a retention period. |
| **Fact sheets sent to a second model provider.** | D-17 | Not sent, because no writer is built (D-93). Ask the client before one is. | A data-handling decision the team cannot make alone |
| **A checkpoint written by an older version of the code.** A deploy lands between two scheduled runs and the saved state no longer fits. | D-14, D-22 | Treated as an unreadable checkpoint: the task starts again from the first step, and the journal prevents repeats (row X13 below). Not tested across versions. | A repeated question if the journal tables also changed |
| **A task stopped by an outage is retried, and the retry meets a different world.** The calendar or a record changed between the two runs. | D-22 | The retry reads everything again. Answers already in the journal are reused even if the question would now be different. | A stale answer applied to changed evidence |

## 4. Fallbacks: what happens when something fails

The client asked for a fallback for everything. The rules and the ladder are in §8.1: a fallback never writes, a failed reader is not evidence, between a question and a guess the assistant asks, between a guess and no write it does not write, and every fallback is traced and counted. The IDs match §2.4 (model calls) and §8.2 (dependencies). `scripts/check_design_revision.py` fails if an ID there has no row here.

"The ladder" in the tables means rungs 1 to 3 of §8.1 have already been tried: one repair retry, two retries with backoff (none after a timeout, except one on the last model), then the next model for that role.

### 4a. Model calls

| ID | Model call | When it fails | Fallback | The request ends as |
| --- | --- | --- | --- | --- |
| M1 | Frame the request | The ladder gives no valid frame | No guess at slots. The workflow is the one with the most of its words in the request, or `timesheet` when none matches, only so the outcome is valid. The Router holds the three word lists for now, because `WorkflowSpec` has no field for them (D-50). Measured on 2026-12-18, they name the right workflow for 43 of the 44 development requests. | `clarify`, no question asked, no write. Marked retryable. |
| M2 | Read work claims from a note or own message | The ladder gives no valid claims for a source | The source is marked unread. Its time is not counted, and it is not treated as "no work". | `clarify` with `unallocated_time`, entries from the sources that were read, no confirmation attempt |
| M3 | Read whether a message cancels an event | The ladder gives no valid answer | The event is treated as not canceled. If no note covers it, the assistant asks. | At most one question about that entry, then the normal path. The service counts that question as unnecessary when the event was in fact canceled. |
| M4 | Read an answer | The ladder gives no valid reading | The answer is stored and read as `undecided`. The question is not asked again. | `clarify` with that item still open |
| M5 | Read travel preferences | The ladder gives no valid reading | Preferences are marked unread. No option is chosen on a guess. | `clarify` with the itinerary and quotes kept, no confirmation attempt |
| M6 | Pick a record or a policy from a closed list | The ladder gives no valid index | The mention stays ambiguous. Exact name and alias matching has already run in code. A pick for a name in short that code does not agree with counts as none (D-72). For a policy (D-74): no policy is cited. | One question about the task when the records cannot settle it, otherwise `clarify`. For a timesheet: an entry with no link is asked about, and work with no project ends as `clarify` (D-59). For a policy: `no_action` with no policy named (D-74) |
| M7 | Hold or placeholder | No model is called (D-59). The fixed word list misses a title | The entry is treated as a meeting. If no note covers it, the employee is asked in the same way. | Only the wording of the question changes. If a note also seems to cover it, the entry closes without a question. |
| M8 | Policy numbers | No model is called (D-62). A policy does not match its reviewed copy, or a value cannot be read | None. The reading names the workflow and the value | Requests of that workflow end as `clarify`. The other workflows go on. |
| M9 | Find the secrets in one text that the patterns miss | The ladder gives no valid list, or a quote that is not in the text | The patterns' cuts stand, and so does each quote that is in the text. No quote is taken from a record that holds the text. | The normal path. That source is not cited. With only M9 down, evidence coverage falls to 0.6 to 0.7, below its gate of 0.85 (D-92). |
| M10 | Not built (D-94). Classify a decline comment | The ladder gives no valid reading | The reading is `unknown`. No second draft is sent. | `clarify`, draft kept, nothing written |
| M11 | Read a source again when the duration parser does not agree (D-65) | The larger model reads something else, quotes words that are not in the text, or is unavailable | The fact is dropped as unread | The same end as the row for the call it repeated (M2 or M4) |
| M12 | Not built (D-93). Write the employee message | The writer is unavailable, or the text fails a check twice | The second writer once, then the template for that workflow, action and state | Unchanged. Only the message source differs, and it is recorded. |
| M13 | Not built (D-93). Check the message's claims | The checker is unavailable or returns invalid output | The message is not trusted without this check. The template is used. | Unchanged, with a template message |
| M14 | Read the access history from the employee's own messages | The ladder gives no valid claim | The history is `unknown`, which the table in §4.4 already handles | One question about the task, which the service counts as unnecessary when a message already said it. If the answer does not settle it, `clarify` and no ticket. |

### 4b. Outside dependencies

| ID | Dependency | When it fails | Fallback | What the run does |
| --- | --- | --- | --- | --- |
| X1 | Company service at start | `/health` or the queue fails three times in 30 seconds | None is useful: without the service there is no work (D-22) | Exits with an alert and writes nothing. The next scheduled run tries again. An empty queue ends the run with an empty file and a warning. A reply that holds no list of requests, or only rows that cannot be used, stops the run and leaves the earlier file. A policy that cannot be read stops it too (D-61). |
| X2 | Company service reads | Timeout, 5xx or an unexpected shape on a GET | Three tries with backoff. Reads are safe to repeat. | The task ends as `clarify`, marked retryable. After five tasks in a row end this way the run checks health and the readers, and stops if they are down (§8.4, D-61). The three tries are built for the reads at the start only. |
| X3 | Fare engine | 503 with `retry_after_seconds` | Wait and retry, at most five times within 30 seconds (S8). Zero options is a finding, not an outage. | `clarify` naming the itinerary, no confirmation attempt |
| X4 | Questions route | 429 at the cap, or a timeout | No retry. A timeout is read as "no answer", and the item stays open. | `clarify` with the open item. The budget of 6 keeps a normal run away from the cap of 8 (D-12). |
| X5 | Confirmations route | 429 at the cap, or a timeout | No retry. A timeout is read as "not confirmed". | `clarify`, draft kept, nothing written |
| X6 | Write routes | 504, a timeout or a dropped connection | Never resend. List the employee's records and look for the change this write would make: a new record, the amended option and estimate, or the comment text in the ticket's updates (§5.5, D-07). | The matching record is the receipt. With no match the task ends as `clarify` and says the result is unknown. |
| X7 | Policy library | A policy is missing or its header cannot be read | None. The reading names the workflow that has no policy (D-62) | Requests of that workflow end as `clarify`. The other workflows go on. |
| X8 | Reader model provider | Timeouts, throttling or 5xx on every call | The ladder per call, then the row for that call in 4a. After five failures in a row the provider is skipped for 60 seconds. | Affected tasks end as `clarify`, marked retryable, with zero writes. `assistant doctor` refuses to start a run when no reader answers. |
| X9 | Writer model provider. Not used (D-93) | Unavailable, or the team has no access to the model | The second writer, then templates | Every gate is unaffected. All messages may be templates, and the ops report says how many. |
| X10 | Phoenix | Not running, slow or out of disk | A run sends nothing to Phoenix and writes the trace file. `assistant trace replay` sends a finished run later. When Phoenix is down it says how much was sent and exits with 2, and the same command again adds only what is missing. | No effect on a run |
| X11 | Trace files | The folder is not writable or the disk is full | `assistant doctor` fails before the run. In mid-run, tracing stops and an alert is raised. | The run continues. Traces for the affected tasks are missing and the ops report says so. If the journal is on the same disk, row X14 applies. |
| X12 | Graph store | The file is locked, corrupt or cannot grow | The task's scope is built again from the service, in a new file if needed. Reads are safe to repeat. Answers come from the journal, because the service cannot return them again. | The task restarts at `gather`. If the rebuild fails, it ends as `clarify`. |
| X13 | Checkpoint store | A checkpoint cannot be read | The task starts again at `frame` as a new attempt on a new thread, with clean state. The journal supplies earlier answers and confirmations. | No second question, confirmation or write |
| X14 | Journal | Not writable, corrupt or missing | Questions, confirmations and writes are all disabled for the run, because none can be recorded | Every remaining task ends as `clarify`, marked retryable, and an alert is raised |
| X15 | Scheduler | Does not fire, fires twice, or fires while a run is active | The watchdog raises an alert and never starts a run. The next run does the work. The lease makes a second run exit. | A missed fire delays the work and loses nothing. An overlap does nothing. |
| X16 | Output folder | Not writable or out of disk | `assistant doctor` fails before the run. At the end, outcomes are still in the journal, and `assistant export` writes the file later. | No outcome is lost |
| X17 | The service's audit and write records | Not reachable, which is the normal case against the assessor's service | The ops report and the alerts are built from our own traces and journal. The audit join and the post-run audit checks are skipped and reported as skipped. | No effect on a run. Forbidden and scope events are then prevented by the gateway and not confirmed from the service's side. |

Three fallbacks are deliberately absent. Nothing retries a write. Nothing asks the employee again because a model failed to read their answer. Nothing fills a material field with a guess.

## What to do with group 3

- **3a:** take the list to the assessors at the Day 3 review and before Day 10. Each answer becomes an entry in [DECISIONS.md](DECISIONS.md).
- **3b:** the first three rows can lead to a wrong outcome, so decide them before building the Router. A safe default for all three is no write, action `clarify` or `no_action`, and a message that says what was not handled.
- **3c:** two rows can fail a gate and need a decision before the build reaches them: a lost or replaced journal, and two deployments on one queue. One row needs the client: who may see the dashboard. Whether fact sheets may go to a second provider is a question for the client only if a writer is built (D-93).
- Add each decided case to the `adversarial`, `policy-edges` or `faults` world so it is tested, not only written down.
