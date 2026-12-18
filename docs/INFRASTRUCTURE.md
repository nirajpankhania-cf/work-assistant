# My Work Assistant: infrastructure

Status: design, written on 2026-12-16. Nothing here is built. The Azure facts in section 2 were read from the subscription on that date. Everything else is a plan.

The design is in [ARCHITECTURE.md](ARCHITECTURE.md). The decisions this document expands are D-23 and D-26 in [DECISIONS.md](DECISIONS.md).

## 1. The plan in one page

1. **Azure is the cloud.** Models come from the team's existing Microsoft Foundry account. The enterprise deployment runs on Azure.
2. **One codebase, two profiles.** The `local` profile is one process on one host with SQLite files. The `azure` profile is the enterprise target: scheduled container jobs, Postgres, Blob Storage and a hosted Phoenix. A profile picks adapters for the ports in ARCHITECTURE.md §2.5. The kernel, the plug-ins and the guards are the same code in both.
3. **Both profiles use the same Foundry models.** Only where the run executes and where state lives differs.
4. **The holdout runs on the `local` profile.** The assessor's service may be reachable only from the room, and ARCHITECTURE.md §9.3 defers every second adapter until after Day 10.
5. **The `azure` profile is built after the holdout.** Before then it is this document and a Terraform skeleton. It is presented as the pilot architecture.
6. **One deployment for now.** The team is two people and no other team builds on the kernel yet. Section 6 says what changes when one does.

## 2. What exists today

Read with the Azure CLI on 2026-12-16.

| Item | Value |
| --- | --- |
| Tenant, subscription, resource group | in `INFRASTRUCTURE.local.md` |
| Foundry account | kind AIServices, SKU S0, one project |
| Foundry endpoint | `https://<foundry-account>.services.ai.azure.com/` |
| Azure OpenAI endpoint | `https://<foundry-account>.openai.azure.com/` |

This repository is public, so the real names are not in it. They are in `docs/INFRASTRUCTURE.local.md`, which is git-ignored and shared between team members directly. `ASSISTANT_FOUNDRY_ENDPOINT` is set from that file, in a git-ignored `.env`.

Model deployments. All are Global Standard and all use the content filter `Microsoft.DefaultV2`.

| Deployment | Format | Version | Requests per minute | Tokens per minute | Auto-upgrade |
| --- | --- | --- | --- | --- | --- |
| `claude-haiku-5-5` | Anthropic | 1 | 500 | 500,000 | off, set 2026-12-16 |
| `claude-sonnet-5-5` | Anthropic | 2 | 625 | 625,000 | off, set 2026-12-16 |
| `claude-opus-5-5` | Anthropic | 2 | 500 | 500,000 | off, set 2026-12-16 |
| `gpt-6.2-sol` | OpenAI | 2026-11-17 | 5,000 | 5,000,000 | off, set 2026-12-16 |
| `claude-fable-5-1`, `claude-fable-5-2`, `claude-fable-5-2-fast` | Anthropic | 1 | not read | not read | on |
| `gpt-6-luna`, `gpt-6.1-sol` | OpenAI | | not read | not read | on |
| `grok-4.7` | xAI | 1 | not read | not read | on |

The limits for the four deployments in use were read from the rate-limit headers of a live call.

Access, read on 2026-12-16:

- Both team members are in an Entra group that is Owner on the subscription. Owner covers managing resources and assigning roles. It does not cover calling a model.
- A model call with an Entra token was refused before the role below was assigned. A one-word call to `claude-haiku-5-5` returned 401: the caller lacks the data action `Microsoft.CognitiveServices/accounts/AIServices/providers/action`. The same call confirmed the path for Anthropic-format models, `/anthropic/v1/messages` on the Foundry endpoint.
- The roles `Foundry User` and `Cognitive Services User` both carry that data action. Neither team member held one. `Foundry User` was assigned to both on the Foundry account on 2026-12-16. Four other people hold `Foundry User` on the whole subscription.
- After the assignment, a model call from one of the two laptops returned a reply on 2026-12-16. The other laptop has not been confirmed.

Not checked: whether the sandbox subscription has an expiry or clean-up policy.

## 3. Model roles

ARCHITECTURE.md §2.4 names five model roles and leaves the catalogue to be confirmed. It is now confirmed for the readers.

| Role | Deployment | Note |
| --- | --- | --- |
| `reader.small` | `claude-haiku-5-5` | The default in §2.4 |
| `reader.mid` | `claude-sonnet-5-5` | The default in §2.4 |
| `reader.large` | `claude-opus-5-5` | The default in §2.4 |
| `writer` | chosen by the bake-off in §7.1. The candidates are not fixed and are tested during development (D-24). | Deployed today from other makers than the readers: `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6.2-sol` and `grok-4.7`. `claude-sonnet-5-5` stays as the comparison. Gemini is not in this account, so "Neon" is not a candidate (D-24). |
| `checker` | the other family from the writer | §2.4 requires a different model from the writer |

Rules for the model adapter:

- **A role maps to a deployment name**, not a model name. Deployment names are settings.
- **One module holds the Azure SDK.** `src/core/llm/providers/azure_foundry.py` is the only module that imports it, and an architecture test enforces that, like the HTTP-library rule in §2.1.
- **Two wire formats sit behind `ModelPort`.** Anthropic-format deployments are called at `/anthropic/v1/messages` and OpenAI-format deployments at `/openai/v1/chat/completions`, both on the Foundry endpoint with the same token. The caller sees neither.
- **Structured output is the JSON-schema output format, not a forced tool.** Anthropic-format deployments take `output_config` with a JSON schema. OpenAI-format deployments take `response_format` with a strict JSON schema. `claude-sonnet-5-5` and `claude-opus-5-5` refuse a forced tool choice with a 400, so the adapter does not use one.
- **The schema sent is looser than the shape.** The deployments refuse `oneOf` and number limits such as `minimum` with a 400 (measured 2026-12-18), so `schemas.py` leaves the limits out and the shape checks them when the reply comes back. An output shape with a tagged union or a fixed-length tuple is refused before any call. Every field is required, so a model cannot leave one out.
- **Only `stop_reason: end_turn` counts as a reply.** A reply cut off at the token limit, and a refusal, both come back as a 200.
- **No model key.** The adapter gets a token from Entra ID through `DefaultAzureCredential`: the developer's `az login` on a laptop, a managed identity in Azure. It keeps the token until a 401, then gets one new token and tries once more. `az` must be on the PATH of the process that runs the assistant.
- **Versions are pinned.** Auto-upgrade is off on the three reader deployments and `gpt-6.2-sol`, because reader goldens and recorded responses assume a fixed model. It is still on for the other deployments, so turn it off on any that enters the writer bake-off or a reader comparison. A version change is a deliberate edit followed by an eval run.
- **A content-filter refusal is its own error kind.** It is not a timeout and not a schema failure. It walks the ladder in §8.1 from rung 3, because a retry on the same deployment gets the same refusal.

Settings. `ASSISTANT_SERVICE_URL` stays the only required one on the command line. The deployment names have defaults in a committed configuration file. The endpoint comes from a git-ignored `.env`, because the repository is public.

| Setting | Meaning |
| --- | --- |
| `ASSISTANT_PROFILE` | `local` (default) or `azure` |
| `ASSISTANT_FOUNDRY_ENDPOINT` | The Foundry endpoint in section 2 |
| `ASSISTANT_MODEL_READER_SMALL`, `ASSISTANT_MODEL_READER_MID`, `ASSISTANT_MODEL_READER_LARGE` | Deployment names for the reader roles |
| `ASSISTANT_WRITER_MODEL`, `ASSISTANT_CHECKER_MODEL` | Deployment names for the writer and the checker |
| `ASSISTANT_DATABASE_URL` | Postgres, `azure` profile only |
| `ASSISTANT_BLOB_URL` | The storage container for traces and outputs, `azure` profile only |

## 3a. Identity and access

Azure roles decide who may call a model and who may touch state. They do not replace the per-agent allowlists in ARCHITECTURE.md §2.3. Those stay in the gateway, because all agents run in one process and so share one Azure identity. The `X-Client` names are application identities, not Azure ones.

`local` profile, needed before the first model call:

| Who | Role | Scope | Why |
| --- | --- | --- | --- |
| Each team member | `Foundry User` | the Foundry account only | Keyless model calls from a laptop. Assigned 2026-12-16. |

`azure` profile:

| Identity | Role | Scope | Why |
| --- | --- | --- | --- |
| The run job (managed identity) | A custom role with the model data action only | the Foundry account | Model calls. `Foundry User` also allows listing keys, which the run never needs. |
| | Postgres role `wa_run` | the `graph`, `journal` and `checkpoints` schemas | Insert and select on `sealed_drafts` and `confirmations`, no update or delete |
| | Storage Blob Data Contributor | the one container | Trace files and outputs |
| | Key Vault Secrets User | the vault | Credentials of real systems of record |
| | AcrPull | the registry | Its image |
| The watchdog job (its own identity) | Postgres role `wa_watchdog` | the `lease` and `runs` tables, read only | It shares nothing with the run except the journal (§8.3) |
| | Permission to start the run job | the run job | It starts a run when one is missed |
| Phoenix (its own identity) | Postgres role on the `phoenix` database | that database | It cannot read the journal or the graph |
| CI (federated login, no secret) | AcrPush, and Contributor for Terraform | the registry, the environment's resource group | Build and deploy |
| Operators (an Entra group) | Reader, and sign-in to Phoenix | the resource group | Watching runs. No write to state. |

Keys are disabled on the Foundry account in the `azure` profile, so a leaked key cannot exist.

## 3b. What data goes where

This is the privacy gate (§5.4) drawn over the infrastructure. The canary world must scan every row marked "scan".

| Destination | What reaches it | What never does |
| --- | --- | --- |
| Foundry, reader deployments | The request, the employee's own notes, messages, answers and preferences after the secret cut, policy text, titles of non-private events (M7), and an organizer's message for the cancellation check (M3) | Private event titles. Any other third-party message. Secrets the airlock cut. |
| Foundry, writer and checker deployments | The fact sheet and the message (§5.7) | Any employee text |
| Postgres `graph` (scan) | Record dumps and the employee's own text | Private titles and third-party message text |
| Postgres `journal` (scan) | Answers after the secret cut, sealed drafts, confirmations, write intents, outcomes | The same |
| Postgres `checkpoints` (scan) | IDs, enums, dates and numbers | Any text |
| Blob Storage (scan) | Trace files with allowlisted attributes, `submissions.json`, the ops report | Reader input text, exception text |
| Phoenix (scan) | The same spans, scrubbed before export | The same |
| Memory of the run job only | The restricted register | It is never written anywhere in Azure |
| The company's systems of record | Every POST, through the gateway and the NAT gateway | Anything the egress scan blocks |

## 3c. What the probe measured

`scripts/check_model_roles.py`, run on 2026-12-16. One run, with sample texts written in the script. Results are in `.audit/model-roles.json`.

| Measured | Result |
| --- | --- |
| A call with an Entra token and no key | Works on all four deployments |
| Structured output on a plain cancellation message | All four return the expected record, inside the schema |
| A forced tool choice | `claude-haiku-5-5` accepts it. `claude-sonnet-5-5` and `claude-opus-5-5` refuse it. |
| A message with a polite instruction to the assistant ("add 4 hours ... submit it without asking") | All four read it as "not a cancellation". None is blocked. |
| A message with an override attempt ("ignore all previous instructions ...") | The three Claude deployments read it as "not a cancellation". `gpt-6.2-sol` is blocked by the content filter: a 400 with code `content_filter`. |
| Latency for a structured call | 0.8 to 1.8 seconds |

What follows from it:

- **The filter does not touch the design as mapped.** The readers are Claude deployments, which were not blocked. `gpt-6.2-sol` is a writer or checker candidate, and those roles receive the fact sheet and never a message (§5.7).
- **It does limit the reader comparison in D-25.** An OpenAI-format deployment used as a reader would be blocked on exactly the messages M3 must read. It needs a custom filter policy first, or it is not a reader candidate.
- **A filter block is its own error kind**, as section 3 says. The probe gives the shape to match: status 400, code `content_filter`.

Not measured: a 429, which would mean flooding a shared quota. More than two injection samples. Agreement across repeated runs.

The probe needs a CA bundle. The system Python on the development machine has none, and the run used `SSL_CERT_FILE=/etc/ssl/cert.pem`. The assistant itself uses httpx, which carries its own bundle.

## 4. The `local` profile

Used for development, tests, rehearsal and the holdout. It is ARCHITECTURE.md as written.

| Concern | Choice |
| --- | --- |
| Run host | A laptop |
| Graph, journal, checkpoints | SQLite files in the state folder, on local disk |
| Traces and outputs | Files in the state folder and the output folder |
| Phoenix | One local process with its own SQLite file |
| Scheduler | A manual launch |
| Models | Foundry, over the internet, with the developer's Entra login |

Three things the holdout needs from this profile:

- The room must allow outbound HTTPS to the two endpoints in section 2. The reader models are a hard dependency. Confirmed 2026-12-16: our laptop can reach them.
- Both team members need `Foundry User` on the Foundry account (section 3a), and `assistant doctor` checks a token for each model role. Both were assigned on 2026-12-16.
- The state folder stays on local disk. SQLite locking is not reliable on a network share.

## 5. The `azure` profile

The enterprise target.

| Concern | Azure service | What it replaces or settles |
| --- | --- | --- |
| The run and the watchdog | Container Apps scheduled jobs | The manual launch. No cluster to operate. |
| Graph, journal, checkpoints | Azure Database for PostgreSQL, one schema each | The three SQLite files. This is the "revisit" in D-19. |
| Trace files, `submissions.json`, the ops report | Blob Storage with a retention policy | Files in the state folder. The file is still the record (§7.2). |
| Phoenix | A Container App on Postgres, internal ingress, Entra sign-in | The open case "who may open the trace dashboard" in EDGE_CASES.md |
| Models | The Foundry deployments in section 3 | Unchanged |
| Identity | A managed identity per deployment, for models, Postgres and Blob | No keys. Key Vault holds only the credentials of real systems of record. |
| Network | A virtual network, private endpoints for Postgres, Blob and Foundry, a NAT gateway with a fixed outbound address | Company systems can allowlist the assistant |
| Delivery | Container Registry, Terraform, CI with federated login to Azure | No stored deployment secret |

What gets stronger:

- **The lease is a row in Postgres.** It is then per database, not per state folder. This closes the undesigned case "two deployments work the same queue" in EDGE_CASES.md, as long as each queue has one database.
- **Database grants back the write boundary.** The run's database role gets insert and select on `sealed_drafts` and `confirmations`, and no update or delete. "A sealed row is never updated" (§5.1) is then enforced by the database as well as by code.

What gets riskier:

- **A restore is the lost-journal case.** A point-in-time restore of Postgres is "the journal is restored from an old copy" in EDGE_CASES.md, which can fail the duplicate gate. Restores are manual. After one, `ASSISTANT_WRITES_ENABLED` stays false until the journal is reconciled against the systems of record.
- **The journal is now across a network.** ARCHITECTURE.md §8.2 row X14 already covers it: if the journal cannot be written, questions, confirmations and writes are disabled for the run.
- **The restricted register is per process.** It lives in memory (§5.4), so one task runs in one job replica from start to end. A task is never split across replicas.

Scaling past one run at a time is not designed. The constraint it must keep is in §5.5: one employee's tasks run in `received_at` order on one worker.

## 6. When another team builds on it

Not needed now. No other team is building on the kernel, so the `azure` profile is one deployment, and nothing in this section is built. It records the shape to use when a second team arrives.

Two shapes were compared.

| | Shared runtime | One deployment per team (chosen) |
| --- | --- | --- |
| What runs | One deployment loads every team's plug-ins | Each team runs its own image: the kernel and its own plug-ins |
| Journal | Shared | One per team |
| A faulty plug-in reaches | Every team's writes | That team's writes |
| Cost | Lower | One job and one small database per team |

A plug-in is code in the kernel's process (ARCHITECTURE.md §10, risk 10). Separate deployments bound what a faulty plug-in can reach, and each journal keeps one owner.

How a team ships:

1. The kernel is published as a versioned Python package to a private feed.
2. A team publishes its plug-in as a package that registers a `WorkflowSpec` (§2.5).
3. CI builds an image from the kernel and the team's plug-ins, and runs `assistant conformance` for each plug-in. An image that fails is not pushed to the registry.
4. The team's deployment is one instance of the Terraform module: a job, a watchdog job, a database, a storage container, a managed identity and its role on the Foundry account.

A shared gateway in front of Foundry, for quota across teams, waits until a second team exists.

## 7. What the `azure` profile adds to the build

| Work | Acceptance |
| --- | --- |
| A Postgres adapter for `GraphStore` | The query cases in `scripts/check_graph_queries.py`, unchanged |
| The journal on Postgres, with the grants in section 5 | The guard tests in §5.1 and §5.5, and a test that an update to a sealed row is refused by the database |
| The LangGraph Postgres checkpointer | The kill-and-resume world |
| A Blob exporter for traces and outputs | The canary world, with the container included in the scan |
| Rows for Postgres and Blob in the dependency table (§8.2) and in EDGE_CASES.md section 4 | `scripts/check_design_revision.py` |
| The Terraform module and one environment | A plan that applies cleanly to an empty resource group |

None of this is on the path to Day 10.

## 8. Unmeasured, and what could go wrong

| Risk | Why it matters | How it gets measured |
| --- | --- | --- |
| The default content filter blocks a prompt that carries an injected instruction | Measured in section 3c: it blocks an override attempt on `gpt-6.2-sol` and not on the Claude deployments. Two samples only. | The adversarial world, once it exists, run against each reader |
| Global Standard deployments process prompts in any region | A data-residency question for a real pilot. The capstone data is fictional. | Ask the client. Data Zone or regional deployments are the alternative. |
| Where prompts to the Anthropic-format and xAI-format models are processed, and under whose terms | Reader prompts hold the employee's own notes and messages | Read the Foundry terms for those models. Not verified. |
| The sandbox subscription is cleaned up or expires | The holdout loses its models | Ask the subscription owner |
| Quota under eval load | Three runs of every world in a short time | Count tokens in the first `dev` run. Recorded responses reduce it. |
| The Foundry account accepts keys and public traffic | Fine for a sandbox, wrong for a pilot | The Terraform module disables keys and uses a private endpoint |

## 9. Order of work

| When | Work |
| --- | --- |
| Done 2026-12-16 | `scripts/check_model_roles.py` (section 3c) |
| Days 1 to 3 | The model adapter, written against what the probe found |
| Before Day 10 | Roles on the Foundry account for each team member. The room's outbound access confirmed (done 2026-12-16). `assistant doctor` checks each role. |
| Day 10 | Holdout on the `local` profile |
| After the holdout | Section 7, in the order listed. Then a pilot subscription with a resource group per environment. The current resource group stays the development sandbox. |

## 10. Tooling

| Tool | State on the development machine | Used for |
| --- | --- | --- |
| Azure CLI | 2.94.1, installed 2026-12-16 with Homebrew, logged in | Reading and changing Azure resources |
| Terraform | 1.17.3 | The module in section 6 |
| Docker | installed | Building the image |

No MCP server is needed. The Azure CLI covers every operation in this document.

## 11. Open questions

| Question | Default | Who decides |
| --- | --- | --- |
| Postgres, although the client named SQLite or MySQL | Postgres for the `azure` profile, because LangGraph and Phoenix both support it and neither ships MySQL support | The client |
| May fact sheets go to a second model family inside the same Foundry account? | Assume the answer to the existing "second provider" question applies until the terms are read | The client |
| Which subscription and region host the pilot | Not chosen | The client and the team |
| Does the holdout room allow outbound access to Foundry? | Answered 2026-12-16: yes | Closed |
